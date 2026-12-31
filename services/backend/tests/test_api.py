import asyncio
import logging
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from services.backend import app as api
from services.backend.memory import MemoryStore
from services.backend.ports import Gone, LeaseLost, Owner, RecoResult, TooMany, VisionReading
from services.backend.tests.fakes import FakeCatalog, FakeReco, FakeVision, product
from services.backend.worker import process_one

A = {"X-Guest-Key": "a" * 40}
B = {"X-Guest-Key": "b" * 40}
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
URL = "https://shop.example.com/viewed"


class Clock:
    now = 1_800_000_000.0

    def __call__(self):
        return self.now


class World:
    def __init__(self):
        self.clock = Clock()
        self.store = MemoryStore(self.clock)
        self.store.put_products([
            product("safe"),
            product("milky", "Oats, whey powder"),
            product("vague", evidence_status="not_reported"),
            product("noprice", price=None, currency=None),
        ])
        self.reco = FakeReco(self.store, ["safe", "milky", "vague", "noprice"])
        self.vision = FakeVision()
        self.catalog = FakeCatalog({URL: product("viewed", "Flour, whey")})
        self.deps = api.Deps(self.store, self.vision, self.catalog, self.reco, heartbeat=0.01)
        self.app = api.create_app(self.deps, workers=0, link_hosts=["shop.example.com"])
        self.client = TestClient(self.app)
        self.n = 0

    def allergies(self, headers, codes, path="/guest/allergies"):
        r = self.client.put(path, json={"allergies": codes}, headers=headers)
        assert r.status_code == 200, r.text
        return r.json()["data"]

    def submit(self, headers, image=None, **fields):
        self.clock.now += 11  # stay under 6 submissions a minute
        self.n += 1
        fields.setdefault("request_key", f"k{self.n}")
        files = [(k, (None, v)) for k, v in fields.items()]
        if image is not None:
            files.append(("image", ("user-name.png", image, "image/png")))
        return self.client.post("/analyses", files=files, headers=headers)

    def run(self, headers, **fields):
        r = self.submit(headers, **fields)
        assert r.status_code == 202, r.text
        assert process_one(self.deps)
        return self.get(headers, r.json()["data"]["analysis_id"])

    def get(self, headers, analysis_id):
        r = self.client.get(f"/analyses/{analysis_id}", headers=headers)
        assert r.status_code == 200, r.text
        return r.json()["data"]

    def member(self, login_id="member01"):
        body = {"login_id": login_id, "password": "password123", "consent_version": "v1", "consent_accepted": True}
        assert self.client.post("/v2/auth/signup", json=body).status_code == 201
        r = self.client.post("/v2/auth/login", json={"login_id": login_id, "password": "password123"})
        return {"Authorization": "Bearer " + r.json()["data"]["token"]}


@pytest.fixture
def w():
    return World()


def evidence(block):
    return {r["allergen"]: r["evidence"] for r in block["results"]}


def code(r):
    return r.json()["error"]["code"]


def test_saved_allergies_reach_recommendation_and_unsafe_alternatives_are_hidden(w):
    saved = w.allergies(A, ["milk", "kiwi_x"])
    assert saved["unsupported"] == ["kiwi_x"] and saved["owner_type"] == "guest"
    d = w.run(A, page_url=URL)
    assert w.reco.calls[-1]["allergies"] == ["milk", "kiwi_x"]
    assert d["state"] == "completed" and d["allergy"]["profile_saved"] is True
    assert d["allergy"]["unsupported"] == ["kiwi_x"] and evidence(d["allergy"]) == {"milk": "contains"}
    assert [a["product"]["product_id"] for a in d["alternatives"]] == ["safe"]
    assert d["alternatives"][0]["product"]["price"] == "4.99"
    assert d["allergy_excluded"] == {"allergen": 1, "unknown_ingredients": 1}


def test_stale_alternative_is_dropped_and_price_is_current(w):
    w.allergies(A, ["milk"])
    d = w.run(A, page_url=URL)
    w.store.put_products([product("safe", price="9.99")])
    assert w.get(A, d["analysis_id"])["alternatives"][0]["product"]["price"] == "9.99"
    w.store.put_products([product("safe", "Oats, whey")])
    assert w.get(A, d["analysis_id"])["alternatives"] == []


