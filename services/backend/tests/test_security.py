"""Regressions for the findings in the security review of 21b79e2 (numbers are the review's)."""
import asyncio
import threading
import time
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.datastructures import UploadFile

from services.backend import app as api
from services.backend.memory import GUEST_KEEP_SECONDS, MAX_GUESTS
from services.backend.tests.fakes import product
from services.backend.tests.test_api import A, PNG, URL, code, evidence, w  # noqa: F401 (fixture)

LOGIN = "/v2/auth/login"
REAL_SCRYPT = dict(api.SCRYPT)  # read at import, before conftest lowers the cost


def from_ip(w, ip):
    return TestClient(w.app, client=(ip, 1000))


def ids(d):
    return [a["product"]["product_id"] for a in d["alternatives"]]


def view(w, **over):
    w.catalog.by_url[URL] = product("viewed", **over)


@pytest.mark.parametrize("extra", [{"image": PNG}, {"product_name": "Peanut Crunch"}])
def test_01_photo_or_other_name_is_never_not_detected(w, extra):
    w.allergies(A, ["peanut"])
    w.vision.ingredients = ["peanut"]
    d = w.run(A, page_url=URL, **extra)
    assert d["allergy"]["ingredient_status"] == "partial" and evidence(d["allergy"]) != {"peanut": "not_detected"}
    assert w.vision.calls == (1 if "image" in extra else 0)


def test_01_same_name_in_other_case_and_spacing_stays_complete(w):
    w.allergies(A, ["peanut"])
    assert w.run(A, page_url=URL, product_name="ITEM  viewed")["allergy"]["ingredient_status"] == "complete"


@pytest.mark.parametrize("over", [{"ingredients": "   \n "}, {"ingredients": "\u200b"}, {"ingredients": "---"},
                                  {"allergens_declared": "peanut"}, {"allergen_notice_raw": 5}])
def test_02_blank_or_malformed_catalog_text_is_not_complete(w, over):
    w.allergies(A, ["peanut"])
    view(w, **over)
    w.store.put_products([product("safe", **over)])
    d = w.run(A, page_url=URL)
    assert evidence(d["allergy"]) == {"peanut": "unknown"} and "safe" not in ids(d)


def not_applicable(r):
    r.viewed["ingredient_status"] = "not_applicable"


def not_applicable_alternative(r):
    for item in r.items:
        item["allergy"]["ingredient_status"] = "not_applicable"
        for x in item["allergy"]["results"]:
            x.update(evidence="unknown", basis=[])


def less_careful(r):
    r.viewed["ingredient_status"] = "partial"


@pytest.mark.parametrize("tamper, fields", [
    (not_applicable, {"ingredients_text": "oats", "selected_domain": "food"}),
    (not_applicable_alternative, {"ingredients_text": "oats", "selected_domain": "food"}),
    (less_careful, {"product_name": "Oats", "selected_domain": "food"})])
def test_03_status_less_careful_than_ours_is_rejected(w, tamper, fields):
    w.allergies(A, ["peanut"])
    w.reco.tamper = tamper
    assert w.run(A, **fields)["state"] == "failed"


BAD_LINKS = ['https://shop.example.com@evil.example/" onmouseover="alert(1)', "https://169.254.169.254/latest/",
             "https://evil.example/a", "https://evil.example\\.shop.example.com/", "https://shop.example.com.evil.example/",
             "https://shop.exa\tmple.com/", "https://evilshop.example.com/", "https://shop.example.com:99999/",
             "http://shop.example.com/", "https://127.0.0.1/", "https://[::1]/"]


@pytest.mark.parametrize("link", BAD_LINKS)
def test_04_bad_links_are_removed(w, link):
    w.store.put_products([product("safe", url=link, image_url=link)])
    d = w.run(A, product_name="x")
    shown = next(a["product"] for a in d["alternatives"] if a["product"]["product_id"] == "safe")
    assert shown["url"] is None and shown["image_url"] is None


