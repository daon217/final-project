"""PATCH /v2/me/password."""
import asyncio
import logging
import threading

import httpx
import pytest
from fastapi.testclient import TestClient

from services.backend import app as api
from services.backend.ports import Gone
from services.backend.tests.test_api import code, w  # noqa: F401 (fixture)

PATH, LOGIN = "/v2/me/password", "/v2/auth/login"
OLD, NEW = "password123", "new-password-456"


def body(current=OLD, new=NEW, confirmation=None):
    return {"current_password": current, "new_password": new,
            "new_password_confirmation": new if confirmation is None else confirmation}


def login(w, password, ip="testclient"):
    client = TestClient(w.app, client=(ip, 1000))
    return client.post(LOGIN, json={"login_id": "member01", "password": password})


def session(w, password=OLD):
    return {"Authorization": "Bearer " + login(w, password).json()["data"]["token"]}


def alive(w, headers):
    return w.client.get("/me/allergies", headers=headers).status_code


def test_change_keeps_only_this_session(w, caplog):
    caplog.set_level(logging.DEBUG, logger="coolpick.backend")
    other = w.member()
    mine = session(w)
    r = w.client.patch(PATH, json=body(), headers=mine)
    assert (r.status_code, r.content) == (204, b"")
    assert alive(w, mine) == 200 and alive(w, other) == 401
    assert login(w, OLD).status_code == 401 and login(w, NEW).status_code == 200
    assert OLD not in caplog.text and NEW not in caplog.text


@pytest.mark.parametrize("sent, status, error", [
    (body(current="wrong-password"), 403, "INVALID_CREDENTIALS"),
    (body(new="short12"), 422, "INVALID_INPUT"),
    (body(new="x" * 129), 422, "INVALID_INPUT"),
    (body(confirmation="different-789"), 422, "INVALID_INPUT"),
    (body(new=OLD), 422, "INVALID_INPUT"),
    (body(current=""), 422, "INVALID_INPUT"),
    ({"current_password": OLD, "new_password": NEW}, 422, "INVALID_INPUT")])
def test_refused_change_changes_nothing(w, sent, status, error):
    other, mine = w.member(), session(w)
    r = w.client.patch(PATH, json=sent, headers=mine)
    assert (r.status_code, code(r)) == (status, error)
    assert not any(v and v in r.text for v in sent.values())
    assert alive(w, mine) == alive(w, other) == 200 and login(w, OLD).status_code == 200


def test_needs_a_session(w):
    assert code(w.client.patch(PATH, json=body())) == "AUTH_REQUIRED"


def test_guess_limit_is_shared_with_withdrawal(w):
    member = w.member()
    wrong = body(current="wrong-password")
    assert [w.client.patch(PATH, json=wrong, headers=member).status_code for _ in range(3)] == [403] * 3
    delete = [w.client.request("DELETE", "/me", json={"current_password": "wrong-password"}, headers=member)
              for _ in range(3)]
    assert [r.status_code for r in delete] == [403, 403, 429]
    assert w.client.patch(PATH, json=body(), headers=member).status_code == 429
    w.clock.now += 61
    assert w.client.patch(PATH, json=body(), headers=member).status_code == 204


def test_address_limit(w):
    member = w.member()
    w.clock.now += 61
    statuses = [w.client.patch(PATH, json=body(), headers={"Authorization": "Bearer no"}).status_code
                for _ in range(11)]
    assert statuses == [401] * 10 + [429] and alive(w, member) == 200


def test_only_the_changing_address_stays_trusted(w):
    w.member()
    token = login(w, OLD, "10.0.0.1").json()["data"]["token"]
    login(w, OLD, "10.0.0.2")
    changer = TestClient(w.app, client=("10.0.0.1", 1000))
    assert changer.patch(PATH, json=body(), headers={"Authorization": "Bearer " + token}).status_code == 204
    w.clock.now += 61
    assert [login(w, "wrong", "10.0.0.2").status_code for _ in range(6)] == [401] * 5 + [429]
    w.clock.now += 61
    assert [login(w, "wrong", "10.0.0.1").status_code for _ in range(6)] == [401] * 6


def test_busy_hashing_is_503_and_changes_nothing(w, monkeypatch):
    member = w.member()
    monkeypatch.setattr(api.threading.BoundedSemaphore, "acquire", lambda self, blocking=True: False)
    r = w.client.patch(PATH, json=body(), headers=member)
    assert (r.status_code, code(r)) == (503, "UNAVAILABLE")
    monkeypatch.undo()
    assert alive(w, member) == 200 and w.client.patch(PATH, json=body(), headers=member).status_code == 204


@pytest.mark.parametrize("method", ["PATCH", "DELETE"])
def test_logout_during_the_check_keeps_the_account(w, monkeypatch, method):
    member = w.member()
    held = change(member) if method == "PATCH" else withdraw(member)
    (late,), out = race(w, monkeypatch, [held], ("POST", "/v2/auth/logout", {"headers": member}))
    assert out.status_code == 204 and (late.status_code, code(late)) == (401, "AUTH_REQUIRED")
    assert login(w, OLD).status_code == 200


def test_invalid_and_busy_requests_are_not_counted(w, monkeypatch):
    member = w.member()
    for _ in range(6):
        assert w.client.patch(PATH, json=body(confirmation="different-789"), headers=member).status_code == 422
    w.clock.now += 61
    monkeypatch.setattr(api.threading.BoundedSemaphore, "acquire", lambda self, blocking=True: False)
    for _ in range(3):
        assert w.client.patch(PATH, json=body(), headers=member).status_code == 503
        assert w.client.request(*withdraw(member)[:2], **withdraw(member)[2]).status_code == 503
    monkeypatch.undo()
    w.clock.now += 1
    wrong = body(current="wrong-password")
    statuses = [w.client.patch(PATH, json=wrong, headers=member).status_code for _ in range(4)]
    assert statuses == [403] * 4
    # another address: this one has used its 10 a minute
    other = TestClient(w.app, client=("10.0.0.9", 1000))
    assert other.patch(PATH, json=body(), headers=member).status_code == 204