def test_no_saved_profile(w):
    d = w.run(A, product_name="Granola")
    assert d["allergy"]["profile_saved"] is False and d["allergy"]["results"] == []


@pytest.mark.parametrize("fields", [{"ingredients_text": "oats"}, {"image": PNG}, {"product_name": "Oats"}])
def test_pasted_and_image_input_is_never_not_detected(w, fields):
    w.allergies(A, ["peanut"])
    d = w.run(A, selected_domain="food", **fields)
    assert evidence(d["allergy"]) == {"peanut": "unknown"}
    assert d["allergy"]["ingredient_status"] != "complete"


def test_full_catalog_list_allows_not_detected_but_truncated_does_not(w):
    w.allergies(A, ["peanut"])
    assert evidence(w.run(A, page_url=URL)["allergy"]) == {"peanut": "not_detected"}
    w.catalog.by_url[URL] = product("viewed", "x" * 4000)
    assert evidence(w.run(A, page_url=URL)["allergy"]) == {"peanut": "unknown"}


def test_pasted_text_next_to_a_full_catalog_list_is_partial(w):
    w.allergies(A, ["peanut"])
    d = w.run(A, page_url=URL, ingredients_text="oats")
    assert d["allergy"]["ingredient_status"] == "partial" and evidence(d["allergy"]) == {"peanut": "unknown"}


def test_lease_is_renewed_while_vision_is_slow(w):
    read = w.vision.read_image

    def slow(image, name):
        for _ in range(2):  # 200 s in total, longer than one 120 s lease
            job = next(iter(w.store._jobs.values()))
            w.clock.now += 100
            limit = time.monotonic() + 5
            while job["lease_until"] < w.clock.now + 100 and time.monotonic() < limit:
                time.sleep(0.01)
        return read(image, name)

    w.vision.read_image = slow
    d = w.run(A, image=PNG)
    assert d["state"] == "completed" and next(iter(w.store._jobs.values()))["attempts"] == 1


def test_concurrent_submissions_and_leases(w):
    owner = Owner("guest", "g")

    def create(i):
        try:
            return w.store.create_analysis(owner, {"image": None}, {}, f"k{i}", "h")[0]["id"]
        except TooMany:
            return None

    with ThreadPoolExecutor(8) as pool:
        made = [x for x in pool.map(create, range(40)) if x]
        leased = [j["id"] for j in pool.map(lambda _: w.store.lease_next(), range(40)) if j]
    assert len(made) == 3 and sorted(leased) == sorted(made)


def missing_code(r):
    r.viewed["results"].pop()


def claims_complete(r):
    r.viewed["ingredient_status"] = "complete"
    for x in r.viewed["results"]:
        x.update(evidence="not_detected", basis=[])


def alternative_claims_complete(r):
    for item in r.items:
        item["allergy"]["ingredient_status"] = "complete"


def ghost_product(r):
    r.items[0]["product_id"] = "ghost"


def drops_code(r):
    r.viewed["applied"] = []
    r.viewed["results"] = []


@pytest.mark.parametrize("tamper", [missing_code, claims_complete, alternative_claims_complete, ghost_product,
                                    drops_code, lambda r: r.viewed.pop("results")])
def test_broken_recommendation_fails_the_analysis(w, tamper):
    w.allergies(A, ["milk"])
    w.reco.tamper = tamper
    d = w.run(A, ingredients_text="oats", selected_domain="food")
    assert d["state"] == "failed" and d["error"]["code"] == "DEPENDENCY_FAILED"
    assert d["allergy"] is None and d["alternatives"] == [] and d["product"] is None


def test_other_owner_and_missing_id_look_the_same(w):
    analysis_id = w.submit(A, product_name="x").json()["data"]["analysis_id"]
    member = w.member()
    bodies = []
    for headers, target in ((B, analysis_id), (member, analysis_id), (A, "an_missing")):
        r = w.client.get(f"/analyses/{target}", headers=headers)
        assert r.status_code == 404
        bodies.append(r.json()["error"])
    assert bodies[0] == bodies[1] == bodies[2]


