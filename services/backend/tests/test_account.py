"""Login id check, body info, birth date."""
import logging

import pytest

from services.backend import app as api
from services.backend.ports import Unavailable
from services.backend.tests.test_api import code, w  # noqa: F401 (fixture)
from services.backend.tests.test_security import from_ip

CHECK, BODY, SIGNUP = "/v2/auth/login-id-availability", "/me/body", "/v2/auth/signup"
EMPTY = {"height_in": None, "weight_lb": None, "shoe_size_us": None}
INFO = {"height_in": 67.25, "weight_lb": 151.75, "shoe_size_us": "8.5"}
JSON = {"Content-Type": "application/json"}


def check(client, login_id):
    return client.get(CHECK, params={"login_id": login_id})


def signup(w, login_id="member01", **extra):
    body = {"login_id": login_id, "password": "password123", "consent_version": "v1", "consent_accepted": True}
    return w.client.post(SIGNUP, json={**body, **extra})


def test_availability_ignores_case(w):
    assert check(w.client, "Member01").json()["data"] == {"available": True}
    w.member()
    r = check(w.client, "MEMBER01")
    assert r.status_code == 200 and r.json()["data"] == {"available": False} and r.json()["request_id"]


@pytest.mark.parametrize("query", ["", "?login_id=abc", "?login_id=" + "a" * 17, "?login_id=abc_1",
                                   "?login_id=abcd%0A", "?login_id=abcd&x=1", "?login_id=abcd&login_id=abcd",
                                   "?id=abcd"])
def test_availability_bad_query(w, query):
    assert code(w.client.get(CHECK + query)) == "INVALID_INPUT"


def test_availability_has_its_own_limit(w):
    assert [check(w.client, "abcd").status_code for _ in range(31)] == [200] * 30 + [429]
    w.member()  # signup and login are not blocked
    assert check(from_ip(w, "192.0.2.9"), "abcd").status_code == 200
    w.clock.now += 61
    assert check(w.client, "abcd").status_code == 200


def test_signup_limit_does_not_block_the_check_and_ipv6_is_grouped(w):
    for _ in range(11):
        w.client.post("/v2/auth/login", json={})
    assert check(w.client, "abcd").status_code == 200
    for i in range(30):
        check(from_ip(w, f"2001:db8::{i + 1:x}"), "abcd")
    assert check(from_ip(w, "2001:db8::ffff"), "abcd").status_code == 429


def test_availability_store_down_is_503(w, monkeypatch):
    def down(login_id):
        raise Unavailable()
    monkeypatch.setattr(w.store, "find_member", down)
    assert check(w.client, "abcd").status_code == 503


def test_body_save_and_replace(w, caplog):
    caplog.set_level(logging.DEBUG, logger="coolpick.backend")
    me = w.member()
    assert w.client.get(BODY, headers=me).json()["data"] == EMPTY
    for sent in (INFO, {"height_in": 1, "weight_lb": 1500, "shoe_size_us": "12"},
                 {"height_in": 120, "weight_lb": 1, "shoe_size_us": None}, EMPTY):
        r = w.client.put(BODY, json=sent, headers=me)
        assert r.status_code == 200 and r.json()["data"] == sent == w.client.get(BODY, headers=me).json()["data"]
    w.client.put(BODY, json=INFO, headers=me)
    assert w.client.post("/v2/me/data-deletions", json={"scope": "history"}, headers=me).status_code == 204
    assert w.client.get(BODY, headers=me).json()["data"] == INFO
    assert "151.75" not in caplog.text and "67.25" not in caplog.text


@pytest.mark.parametrize("field, raw", [
    ("height_in", "0.9"), ("height_in", "120.1"), ("height_in", "true"), ("height_in", "NaN"),
    ("height_in", '"70"'), ("weight_lb", "0"), ("weight_lb", "1500.5"), ("weight_lb", "Infinity"),
    ("weight_lb", "1e999"), ("weight_lb", "[]"), ("shoe_size_us", "8"), ("shoe_size_us", '"123"'),
    ("shoe_size_us", '"8.55"'), ("shoe_size_us", '"8."'), ("shoe_size_us", '"8\\n"'),
    ("shoe_size_us", '"\\u0668"')])