def test_04_links_are_denied_by_default_and_allowed_per_host(w):
    analysis_id = w.run(A, product_name="x")["analysis_id"]
    default = TestClient(api.create_app(w.deps, workers=0))
    d = default.get(f"/analyses/{analysis_id}", headers=A).json()["data"]
    assert d["alternatives"] and all(a["product"]["url"] is None for a in d["alternatives"])
    w.store.put_products([product("safe", image_url="https://img.shop.example.com/a.png")])
    client = TestClient(api.create_app(w.deps, workers=0, link_hosts=["shop.example.com"]))
    data = client.get(f"/analyses/{analysis_id}", headers=A).json()["data"]
    safe = data["alternatives"][0]["product"]
    assert safe["url"] == "https://shop.example.com/safe" and safe["image_url"] == "https://img.shop.example.com/a.png"


@pytest.mark.parametrize("host", ["*", "*.example.com", "127.0.0.1", "https://shop.example.com"])
def test_04_bad_host_setting_refuses_to_start(w, host):
    with pytest.raises(ValueError):
        api.create_app(w.deps, link_hosts=[host])


def request_from(host):
    return SimpleNamespace(client=SimpleNamespace(host=host))


def entries(hits):
    return sum(len(v) if isinstance(v, dict) else 1 for v in hits.values())


def test_05_rate_limit_memory_is_bounded(w):
    limits = api.RateLimit()
    for i in range(12000):
        limits.check(request_from(f"10.{i >> 16}.{i >> 8 & 255}.{i & 255}"), "auth", 10, 1000.0)
    assert entries(limits.hits) <= 10000


@pytest.mark.parametrize("hosts, blocked", [
    ([f"2001:db8::{i}" for i in range(1, 8)], True),
    (["192.0.2.1", "::ffff:192.0.2.1"] * 4, True),
    ([f"::ffff:192.0.2.{i}" for i in range(1, 8)], False)])
def test_05_ipv6_is_grouped_by_64_and_mapped_ipv4_is_not(hosts, blocked):
    limits = api.RateLimit()
    try:
        for host in hosts:
            limits.check(request_from(host), "auth", 6, 1000.0)
        assert not blocked
    except api.ApiError:
        assert blocked


def test_06_guest_allergy_writes_are_limited(w):
    statuses = {w.client.put("/guest/allergies", json={"allergies": []}, headers={"X-Guest-Key": f"{i:040}"}).status_code
                for i in range(200)}
    assert statuses == {200, 429}


def test_06_store_is_capped_without_dropping_anyone(w):
    w.store.max_guests = 2
    keys = [{"X-Guest-Key": c * 40} for c in "abc"]
    for key in keys[:2]:
        w.allergies(key, ["milk"])
    r = w.client.put("/guest/allergies", json={"allergies": ["milk"]}, headers=keys[2])
    assert (r.status_code, code(r)) == (503, "UNAVAILABLE")
    w.allergies(keys[0], ["peanut"])
    assert w.client.get("/guest/allergies", headers=keys[1]).json()["data"]["allergies"] == ["milk"]


def test_06_supported_list_is_cached_briefly_and_an_outage_is_not_hidden(w):
    calls, real = [], w.reco.supported_allergens
    w.reco.supported_allergens = lambda: calls.append(1) or real()
    for _ in range(3):
        assert w.client.get("/guest/allergies", headers=A).status_code == 200
    assert len(calls) == 1
    w.clock.now += 61
    w.reco.supported_allergens = lambda: (_ for _ in ()).throw(api.Unavailable())
    assert w.client.get("/guest/allergies", headers=A).status_code == 503


def test_06_polling_is_not_blocked_but_is_bounded(w):
    path = "/analyses/" + w.submit(A, product_name="x").json()["data"]["analysis_id"]
    statuses = [w.client.get(path, headers=A).status_code for _ in range(1300)]
    assert set(statuses[:600]) == {200} and statuses[-1] == 429