def test_member_and_guest_are_separate_and_bad_token_is_not_downgraded(w):
    member = w.member()
    w.allergies(A, ["milk"])
    assert w.client.get("/me/allergies", headers=member).json()["data"]["saved"] is False
    w.allergies(member, ["peanut"], "/me/allergies")
    assert w.client.get("/guest/allergies", headers=A).json()["data"]["allergies"] == ["milk"]
    # the guest key sent along with a token is ignored
    d = w.run({**member, **A}, product_name="x")
    assert d["owner_type"] == "member" and d["allergy"]["applied"] == ["peanut"]
    for bad in ("Bearer nope", "Basic abc", "Bearer "):
        r = w.client.get(f"/analyses/{d['analysis_id']}", headers={**A, "Authorization": bad})
        assert (r.status_code, code(r)) == (401, "AUTH_REQUIRED")
        assert w.submit({**A, "Authorization": bad}, product_name="x").status_code == 401
    assert w.client.get("/me/allergies", headers=A).status_code == 401
    assert w.client.get("/guest/allergies", headers={**A, **member}).status_code == 422
    assert w.client.get("/guest/allergies", headers={"X-Guest-Key": "short"}).status_code == 401
    assert w.client.post("/v2/auth/logout", headers=member).status_code == 204
    assert w.client.get("/me/allergies", headers=member).status_code == 401


def test_signup_and_login_rules(w):
    w.member()
    body = {"login_id": "member01", "password": "password123", "consent_version": "v1", "consent_accepted": True}
    assert code(w.client.post("/v2/auth/signup", json=body)) == "LOGIN_ID_TAKEN"
    assert w.client.post("/v2/auth/signup", json={**body, "login_id": "other1", "consent_accepted": False}).status_code == 422
    wrong = w.client.post("/v2/auth/login", json={"login_id": "member01", "password": "nope"})
    unknown = w.client.post("/v2/auth/login", json={"login_id": "nobody", "password": "nope"})
    assert wrong.status_code == unknown.status_code == 401 and wrong.json()["error"] == unknown.json()["error"]
    assert w.store.find_member("member01")[1].count("password123") == 0


def test_login_id_ignores_case(w):
    w.member("sample01")
    body = {"login_id": "Sample01", "password": "password123", "consent_version": "v1", "consent_accepted": True}
    assert code(w.client.post("/v2/auth/signup", json=body)) == "LOGIN_ID_TAKEN"
    r = w.client.post("/v2/auth/login", json={"login_id": "SAMPLE01", "password": "password123"})
    assert r.status_code == 200


@pytest.mark.parametrize("viewed, alternative, shown", [
    ("catalog", "product", True), ("food", "product", False), ("catalog", "food", False),
    ("chosen", "product", False), (None, "product", False), ("catalog", "unknown", False)])
def test_unchecked_alternatives_are_shown_only_between_non_food(w, viewed, alternative, shown):
    w.allergies(A, ["milk"])
    w.store.put_products([product("safe", None, domain=alternative, evidence_status=None),
                          product("milky", "whey", domain="product")])
    w.reco.item_ids = ["safe", "milky"]
    w.catalog.by_url[URL] = product("viewed", None, domain="product", name="Headphones", evidence_status=None)
    fields = {"catalog": {"page_url": URL}, "food": {"selected_domain": "food"},
              "chosen": {"selected_domain": "product"}, None: {}}[viewed]
    d = w.run(A, product_name="Headphones", **fields)
    assert [a["product"]["product_id"] for a in d["alternatives"]] == (["safe"] if shown else [])
    assert d["allergy_excluded"]["allergen"] == 1  # 'contains' is hidden in every domain
    if shown:
        block = d["alternatives"][0]["allergy"]
        assert block["ingredient_status"] == "not_applicable" and evidence(block) == {"milk": "unknown"}
        assert d["allergy_excluded"]["unknown_ingredients"] == 0
        assert w.get(A, d["analysis_id"])["alternatives"]  # still there on the next read