def test_body_refused(w, field, raw):
    me = w.member()
    values = {"height_in": "70", "weight_lb": "150", "shoe_size_us": '"9"', field: raw}
    content = "{" + ",".join(f'"{k}":{v}' for k, v in values.items()) + "}"
    r = w.client.put(BODY, content=content, headers={**me, **JSON})
    assert (r.status_code, r.json()["error"]["message"]) == (422, "Invalid field: " + field)
    assert w.client.get(BODY, headers=me).json()["data"] == EMPTY


def test_body_needs_all_three_and_a_member(w):
    me = w.member()
    assert code(w.client.put(BODY, json={"height_in": 70}, headers=me)) == "INVALID_INPUT"
    assert code(w.client.put(BODY, json={**INFO, "x": 1}, headers=me)) == "INVALID_INPUT"
    guest = {"X-Guest-Key": "a" * 40}
    assert code(w.client.get(BODY, headers=guest)) == code(w.client.put(BODY, json=INFO, headers=guest)) == "AUTH_REQUIRED"


def test_body_shares_the_allergy_limit(w):
    me = w.member()
    for _ in range(api.ALLERGIES_PER_MINUTE):
        assert w.client.get(BODY, headers=me).status_code == 200
    assert w.client.get("/me/allergies", headers=me).status_code == 429


def test_withdrawal_removes_body_and_a_save_in_flight_does_not_restore_it(w, monkeypatch):
    me = w.member()
    w.client.put(BODY, json=INFO, headers=me)
    member_id = w.store.find_member("member01")[0]
    real = api.read_json

    async def read_then_vanish(request, fields, optional=()):
        body = await real(request, fields, optional)
        del w.store._members[member_id]  # withdrawn after the token was accepted
        return body

    monkeypatch.setattr(api, "read_json", read_then_vanish)
    assert code(w.client.put(BODY, json=INFO, headers=me)) == "AUTH_REQUIRED"
    assert member_id not in w.store._members


def test_withdrawal_then_same_id_starts_empty(w):
    me = w.member()
    w.client.put(BODY, json=INFO, headers=me)
    assert w.client.request("DELETE", "/me", json={"current_password": "password123"}, headers=me).status_code == 204
    assert w.client.get(BODY, headers=me).status_code == 401
    assert w.client.get(BODY, headers=w.member()).json()["data"] == EMPTY


# The test clock is 2027-01-15 UTC.
@pytest.mark.parametrize("birth_date", [None, "1900-01-01", "2014-01-15", "2012-02-29"])
def test_signup_with_birth_date_is_stored_and_never_shown(w, birth_date, caplog):
    caplog.set_level(logging.DEBUG, logger="coolpick.backend")
    r = signup(w, birth_date=birth_date)
    assert r.status_code == 201 and set(r.json()["data"]) == {"user_id"}
    assert w.store._members[r.json()["data"]["user_id"]]["birth_date"] == birth_date
    assert str(birth_date) not in r.text + caplog.text


@pytest.mark.parametrize("birth_date, status, error", [
    ("2014-01-16", 403, "AGE_RESTRICTED"), ("2027-01-15", 403, "AGE_RESTRICTED"),
    ("2027-01-16", 422, "INVALID_INPUT"), ("1899-12-31", 422, "INVALID_INPUT"),
    ("2001-02-29", 422, "INVALID_INPUT"), ("2000-1-1", 422, "INVALID_INPUT"), ("20000101", 422, "INVALID_INPUT"),
    ("2000-01-01T00:00:00Z", 422, "INVALID_INPUT"), ("", 422, "INVALID_INPUT"), (2000, 422, "INVALID_INPUT")])
def test_refused_birth_date_stores_nothing_and_is_not_hashed(w, monkeypatch, caplog, birth_date, status, error):
    caplog.set_level(logging.DEBUG, logger="coolpick.backend")
    monkeypatch.setattr(api, "hash_password", lambda *a, **k: pytest.fail("hashed"))
    r = signup(w, birth_date=birth_date)
    assert (r.status_code, code(r)) == (status, error) and not w.store._members
    assert not birth_date or str(birth_date) not in r.text + caplog.text


def test_leap_birthday_counts_from_1_march(w):
    w.clock.now = 1_740_700_800.0  # 2025-02-28 00:00 UTC
    assert code(signup(w, birth_date="2012-02-29")) == "AGE_RESTRICTED"
    w.clock.now += 86400
    assert signup(w, birth_date="2012-02-29").status_code == 201