@pytest.mark.parametrize("category", ["cosmetic", "general_product"])
@pytest.mark.parametrize("codes", [["peanut"], []])
def test_07_cosmetics_are_handled_like_any_non_food(w, category, codes):
    w.allergies(A, codes)
    w.store.put_products([product("safe", None, domain="product", evidence_status=None)])
    w.vision.category, w.vision.ingredients = category, []
    d = w.run(A, image=PNG)
    assert d["product"]["domain"] == "product" and d["allergy"]["ingredient_status"] == "not_applicable"
    assert evidence(d["allergy"]) == {c: "unknown" for c in codes}
    assert d["alternatives"][ids(d).index("safe")]["allergy"]["ingredient_status"] == "not_applicable"
    w.vision.ingredients = ["water", "peanut oil"]
    d = w.run(A, image=PNG)
    assert d["product"]["domain"] == "product" and d["allergy"]["ingredient_status"] == "partial"
    assert evidence(d["allergy"]) == {c: "contains" for c in codes}


def test_07_a_food_signal_still_wins_over_cosmetic(w):
    w.allergies(A, ["peanut"])
    w.vision.category, w.vision.ingredients = "cosmetic", []
    for fields in ({"page_url": URL}, {"selected_domain": "food"}):
        d = w.run(A, image=PNG, **fields)
        assert d["product"]["domain"] == "food" and d["allergy"]["ingredient_status"] != "not_applicable"
        assert evidence(d["allergy"]) == {"peanut": "unknown"}


def test_07_vision_error_is_not_hidden_and_choosing_product_is_not_enough(w):
    w.allergies(A, ["peanut"])
    w.store.put_products([product("safe", domain="product", evidence_status=None)])
    w.vision.fail = True
    d = w.run(A, image=PNG, product_name="Peanut Cookie Box", selected_domain="product")
    assert d["allergy"]["ingredient_status"] == "error" and "safe" not in ids(d)
    d = w.run(A, product_name="Peanut Cookie Box", selected_domain="product")
    assert d["product"]["domain"] == "unknown" and "safe" not in ids(d)


def attempts(w, login_id, path_ips, password="wrong-password"):
    return [from_ip(w, ip).post(LOGIN, json={"login_id": login_id, "password": password}).status_code
            for ip in path_ips]


@pytest.mark.parametrize("login_id", ["member01", "nobody01"])
def test_08_one_account_cannot_be_guessed_from_many_addresses(w, login_id):
    w.member()
    assert attempts(w, login_id, [f"10.0.0.{i}" for i in range(1, 31)]) == [401] * 20 + [429] * 10


def test_08_odd_unicode_in_the_id_is_still_just_wrong(w):
    r = w.client.post(LOGIN, content=b'{"login_id":"\\ud800","password":"x"}', headers={"Content-Type": "application/json"})
    assert r.status_code == 401


def test_08_the_owner_is_not_locked_out(w):
    w.member()  # signs in from the default test address
    attempts(w, "member01", [f"10.0.0.{i}" for i in range(1, 31)])
    assert w.client.post(LOGIN, json={"login_id": "MEMBER01", "password": "password123"}).status_code == 200
    w.clock.now += 61  # a short window, not a lock
    assert attempts(w, "member01", ["10.9.9.9"], "password123") == [200]


def test_08_withdrawal_password_cannot_be_guessed_from_many_addresses(w):
    member = w.member()
    statuses = [from_ip(w, f"10.0.0.{i}").request("DELETE", "/me", json={"current_password": "wrong-password"},
                                                  headers=member).status_code for i in range(1, 9)]
    assert statuses == [403] * 5 + [429] * 3


@pytest.mark.parametrize("over", [{"currency": "KRW", "price": "15000"}, {"currency": None}, {"price": "1,000"},
                                  {"price": 4.99}, {"price": "4.99\n"}])
def test_09_only_usd_prices_are_offered(w, over):
    w.store.put_products([product("safe", **over)])
    d = w.run(A, product_name="x")
    assert "safe" not in [a["product"]["product_id"] for a in d["alternatives"]]


def test_09_currency_changed_after_analysis_drops_the_alternative(w):
    d = w.run(A, product_name="x")
    w.store.put_products([product("safe", currency="KRW", price="15000")])
    assert "safe" not in [a["product"]["product_id"] for a in w.get(A, d["analysis_id"])["alternatives"]]