def test_guest_delete_removes_analyses_images_and_blocks_late_results(w):
    w.allergies(A, ["milk"])
    done = w.run(A, product_name="x")["analysis_id"]
    other = w.run(B, product_name="x")["analysis_id"]
    running = w.submit(A, image=PNG).json()["data"]["analysis_id"]
    job = w.store.lease_next()
    assert w.client.delete("/guest/allergies", headers=A).status_code == 204
    for analysis_id in (done, running):
        assert w.client.get(f"/analyses/{analysis_id}", headers=A).status_code == 404
    with pytest.raises(LeaseLost):
        w.store.complete(job["id"], job["lease"], {})
    with pytest.raises(LeaseLost):
        w.store.renew(job["id"], job["lease"])
    assert [j["id"] for j in w.store._jobs.values()] == [other]


def test_request_key_and_active_limit(w):
    first = w.submit(A, product_name="a", request_key="same")
    for name in ("b", "c"):
        assert w.submit(A, product_name=name).status_code == 202
    again = w.submit(A, product_name="a", request_key="same")
    assert again.status_code == 200 and again.json()["data"]["analysis_id"] == first.json()["data"]["analysis_id"]
    assert code(w.submit(A, product_name="z", request_key="same")) == "REQUEST_KEY_CONFLICT"
    full = w.submit(A, product_name="d")
    assert full.status_code == 429 and full.headers["retry-after"] and full.json()["error"]["retryable"]
    assert w.submit(B, product_name="d").status_code == 202


def test_per_address_rate_limit(w):
    statuses = [w.client.post("/analyses", files={"request_key": (None, "r")}, headers=A).status_code for _ in range(7)]
    assert statuses == [422] * 6 + [429]


def test_too_large_is_refused_before_reading_everything(w):
    def call(headers, chunks):
        received, sent = [], []

        async def receive():
            received.append(1)
            head = b'--z\r\nContent-Disposition: form-data; name="image"; filename="a"\r\n\r\n'
            body = (head if len(received) == 1 else b"") + b"x" * api.MB
            return {"type": "http.request", "body": body, "more_body": len(received) < chunks}

        async def send(message):
            sent.append(message)

        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
                 "scheme": "http", "path": "/analyses", "raw_path": b"/analyses", "query_string": b"",
                 "root_path": "", "client": ("127.0.0.1", 1), "server": ("127.0.0.1", 80),
                 "headers": [(b"x-guest-key", b"a" * 40),
                             (b"content-type", b"multipart/form-data; boundary=z"), *headers]}
        asyncio.run(w.app(scope, receive, send))
        return sent[0]["status"], len(received)

    assert call([(b"content-length", b"99999999")], 100) == (413, 0)
    status, reads = call([], 100)  # chunked: counted as it arrives
    assert status == 413 and reads <= 4
    assert w.submit(A, image=b"\x89PNG\r\n\x1a\n" + b"0" * api.MAX_IMAGE).status_code == 413
    big = w.client.put("/guest/allergies", content=b" " * (api.MAX_JSON + 1), headers=A)
    assert code(big) == "TOO_LARGE"


def test_input_validation(w):
    assert code(w.submit(A, image=b"GIF89a....")) == "UNSUPPORTED_MEDIA_TYPE"
    assert w.submit(A).status_code == 422
    for url in ("ftp://x.example/a", "https://user:pw@x.example/", "https://", "https://x.example:99999/"):
        assert w.submit(A, page_url=url).status_code == 422
    assert w.submit(A, product_name="x", page_title="y").status_code == 422
    assert w.submit(A, product_name="x" * 501).status_code == 422
    twice = [("product_name", (None, "a")), ("product_name", (None, "b")), ("request_key", (None, "k"))]
    w.clock.now += 61
    assert w.client.post("/analyses", files=twice, headers=A).status_code == 422
    assert w.client.post("/analyses", json={}, headers=A).status_code == 415
    for body in ('{"allergies":[],"allergies":["milk"]}', '{"allergies":["Milk"]}', '{"allergies":"milk"}', "[", "{}"):
        r = w.client.put("/guest/allergies", content=body, headers={**A, "Content-Type": "application/json"})
        assert r.status_code == 422, body


def test_image_is_deleted_when_finished(w):
    r = w.submit(A, image=PNG)
    job_id = r.json()["data"]["analysis_id"]
    assert w.store._jobs[job_id]["input"]["image"] == PNG
    process_one(w.deps)
    assert w.store._jobs[job_id]["input"]["image"] is None


