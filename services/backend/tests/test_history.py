"""GET /v2/me/analyses and POST /v2/me/data-deletions."""
import pytest

from services.backend.ports import LeaseLost, Owner
from services.backend.tests.test_api import A, PNG, URL, code, w  # noqa: F401 (fixture)
from services.backend.worker import process_one

LIST, DELETE = "/v2/me/analyses", "/v2/me/data-deletions"


def member(w, codes=("milk",), login_id="member01"):
    headers = w.member(login_id)
    w.allergies(headers, list(codes), "/me/allergies")
    return headers


def listed(w, headers, query=""):
    r = w.client.get(LIST + query, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["data"]


def wipe(w, headers, scope="history"):
    return w.client.post(DELETE, json={"scope": scope}, headers=headers)


def test_newest_first_with_limit_and_the_same_shape_as_the_analysis(w):
    me = member(w)
    ids = [w.run(me, page_url=URL)["analysis_id"] for _ in range(3)]
    calls, real = [], w.store.get_products
    w.store.get_products = lambda wanted: calls.append(wanted) or real(wanted)
    items = listed(w, me)
    assert [i["analysis_id"] for i in items] == ids[::-1] and len(calls) == 1
    assert [i["analysis_id"] for i in listed(w, me, "?limit=2")] == ids[::-1][:2]
    full = w.get(me, ids[-1])
    assert items[0] == {"analysis_id": ids[-1], "created_at": full["created_at"], "product": full["product"],
                        "alternative": full["alternatives"][0], "allergies_changed": False}


@pytest.mark.parametrize("query", ["?limit=0", "?limit=51", "?limit=x", "?limit=", "?limit=1&limit=2", "?page=2"])
def test_bad_query(w, query):
    r = w.client.get(LIST + query, headers=member(w))
    assert (r.status_code, code(r)) == (422, "INVALID_INPUT")


def test_history_says_which_product_is_medicine(w):
    me = member(w)
    w.run(me, product_name="Granola")
    w.reco.tamper = lambda r: (setattr(r, "medicine", True), r.items.clear())
    w.run(me, product_name="Pain relief")
    items = {i["product"]["name"]: i for i in listed(w, me)}
    assert items["Granola"]["product"]["medicine"] is False and items["Granola"]["alternative"]
    assert items["Pain relief"]["product"]["medicine"] is True and items["Pain relief"]["alternative"] is None


def test_only_the_member_and_only_completed(w):
    me, other = member(w), member(w, login_id="member02")
    w.run(A, product_name="guest")
    mine = w.run(me, product_name="x")["analysis_id"]
    theirs = w.run(other, product_name="x")["analysis_id"]
    w.submit(me, product_name="queued")
    job = w.store.lease_next()
    w.store.fail(job["id"], job["lease"], "DEPENDENCY_FAILED", False)
    w.submit(me, product_name="still queued")
    assert [i["analysis_id"] for i in listed(w, me, "?limit=50")] == [mine]
    assert [i["analysis_id"] for i in listed(w, other)] == [theirs]
    for r in (w.client.get(LIST, headers=A), wipe(w, A)):
        assert (r.status_code, code(r)) == (401, "AUTH_REQUIRED")


@pytest.mark.parametrize("before, after, changed", [
    (["milk"], ["milk", "peanut"], True), (["milk", "peanut"], ["milk"], True),
    (["milk", "peanut"], ["peanut", "milk"], False), (["milk"], [], True), (None, [], True), (None, None, False)])
def test_changed_allergies_hide_the_alternative(w, before, after, changed):
    me = w.member()
    if before is not None:
        w.allergies(me, before, "/me/allergies")
    w.run(me, page_url=URL)
    if after is not None:
        w.allergies(me, after, "/me/allergies")
    [item] = listed(w, me)
    assert item["allergies_changed"] is changed and (item["alternative"] is None) is changed


def test_vanished_product_and_no_alternative(w):
    me = member(w)
    w.run(me, page_url=URL)
    w.store._products.clear()
    [item] = listed(w, me)
    assert item["alternative"] is None and item["allergies_changed"] is False and item["product"]["name"]


def test_delete_history_keeps_the_account_and_blocks_late_results(w):
    me, other = member(w), member(w, login_id="member02")
    done = w.run(me, product_name="x")["analysis_id"]
    w.run(other, product_name="x")
    w.submit(me, image=PNG)
    job = w.store.lease_next()
    r = wipe(w, me)
    assert (r.status_code, r.content) == (204, b"")
    with pytest.raises(LeaseLost):
        w.store.complete(job["id"], job["lease"], {})
    assert not process_one(w.deps)
    assert listed(w, me) == [] and len(listed(w, other)) == 1
    assert w.client.get(f"/analyses/{done}", headers=me).status_code == 404
    assert w.client.get("/me/allergies", headers=me).json()["data"]["allergies"] == ["milk"]
    assert all(j["owner"].id != w.store.find_member("member01")[0] for j in w.store._jobs.values())


@pytest.mark.parametrize("body", [{"scope": "all"}, {"scope": None}, {}, {"scope": "history", "x": 1}])
def test_bad_deletion_body_deletes_nothing(w, body):
    me = member(w)
    w.run(me, product_name="x")
    r = w.client.post(DELETE, json=body, headers=me)
    assert (r.status_code, code(r)) == (422, "INVALID_INPUT") and len(listed(w, me)) == 1


def test_same_time_is_ordered_by_id_and_30_days_old_is_left_out(w):
    me = member(w)
    ids = []
    for _ in range(3):
        ids.append(w.run(me, product_name="x")["analysis_id"])
    for job in w.store._jobs.values():
        job["created_at"] = w.clock.now
    assert [i["analysis_id"] for i in listed(w, me)] == sorted(ids, reverse=True)
    owner = Owner("member", w.store.find_member("member01")[0])
    w.clock.now += 30 * 86400  # not purged yet
    assert w.store.list_analyses(owner, 20) == [] and w.store.get_products([]) == {}