def test_10_security_headers_on_every_kind_of_response(w):
    client = TestClient(api.create_app(w.deps, workers=0, cors_origins=["https://web.example"]))
    origin = {"Origin": "https://web.example"}
    preflight = client.options("/analyses", headers={**origin, "Access-Control-Request-Method": "POST"})
    big = client.put("/guest/allergies", content=b" " * (api.MAX_JSON + 1), headers={**A, **origin})
    assert big.status_code == 413 and big.headers["access-control-allow-origin"] == origin["Origin"]
    for r in (preflight, big, client.get("/health"), client.get("/nowhere")):
        assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"
        assert r.headers["referrer-policy"] == "no-referrer" and r.headers["cache-control"] == "no-store"
        assert r.headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"


@pytest.mark.parametrize("over, gone", [({"name": {"x": 1}}, True), ({"name": "a\x00b"}, True),
                                        ({"name": "x" * 501}, True), ({"condition": ["new"]}, False),
                                        ({"availability": "a\x1bb"}, False)])
def test_10_malformed_catalog_fields_are_not_passed_through(w, over, gone):
    w.store.put_products([product("safe", **over)])
    d = w.run(A, product_name="x")
    shown = {a["product"]["product_id"]: a["product"] for a in w.get(A, d["analysis_id"])["alternatives"]}
    assert ("safe" not in shown) if gone else shown["safe"][next(iter(over))] == "unknown"


def test_10_non_text_catalog_name_is_not_echoed(w):
    view(w, name=["<x>"])
    assert w.run(A, page_url=URL)["product"]["name"] is None


def test_11_image_is_read_no_further_than_the_limit(w, monkeypatch):
    sizes, real = [], UploadFile.read

    async def read(self, size=-1):
        sizes.append(size)
        return await real(self, size)

    monkeypatch.setattr(UploadFile, "read", read)
    assert w.submit(A, image=PNG).status_code == 202
    assert sizes == [api.MAX_IMAGE + 1]


def test_12_hash_records_its_parameters(w, monkeypatch):
    monkeypatch.setattr(api, "SCRYPT", REAL_SCRYPT)
    stored = api.hash_password("password123")
    assert stored.startswith("scrypt$n=8192,r=8,p=10$") and api.check_password("password123", stored)
    assert not api.check_password("password124", stored)


@pytest.mark.parametrize("origin", ["*", " * ", "https://*.example.com", "web.example", "ftp://web.example",
                                    "https://web.example/path"])
def test_13_bad_cors_origin_refuses_to_start(w, origin):
    with pytest.raises(ValueError):
        api.create_app(w.deps, cors_origins=[origin])


def test_13_spaces_around_origins_are_ignored(w):
    client = TestClient(api.create_app(w.deps, workers=0, cors_origins=[" https://web.example "]))
    r = client.get("/health", headers={"Origin": "https://web.example"})
    assert r.headers["access-control-allow-origin"] == "https://web.example"


# --- re-check of the worktree (N-1 .. N-8) ---

def signup(client, login_id="member01", password="password123"):
    body = {"login_id": login_id, "password": password, "consent_version": "v1", "consent_accepted": True}
    return client.post("/v2/auth/signup", json=body)


def test_n1_password_work_is_capped_and_off_the_shared_pool(w, monkeypatch):
    signup(w.client)
    release, lock, running, peak, threads = threading.Event(), threading.Lock(), [0], [0], set()
    real = api.hashlib.scrypt

    def slow(*args, **kwargs):
        with lock:
            running[0] += 1
            peak[0] = max(peak[0], running[0])
            threads.add(threading.current_thread().name)
        release.wait(5)
        with lock:
            running[0] -= 1
        return real(*args, **kwargs)

    monkeypatch.setattr(api.hashlib, "scrypt", slow)

    async def burst():
        def client(i):
            transport = httpx.ASGITransport(app=w.app, client=(f"10.1.0.{i}", 1))
            return httpx.AsyncClient(transport=transport, base_url="http://t")

        tasks = [asyncio.create_task(client(i).post(LOGIN, json={"login_id": f"user{i:04}", "password": "x"}))
                 for i in range(40)]
        await asyncio.sleep(0.5)
        refused = [t.result() for t in tasks if t.done()]
        release.set()
        return refused, await asyncio.gather(*tasks)

    refused, answers = asyncio.run(burst())
    assert peak[0] <= 4 and all(name.startswith("password") for name in threads)
    assert refused and all(r.status_code == 503 and r.headers["retry-after"] for r in refused)
    assert {r.status_code for r in answers} == {401, 503}