def test_vision_failure_keeps_going_only_with_other_evidence(w):
    w.allergies(A, ["peanut"])
    w.vision.fail = True
    d = w.run(A, image=PNG, product_name="Bar", selected_domain="food")
    assert d["allergy"]["ingredient_status"] == "error" and evidence(d["allergy"]) == {"peanut": "unknown"}
    assert w.run(A, image=PNG)["error"]["code"] == "DEPENDENCY_FAILED"
    w.vision.fail, w.vision.unreadable = False, True
    assert w.run(A, image=PNG)["error"]["code"] == "OCR_FAILED"
    assert w.run(A, page_url="https://shop.example.com/none")["error"]["code"] == "NOT_IN_CATALOG"


def test_late_result_from_a_lost_lease_is_rejected(w):
    job_id = w.submit(A, product_name="x").json()["data"]["analysis_id"]
    old = w.store.lease_next()
    w.clock.now += 121
    new = w.store.lease_next()
    assert new["id"] == job_id and new["lease"] != old["lease"]
    with pytest.raises(LeaseLost):
        w.store.complete(job_id, old["lease"], {"late": True})
    w.store.renew(job_id, new["lease"])
    w.store.complete(job_id, new["lease"], {"ok": 1})
    w.store.complete(job_id, new["lease"], {"ok": 1})  # same completion resent
    with pytest.raises(LeaseLost):
        w.store.complete(job_id, new["lease"], {"ok": 2})


def test_retries_then_fails_and_deadline_without_a_worker(w):
    w.reco.recommend = lambda **kw: (_ for _ in ()).throw(api.Unavailable())
    job_id = w.submit(A, product_name="x").json()["data"]["analysis_id"]
    for wait in (0, 5, 20):
        w.clock.now += wait
        assert process_one(w.deps)
    assert w.get(A, job_id)["error"] == {"code": "DEPENDENCY_FAILED", "retryable": True,
                                         "message": "Analysis failed. Allergens were not checked."}
    stuck = w.submit(A, product_name="y").json()["data"]["analysis_id"]
    w.clock.now += 601
    assert w.get(A, stuck)["error"]["code"] == "TIMEOUT"


def test_withdrawal_deletes_everything_and_late_work_cannot_restore_it(w):
    member = w.member()
    w.allergies(member, ["milk"], "/me/allergies")
    w.submit(member, image=PNG)
    job = w.store.lease_next()
    r = w.client.request("DELETE", "/me", json={"current_password": "wrong-password"}, headers=member)
    assert (r.status_code, code(r)) == (403, "INVALID_CREDENTIALS")
    owner = Owner("member", w.store.find_member("member01")[0])
    r = w.client.request("DELETE", "/me", json={"current_password": "password123"}, headers=member)
    assert r.status_code == 204
    with pytest.raises(LeaseLost):
        w.store.complete(job["id"], job["lease"], {})
    for again in (lambda: w.store.put_allergies(owner, ["milk"]),
                  lambda: w.store.create_session(owner.id, "h", w.clock.now + 9, "x"),
                  lambda: w.store.create_analysis(owner, {}, {}, "k", "h")):
        with pytest.raises(Gone):
            again()
    assert not (w.store._members or w.store._sessions or w.store._allergies or w.store._jobs)
    assert w.client.get("/me/allergies", headers=member).status_code == 401


def saved(w, headers=A, path="/guest/allergies"):
    return w.client.get(path, headers=headers).json()["data"]["saved"]


def status_of(w, analysis_id, headers=A):
    return w.client.get(f"/analyses/{analysis_id}", headers=headers).status_code


def test_guest_allergies_last_five_minutes_after_the_last_request(w):
    w.allergies(A, ["milk"])
    for _ in range(3):
        w.clock.now += 299
        assert saved(w)  # each read starts the five minutes again
    done = w.run(A, product_name="x")["analysis_id"]  # submitting and polling count too
    w.clock.now += 299
    assert status_of(w, done) == 200
    w.clock.now += 299
    assert saved(w)
    w.clock.now += 300
    assert not saved(w)  # not purged yet
    w.allergies(A, ["milk"])
    assert saved(w)
    assert w.client.delete("/guest/allergies", headers=A).status_code == 204
    assert not saved(w)