def test_concurrent_wrong_guesses_stay_within_the_limit(w):
    member = w.member()
    wrong = body(current="wrong-password")

    async def burst():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=w.app), base_url="http://t") as client:
            return await asyncio.gather(*(client.patch(PATH, json=wrong, headers=member) for _ in range(8)))

    assert sorted(r.status_code for r in asyncio.run(burst())) == [403] * 5 + [429] * 3


@pytest.mark.parametrize("method", ["PATCH", "DELETE"])
def test_account_gone_while_the_body_arrives_is_401(w, monkeypatch, method):
    member = w.member()
    real = api.read_json

    async def read_then_vanish(request, fields):
        sent = await real(request, fields)
        w.store._members.clear()
        w.store._sessions.clear()
        return sent

    monkeypatch.setattr(api, "read_json", read_then_vanish)
    sent = (change if method == "PATCH" else withdraw)(member)
    r = w.client.request(*sent[:2], **sent[2])
    assert (r.status_code, code(r)) == (401, "AUTH_REQUIRED")


@pytest.mark.parametrize("empty", [None, ""])
def test_store_refuses_an_empty_password_hash(w, empty):
    w.member()
    member_id, stored = w.store.find_member("member01")
    token_hash = next(iter(w.store._sessions))
    for call in (lambda: w.store.create_session("nobody", "t", w.clock.now + 9, empty),
                 lambda: w.store.delete_member("nobody", empty, "t"),
                 lambda: w.store.change_password("nobody", empty, "new", "t"),
                 lambda: w.store.change_password(member_id, stored, empty, token_hash)):
        with pytest.raises(Gone):
            call()
    assert w.store.password_hash(member_id) == stored and len(w.store._sessions) == 1


def test_preflight(w):
    client = TestClient(api.create_app(w.deps, workers=0, cors_origins=["https://web.example"]))
    r = client.options(PATH, headers={"Origin": "https://web.example", "Access-Control-Request-Method": "PATCH",
                                      "Access-Control-Request-Headers": "authorization,content-type"})
    assert r.status_code == 200 and "PATCH" in r.headers["access-control-allow-methods"]


def race(w, monkeypatch, held, meanwhile=None):
    """Run `held` requests up to the end of their password check, then `meanwhile`, then let them finish."""
    real, checked, release = api.check_password, threading.Semaphore(0), threading.Event()
    first = [len(held)]

    def check(password, stored):
        ok = real(password, stored)
        if first[0]:
            first[0] -= 1
            checked.release()
            release.wait(5)
        return ok

    monkeypatch.setattr(api, "check_password", check)

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=w.app), base_url="http://t") as client:
            tasks = [asyncio.create_task(client.request(*r[:2], **r[2])) for r in held]
            for _ in held:
                assert await asyncio.to_thread(checked.acquire, timeout=5)
            other = await client.request(*meanwhile[:2], **meanwhile[2]) if meanwhile else None
            release.set()
            return await asyncio.gather(*tasks), other

    return asyncio.run(run())


def change(headers, new=NEW):
    return "PATCH", PATH, {"json": body(new=new), "headers": headers}


def withdraw(headers):
    return "DELETE", "/me", {"json": {"current_password": OLD}, "headers": headers}


def test_login_with_the_old_password_finishing_late_gets_no_session(w, monkeypatch):
    member = w.member()
    old_login = "POST", LOGIN, {"json": {"login_id": "member01", "password": OLD}}
    (late,), changed = race(w, monkeypatch, [old_login], change(member))
    assert changed.status_code == 204 and (late.status_code, code(late)) == (401, "INVALID_CREDENTIALS")
    assert len(w.store._sessions) == 1 and alive(w, member) == 200


@pytest.mark.parametrize("same_session, loser", [(True, 403), (False, 401)])
def test_two_changes_one_wins(w, monkeypatch, same_session, loser):
    first = w.member()
    second = first if same_session else session(w)
    passwords = ["first-password", "second-password"]
    answers, _ = race(w, monkeypatch, [change(first, passwords[0]), change(second, passwords[1])])
    statuses = [r.status_code for r in answers]
    assert sorted(statuses) == [204, loser]
    assert [login(w, p).status_code for p in passwords] == [200 if s == 204 else 401 for s in statuses]


@pytest.mark.parametrize("same_session, status", [(True, 403), (False, 401)])
def test_withdrawal_checked_with_the_old_password_is_refused(w, monkeypatch, same_session, status):
    member = w.member()
    other = member if same_session else session(w)
    (late,), changed = race(w, monkeypatch, [withdraw(other)], change(member))
    assert changed.status_code == 204 and late.status_code == status
    assert login(w, NEW).status_code == 200


def test_change_finishing_after_withdrawal_restores_nothing(w, monkeypatch):
    member = w.member()
    (late,), gone = race(w, monkeypatch, [change(member)], withdraw(member))
    assert gone.status_code == 204 and late.status_code == 401
    assert not (w.store._members or w.store._sessions)


def test_change_after_logout_is_refused(w, monkeypatch):
    member = w.member()
    (late,), out = race(w, monkeypatch, [change(member)], ("POST", "/v2/auth/logout", {"headers": member}))
    assert out.status_code == 204 and late.status_code == 401
    assert login(w, OLD).status_code == 200