def test_n1_taken_id_is_refused_without_hashing(w, monkeypatch):
    assert signup(w.client).status_code == 201
    calls = []
    real = api.hashlib.scrypt
    monkeypatch.setattr(api.hashlib, "scrypt", lambda *a, **k: calls.append(1) or real(*a, **k))
    assert code(signup(w.client)) == "LOGIN_ID_TAKEN" and not calls


def non_food_viewed(w, **over):
    view(w, **{"ingredients": None, "domain": "product", "evidence_status": None, "name": "Soap", **over})
    w.store.put_products([product("safe", None, domain="product", evidence_status=None)])


@pytest.mark.parametrize("over", [{"allergen_notice_raw": "Contains peanut"}, {"cross_contact_raw": "peanut line"},
                                  {"allergens_declared": ["peanut"]}])
def test_n2_a_label_on_the_viewed_item_turns_the_exception_off(w, over):
    w.allergies(A, ["peanut"])
    non_food_viewed(w, **over)
    d = w.run(A, page_url=URL)
    assert d["state"] == "completed" and d["allergy"]["ingredient_status"] != "not_applicable" and "safe" not in ids(d)
    assert w.reco.calls[-1]["ingredient_status"] != "not_applicable"


@pytest.mark.parametrize("status, shown", [("error", False), ("partial", True), ("not_found", False)])
def test_n2_the_exception_follows_the_checked_viewed_block(w, status, shown):
    w.allergies(A, ["peanut"])
    non_food_viewed(w)
    assert "safe" in ids(w.run(A, page_url=URL))
    w.reco.tamper = lambda r: r.viewed.update(ingredient_status=status)
    d = w.run(A, page_url=URL)
    assert d["state"] == "completed" and ("safe" in ids(d)) is shown


def test_n2_an_unrecognised_photo_turns_the_exception_off(w):
    w.allergies(A, ["peanut"])
    non_food_viewed(w)
    w.vision.category, w.vision.ingredients = "unknown", []
    d = w.run(A, page_url=URL, image=PNG)
    assert d["allergy"]["ingredient_status"] != "not_applicable" and "safe" not in ids(d)


def test_n2_an_alternative_with_a_list_keeps_its_own_status(w):
    w.allergies(A, ["peanut"])
    non_food_viewed(w)
    w.store.put_products([product("safe", "Aqua, seed oil", domain="product", evidence_status=None)])
    d = w.run(A, page_url=URL)
    assert d["alternatives"][ids(d).index("safe")]["allergy"]["ingredient_status"] == "partial"


@pytest.mark.parametrize("over", [{"allergens_declared": [123, None]}, {"allergens_declared": [{}]}, {"name": None}])
def test_n3_declared_list_must_hold_only_text(w, over):
    w.allergies(A, ["peanut"])
    view(w, **over)
    d = w.run(A, page_url=URL)
    assert evidence(d["allergy"]) == {"peanut": "unknown"}
    assert all(isinstance(x, str) for x in w.reco.calls[-1]["allergens_declared"])


def guest_put(w, i, client=None):
    return (client or w.client).put("/guest/allergies", json={"allergies": []}, headers={"X-Guest-Key": f"{i:040}"})


def test_n4_new_guests_per_address_are_limited(w):
    statuses = []
    for i in range(301):
        w.clock.now += 1
        statuses.append(guest_put(w, i).status_code)
    assert statuses == [200] * 300 + [429]
    assert int(guest_put(w, 300).headers["retry-after"]) > 60
    assert guest_put(w, 299).status_code == 200  # existing profiles can still be changed
    assert guest_put(w, 301, from_ip(w, "192.0.2.9")).status_code == 200
    w.clock.now += 600
    assert guest_put(w, 0).status_code == 200  # expired, so new again, in the next window


def test_n4_heartbeats_do_not_use_up_the_saving_limit(w):
    key = {"X-Guest-Key": "h" * 40}
    for _ in range(api.ALLERGIES_PER_MINUTE):
        assert w.client.get("/guest/allergies", headers=key).status_code == 200
    assert w.client.get("/guest/allergies", headers=key).status_code == 200
    assert guest_put(w, 1).status_code == 200