@pytest.mark.parametrize("codes", [["milk"], None])
def test_guest_analysis_is_gone_five_minutes_after_it_finished(w, codes):
    if codes:
        w.allergies(A, codes)
    done = w.run(A, product_name="x", request_key="same")["analysis_id"]
    w.clock.now += 299
    assert status_of(w, done) == 200  # reading does not extend it
    w.clock.now += 1
    assert status_of(w, done) == 404 and done not in w.store._jobs
    assert w.submit(A, product_name="x", request_key="same").status_code == 202  # not the expired one


def test_a_running_guest_analysis_survives_and_keeps_its_allergies(w):
    w.allergies(A, ["milk"])
    job_id = w.submit(A, product_name="whey").json()["data"]["analysis_id"]
    w.clock.now += 400
    w.store.purge()
    assert not saved(w) and w.get(A, job_id)["state"] == "queued"
    assert process_one(w.deps)
    d = w.get(A, job_id)
    assert d["allergy"]["profile_saved"] is True and evidence(d["allergy"]) == {"milk": "contains"}


def test_after_expiry_nothing_reads_as_no_problem(w):
    w.allergies(A, ["milk"])
    w.clock.now += 300
    d = w.run(A, page_url=URL)
    assert d["allergy"]["profile_saved"] is False and d["allergy_excluded"] is None
    assert [d["allergy"][k] for k in ("applied", "unsupported", "results")] == [[], [], []]
    assert all(a["allergy"]["profile_saved"] is False and a["allergy"]["results"] == [] for a in d["alternatives"])


def test_members_are_kept_for_thirty_days(w):
    member, day = w.member(), 86400
    w.allergies(member, ["milk"], "/me/allergies")
    done = w.run(member, product_name="x")["analysis_id"]
    w.clock.now += 29 * day
    w.store.purge()
    member = {"Authorization": "Bearer " + w.client.post(
        "/v2/auth/login", json={"login_id": "member01", "password": "password123"}).json()["data"]["token"]}
    assert saved(w, member, "/me/allergies") and status_of(w, done, member) == 200
    w.clock.now += day
    assert saved(w, member, "/me/allergies") and status_of(w, done, member) == 404


def test_no_connection_is_a_failure_not_an_empty_result(w):
    w.deps.reco = None
    assert w.client.put("/guest/allergies", json={"allergies": []}, headers=A).status_code == 503
    assert w.store.get_allergies(Owner("guest", api.sha("a" * 40))) is None
    assert w.submit(A, product_name="x").status_code == 503
    w.deps.reco, w.deps.vision, w.deps.catalog = w.reco, None, None
    for fields in ({"image": PNG}, {"page_url": URL}):
        job_id = w.submit(A, **fields).json()["data"]["analysis_id"]
        for wait in (0, 5, 20):
            w.clock.now += wait
            process_one(w.deps)
        assert w.get(A, job_id)["error"]["code"] == "DEPENDENCY_FAILED"


def test_errors_and_logs_never_echo_input_or_keys(w, caplog):
    secret = "SECRETVALUE"
    caplog.set_level(logging.DEBUG, logger="coolpick.backend")

    def boom(**kw):
        raise ValueError(secret + kw["query"])

    w.reco.recommend = boom
    w.run(A, product_name=secret)
    bad = [
        w.submit(A, **{secret: "1"}, product_name="x"),
        w.submit(A, page_url=secret),
        w.client.put("/guest/allergies", json={secret: 1}, headers=A),
        w.client.put("/guest/allergies", content=secret, headers={**A, "Content-Type": "application/json"}),
        w.client.post("/analyses", content=secret, headers={**A, "Content-Type": "multipart/form-data; boundary=q"}),
        w.client.get("/nowhere/" + secret),
        w.client.patch("/guest/allergies", headers=A),
    ]
    w.store.get_allergies = lambda owner: (_ for _ in ()).throw(RuntimeError(secret))
    bad.append(w.client.get("/guest/allergies", headers=A))
    assert bad[-1].status_code == 500
    for r in bad:
        assert r.status_code >= 400 and secret not in r.text and "a" * 40 not in r.text
        assert set(r.json()) == {"error", "request_id"} and r.headers["cache-control"] == "no-store"
    assert caplog.records and secret not in caplog.text and "a" * 40 not in caplog.text


def test_health_and_cors(w):
    assert w.client.get("/health").json()["data"] == {"status": "ok"}
    client = TestClient(api.create_app(w.deps, workers=0, cors_origins=["https://web.example"]))
    r = client.options("/analyses", headers={"Origin": "https://web.example", "Access-Control-Request-Method": "POST",
                                            "Access-Control-Request-Headers": "x-guest-key"})
    assert r.headers["access-control-allow-origin"] == "https://web.example"
    r = client.get("/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in r.headers


def as_medicine(r, excluded=None):
    r.medicine, r.excluded = True, excluded
    r.items.clear()
    r.viewed["ingredient_status"] = "partial"
    for x in r.viewed["results"]:
        if x["evidence"] == "not_detected":
            x["evidence"] = "unknown"


@pytest.mark.parametrize("excluded", [None, {"allergen": None, "unknown_ingredients": None},
                                      {"allergen": 0, "unknown_ingredients": 0}])
def test_medicine_warns_without_alternatives_or_counts(w, excluded):
    w.allergies(A, ["milk", "peanut"])
    w.reco.tamper = lambda r: as_medicine(r, excluded)
    d = w.run(A, page_url=URL, ingredients_text="whey")
    assert d["state"] == "completed" and d["product"]["medicine"] is True
    assert evidence(d["allergy"]) == {"milk": "contains", "peanut": "unknown"}
    assert d["alternatives"] == [] and d["allergy_excluded"] is None


def test_recommendation_must_say_whether_it_is_medicine():
    with pytest.raises(TypeError, match="medicine"):
        RecoResult(viewed={}, items=[], excluded={}, domain="food")


def test_food_is_not_medicine(w):
    d = w.run(A, page_url=URL)
    assert d["product"]["medicine"] is False and d["alternatives"]


def medicine_with_items(r):
    items = list(r.items)
    as_medicine(r)
    r.items.extend(items)


def medicine_with_not_detected(r):
    as_medicine(r)
    r.viewed["results"][0].update(evidence="not_detected", basis=[])


def medicine_complete(r):
    as_medicine(r)
    r.viewed["ingredient_status"] = "complete"


@pytest.mark.parametrize("tamper", [medicine_with_items, medicine_with_not_detected, medicine_complete,
                                    lambda r: setattr(r, "medicine", 1), lambda r: setattr(r, "medicine", None)])
def test_broken_medicine_result_fails_the_analysis(w, tamper):
    w.allergies(A, ["peanut"])
    w.reco.tamper = tamper
    d = w.run(A, page_url=URL)
    assert d["state"] == "failed" and d["product"] is None


def unread(w, name, category="food", ingredients=()):
    w.vision.read_image = lambda image, hint: VisionReading("analysis_unavailable", name, category, list(ingredients))


def test_name_and_kind_are_used_when_the_label_cannot_be_read(w):
    w.allergies(A, ["peanut"])
    name = "esh rodu Fresh Whole Russet Potatoes , 5 lb Bag"
    unread(w, name)
    d = w.run(A, image=PNG)
    assert d["state"] == "completed" and d["product"] == {"name": name, "domain": "food", "medicine": False}
    assert d["allergy"]["ingredient_status"] == "error" and evidence(d["allergy"]) == {"peanut": "unknown"}


def test_ingredients_of_a_failed_reading_are_dropped_and_the_name_still_warns(w):
    w.allergies(A, ["milk", "peanut"])
    unread(w, "Whey\nDrink", ingredients=["peanut"])
    d = w.run(A, image=PNG)
    call = w.reco.calls[-1]
    assert (call["query"], call["ingredients"], call["ingredient_status"]) == ("Whey Drink", [], "error")
    assert evidence(d["allergy"]) == {"milk": "contains", "peanut": "unknown"}


@pytest.mark.parametrize("name", [None, "", "   ", "\n\t", "!!! --", "\u200b", 5, ["Milk"]])
def test_no_readable_name_is_still_ocr_failed(w, name):
    unread(w, name, ingredients=["flour"])
    assert w.run(A, image=PNG)["error"]["code"] == "OCR_FAILED"


def test_user_and_catalog_names_come_before_the_photo(w):
    unread(w, "Photo Name")
    assert w.run(A, image=PNG, product_name="Typed Name")["product"]["name"] == "Typed Name"
    assert w.run(A, image=PNG, page_url=URL)["product"]["name"] == "Item viewed"
    w.catalog.by_url[URL] = product("viewed", name="  ")
    assert w.run(A, image=PNG, page_url=URL)["product"]["name"] == "Photo Name"


@pytest.mark.parametrize("category", ["general_product", "cosmetic", "unknown"])
def test_only_food_is_believed_from_a_failed_reading(w, category):
    w.allergies(A, ["peanut"])
    unread(w, "Desk Lamp", category)
    d = w.run(A, image=PNG)
    assert d["product"]["domain"] == "unknown" and d["allergy"]["ingredient_status"] == "error"
    assert evidence(d["allergy"]) == {"peanut": "unknown"}
    w.vision.read_image = lambda image, hint: VisionReading("analysis_unavailable", "Desk Lamp", category)
    assert w.run(A, image=PNG, selected_domain="food")["product"]["domain"] == "food"


def test_failed_reading_of_a_general_product_keeps_the_typed_name_searched(w):
    w.allergies(A, ["milk"])
    unread(w, "Box", "general_product")
    d = w.run(A, image=PNG, product_name="Whole Milk")
    assert d["product"]["domain"] == "unknown" and w.reco.calls[-1]["domain"] == "unknown"


def test_vision_outage_gives_no_photo_name(w):
    w.vision.fail = True
    assert w.run(A, image=PNG)["error"]["code"] == "DEPENDENCY_FAILED"
    d = w.run(A, image=PNG, product_name="Typed Name")
    assert d["product"] == {"name": "Typed Name", "domain": "unknown", "medicine": False}


@pytest.mark.parametrize("category, sent", [("Medicine", "Medicine"), ("Beauty", "Beauty"), (None, None), (7, None),
                                            (["Food"], None)])
def test_catalog_category_reaches_recommendation_only(w, category, sent):
    w.catalog.by_url[URL] = product("viewed", category=category)
    d = w.run(A, page_url=URL, image=PNG)  # the photo's category is "food": the two are never mixed
    assert w.reco.calls[-1]["category"] == sent and "category" not in d["product"]
    w.run(A, image=PNG)
    assert w.reco.calls[-1]["category"] is None


def test_a_store_outage_is_503_on_every_route_and_says_nothing(w, caplog):
    caplog.set_level(logging.DEBUG)
    member = w.member()
    done = w.run(member, product_name="x")["analysis_id"]

    def down(*args, **kwargs):
        raise api.Unavailable() from RuntimeError("postgres://user:secret@db")

    w.store.get_products = down
    calls = [w.client.get(f"/analyses/{done}", headers=member), w.client.get("/v2/me/analyses", headers=member)]
    for name in ("find_session", "touch", "find_member", "get_allergies"):
        setattr(w.store, name, down)
    calls += [w.client.get("/guest/allergies", headers=A), w.client.get("/me/allergies", headers=member),
              w.submit(A, product_name="x"), w.client.post("/v2/auth/logout", headers=member),
              w.client.post("/v2/auth/login", json={"login_id": "member01", "password": "password123"})]
    for r in calls:
        assert (r.status_code, code(r)) == (503, "UNAVAILABLE") and r.headers["retry-after"], r.text
        assert "secret" not in r.text and r.json()["error"]["retryable"] is True
    assert "secret" not in caplog.text


def test_an_outage_does_not_use_up_password_attempts(w):
    member, real = w.member(), w.store.password_hash

    def down(member_id):
        raise api.Unavailable()

    def withdraw(password):
        w.clock.now += 7  # stay under the per-address limit
        return w.client.request("DELETE", "/me", json={"current_password": password}, headers=member).status_code

    w.store.password_hash = down
    assert [withdraw("password123") for _ in range(5)] == [503] * 5
    w.store.password_hash = real
    assert withdraw("wrong-password") == 403