def test_n4_one_address_cannot_keep_the_memory_store_full():
    per_minute = api.ALLERGIES_PER_MINUTE + api.READS_PER_MINUTE + api.SUBMITS_PER_MINUTE  # each keeps one guest alive
    minutes = GUEST_KEEP_SECONDS // 60 + 1  # fixed windows touching one retention period
    assert minutes * per_minute + 2 * api.NEW_GUESTS_PER_WINDOW < MAX_GUESTS


def test_n4_guest_count_is_kept_not_scanned(w):
    w.store.max_guests = 2
    member = w.member()
    w.allergies(member, ["milk"], "/me/allergies")
    assert [guest_put(w, i).status_code for i in range(3)] == [200, 200, 503]
    assert w.client.delete("/guest/allergies", headers={"X-Guest-Key": f"{0:040}"}).status_code == 204
    assert guest_put(w, 2).status_code == 200 and guest_put(w, 3).status_code == 503
    w.clock.now += 31 * 86400
    w.store.purge()
    assert guest_put(w, 3).status_code == 200 and w.store._guest_count == 1


def test_n5_one_address_cannot_lock_an_account(w):
    signup(w.client)
    for _ in range(3):  # three minutes of guessing from one address
        attempts(w, "member01", ["10.0.0.1"] * 10)
        assert from_ip(w, "10.0.0.2").post(LOGIN, json={"login_id": "member01", "password": "password123"}).status_code == 200
        w.clock.now += 61


def test_n5_the_account_total_still_stops_many_addresses(w):
    signup(w.client)
    statuses = attempts(w, "member01", [f"10.0.0.{i}" for i in range(1, 31)])
    assert statuses == [401] * 20 + [429] * 10


def test_n5_a_reused_id_inherits_no_trust(w):
    member = w.member("reuse001")  # signs in from the test address
    assert w.client.request("DELETE", "/me", json={"current_password": "password123"}, headers=member).status_code == 204
    signup(w.client, "reuse001")
    w.clock.now += 61
    assert [w.client.post(LOGIN, json={"login_id": "reuse001", "password": "nope"}).status_code
            for _ in range(6)] == [401] * 5 + [429]


def test_n5_logout_is_limited(w):
    statuses = [w.client.post("/v2/auth/logout", headers={"Authorization": "Bearer no"}).status_code for _ in range(40)]
    assert statuses[0] == 401 and statuses[-1] == 429


@pytest.mark.parametrize("port, kept", [("", True), (":443", True), (":8443", False), (":80", False), (":0", False),
                                        (":", False)])
def test_n6_only_the_https_port_is_linked(w, port, kept):
    link = f"https://shop.example.com{port}/x"
    w.store.put_products([product("safe", url=link)])
    d = w.run(A, product_name="x")
    assert d["alternatives"][ids(d).index("safe")]["product"]["url"] == (link if kept else None)


def test_n7_one_refresh_serves_concurrent_requests(w):
    calls = []
    real = w.reco.supported_allergens
    w.reco.supported_allergens = lambda: calls.append(1) or time.sleep(0.2) or real()

    async def burst():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=w.app), base_url="http://t") as client:
            return await asyncio.gather(*(client.get("/guest/allergies", headers=A) for _ in range(10)))

    assert {r.status_code for r in asyncio.run(burst())} == {200} and len(calls) == 1


def test_n8_viewed_name_has_no_control_characters(w):
    view(w, name="Bad\x00\x1b[31mName")
    assert w.run(A, page_url=URL)["product"]["name"] == "Bad[31mName"


def test_n8_condition_and_availability_are_enums(w):
    w.store.put_products([product("safe", condition="<svg onload=1>", availability=None)])
    d = w.run(A, product_name="x")
    shown = d["alternatives"][ids(d).index("safe")]["product"]
    assert shown["condition"] == "unknown" and shown["availability"] == "unknown"


@pytest.mark.parametrize("origin", ["https://web.example:99999", "https://web.example:0"])
def test_n8_origin_port_must_exist(w, origin):
    with pytest.raises(ValueError):
        api.create_app(w.deps, cors_origins=[origin])


@pytest.mark.parametrize("over, expected", [({"ingredients": "Aqua, seed oil"}, "partial"),
                                            ({"ingredients": None, "allergen_notice_raw": "Made in Korea"}, "not_found")])
def test_n2_a_labelled_alternative_is_never_called_unchecked(w, over, expected):
    w.allergies(A, ["peanut"])
    non_food_viewed(w)
    w.store.put_products([product("safe", domain="product", evidence_status=None, **over)])

    def tamper(r):
        for item in r.items:
            if item["product_id"] == "safe":
                item["allergy"]["ingredient_status"] = "not_applicable"

    w.reco.tamper = tamper
    d = w.run(A, page_url=URL)
    assert d["alternatives"][ids(d).index("safe")]["allergy"]["ingredient_status"] == expected


def test_n7_an_outage_is_not_retried_once_per_waiting_request(w):
    calls, real = [], w.reco.supported_allergens

    def down():
        calls.append(1)
        time.sleep(0.2)
        raise api.Unavailable()

    w.reco.supported_allergens = down

    async def burst():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=w.app), base_url="http://t") as client:
            return await asyncio.gather(*(client.get("/guest/allergies", headers=A) for _ in range(10)))

    assert {r.status_code for r in asyncio.run(burst())} == {503} and len(calls) == 1
    w.reco.supported_allergens = real
    assert w.client.get("/guest/allergies", headers=A).status_code == 200


@pytest.mark.parametrize("extra", [{}, {"image": PNG}])
def test_n9_another_name_on_a_general_product_page_gets_no_exception(w, extra):
    w.allergies(A, ["milk"])
    w.store.put_products([product("safe", None, domain="product", evidence_status=None)])
    w.vision.category, w.vision.ingredients = "general_product", []
    w.catalog.by_url[URL] = product("viewed", None, name="Headphones", domain="product", evidence_status=None)
    d = w.run(A, page_url=URL, product_name="Whey Cookies", **extra)
    assert d["product"]["domain"] == "unknown" and d["allergy"]["ingredient_status"] == "not_found"
    assert evidence(d["allergy"]) == {"milk": "contains"} and "safe" not in ids(d)
    d = w.run(A, page_url=URL, product_name=" headphones ", **extra)
    assert d["product"]["domain"] == "product" and d["allergy"]["ingredient_status"] == "not_applicable"
    assert "safe" in ids(d)


def test_n10_a_returned_count_leaves_no_entry_that_pushes_others_out(monkeypatch):
    monkeypatch.setattr(api, "MAX_RATE_KEYS", 3)
    limits = api.RateLimit()
    limits.check(None, "account", 20, 0, "victim")
    for i in range(10):
        limits.check(None, "account", 20, 0, f"other{i}")
        limits.undo("account", f"other{i}")
    assert list(limits.hits["account"]) == [api.sha("victim")]


def test_cosmetic_with_ingredients_still_gets_unchecked_non_food_alternatives(w):
    w.allergies(A, ["milk"])
    w.store.put_products([
        product("safe", None, domain="product", evidence_status=None),
        product("vague", "Water, glycerin", domain="product", evidence_status=None),
        product("milky", "Water, whey", domain="product", evidence_status=None),
        product("noprice", "Water, glycerin", evidence_status="not_reported"),  # food: never an unchecked alternative
    ])
    w.vision.category, w.vision.ingredients = "cosmetic", ["water", "whey"]
    d = w.run(A, image=PNG)
    assert d["product"]["domain"] == "product" and d["allergy"]["ingredient_status"] == "partial"
    assert evidence(d["allergy"]) == {"milk": "contains"}
    shown = {a["product"]["product_id"]: a["allergy"] for a in d["alternatives"]}
    assert {i: (b["ingredient_status"], evidence(b)) for i, b in shown.items()} == {
        "safe": ("not_applicable", {"milk": "unknown"}), "vague": ("partial", {"milk": "unknown"})}
    assert d["allergy_excluded"]["allergen"] == 1
    d = w.run(A, image=PNG, selected_domain="food")  # a food viewed item gets no exception
    assert d["alternatives"] == []
