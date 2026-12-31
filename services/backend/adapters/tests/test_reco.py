"""The real recommend() behind the real backend: DB rows -> analysis response."""
import pytest
from fastapi.testclient import TestClient

from services.backend import app as api
from services.backend.adapters import reco as reco_module
from services.backend.adapters.products import ProductCatalog
from services.backend.adapters.reco import CatalogRecommender
from services.backend.adapters.tests.fake_db import FakeDb, food, general
from services.backend.memory import MemoryStore
from services.backend.worker import process_one
from services.recommendation import api as api_reco

GUEST = {"X-Guest-Key": "a" * 40}
URL = "https://shop.example.com/viewed"


def run(db, allergies=("milk", "peanut"), **fields):
    catalog = ProductCatalog(db.connect)
    now = [1_800_000_000.0]
    store = MemoryStore(lambda: now[0])
    store.get_products = catalog.get_products  # the line main.py will need
    deps = api.Deps(store=store, catalog=catalog, reco=CatalogRecommender(catalog))
    client = TestClient(api.create_app(deps, workers=0, link_hosts=["shop.example.com"]))
    assert client.put("/guest/allergies", json={"allergies": list(allergies)}, headers=GUEST).status_code == 200
    fields = {"page_url": URL, "request_key": "k1", **fields}
    r = client.post("/analyses", files=[(k, (None, v)) for k, v in fields.items()], headers=GUEST)
    assert r.status_code == 202, r.text
    assert process_one(deps)
    for _ in range(2):  # a retryable failure is queued again
        now[0] += 60
        process_one(deps)
    return client.get(f"/analyses/{r.json()['data']['analysis_id']}", headers=GUEST).json()["data"]


def names(data):
    return [a["product"]["name"] for a in data["alternatives"]]


def evidence(block):
    return {r["allergen"]: r["evidence"] for r in block["results"]}


def viewed(title, ingredients, **over):
    return food("a:viewed", title, ingredients, product_url=URL, **over)


def test_milk_and_peanut_cookie_flow():
    db = FakeDb(
        [general("a:med", "Oat Cookies Cough Medicine", category="Medicine"),
         general("a:lamp", "Cookie Jar Lamp")],
        [viewed("Butter Cookies", "Wheat flour, butter, sugar"),
         food("a:clean", "Oat Cookies"),
         food("a:may", "Crunchy Cookies", cross_contact_raw="May contain peanuts"),
         food("a:mayonly", "Peanut Free Style Cookies", None, cross_contact_raw="May contain peanuts",
              evidence_status=None),
         food("a:null", "Mystery Cookies", None),
         food("a:ocr", "Photo Cookies", evidence_status="ocr_unverified"),
         food("a:sup", "Daily Fiber Cookies", "Oats, inulin", category="Supplements"),
         food("a:krw", "Korea Cookies", currency="KRW"),
         food("a:sold", "Sold Out Cookies", availability="out_of_stock"),
         food("a:medfood", "Cookies Plain", category="Medicine")])
    data = run(db)
    assert data["state"] == "completed", data["error"]
    assert data["product"] == {"name": "Butter Cookies", "domain": "food", "medicine": False}
    assert evidence(data["allergy"])["milk"] == "contains"
    assert names(data) == ["Oat Cookies"]
    assert set(evidence(data["alternatives"][0]["allergy"]).values()) == {"not_detected"}
    assert data["allergy_excluded"]["allergen"] >= 2 and data["allergy_excluded"]["unknown_ingredients"] >= 2
    assert "category" not in data["product"] and "category" not in data["alternatives"][0]["product"]


def test_milk_is_replaced_by_oat_drink():
    db = FakeDb(consumable_rows=[
        viewed("Whole Milk", "Milk, vitamin D3"),
        food("a:milk", "Skim Milk", "Skim milk"),
        food("a:oat", "Oat Drink", "Water, oats, sea salt")])
    data = run(db, ["milk"])
    assert names(data) == ["Oat Drink"], data
    assert data["alternatives"][0]["reason"].startswith("Alternative to milk.")


def test_items_with_the_allergen_cannot_push_a_clean_one_past_the_cap():
    bad = [food(f"a:{n}", f"Butter Cookies {n}", "Wheat flour, butter, sugar") for n in range(450)]
    db = FakeDb(consumable_rows=[viewed("Butter Cookies", "Wheat flour, butter, sugar"), *bad,
                                 food("a:clean", "Plain Cookies")])
    data = run(db, ["milk"])
    assert names(data) == ["Plain Cookies"]
    assert data["allergy_excluded"] == {"allergen": 450, "unknown_ingredients": 0}


def test_at_most_ten_and_never_the_item_on_screen():
    same = food("a:twin", "Oat Cookies", "Whole grain oats, sugar")
    rows = [viewed("Oat Cookies", "Whole grain oats, sugar"), same,
            *(food(f"a:{n}", f"Oat Cookies {n}") for n in range(30))]
    data = run(FakeDb(consumable_rows=rows))
    assert len(data["alternatives"]) == 10
    assert "a:twin" not in [a["product"]["product_id"] for a in data["alternatives"]]


@pytest.mark.parametrize("ingredients", [None, "Ascorbic acid, cellulose"])
def test_incomplete_evidence_is_never_not_detected(ingredients):
    db = FakeDb(consumable_rows=[viewed("Daily Glow", ingredients, category="Supplements")])
    data = run(db)
    assert data["state"] == "completed", data["error"]
    assert set(evidence(data["allergy"]).values()) == {"unknown"}


def test_medicine_is_warned_and_has_no_alternatives():
    db = FakeDb([general("a:viewed", "Ibuprofen Softgels 200 mg", category="Medicine", product_url=URL),
                 general("a:other", "Desk Lamp")])
    data = run(db, ["milk"])
    assert data["product"]["medicine"] is True and data["alternatives"] == [] and data["allergy_excluded"] is None


def test_general_products_and_krw_viewed_item():
    db = FakeDb([general("a:viewed", "Wireless Mouse", product_url=URL, currency="KRW"),
                 general("a:m2", "Gaming Mouse"), general("a:m3", "Office Mouse", currency="KRW")])
    data = run(db)
    assert data["allergy"]["ingredient_status"] == "not_applicable"
    assert names(data) == ["Gaming Mouse"]


def test_database_down_fails_retryably():
    db = FakeDb()
    db.down = True
    data = run(db)
    assert data["state"] == "failed" and data["error"]["retryable"] and data["alternatives"] == []


def test_category_of_the_viewed_item_is_passed_to_recommend(monkeypatch):
    real, seen = api_reco.recommend, []

    def fake(*args, category="not passed", **kwargs):  # recommend() with `category` is being added by reco
        seen.append(category)
        return real(*args, **kwargs)

    monkeypatch.setattr(api_reco, "recommend", fake)
    reco = CatalogRecommender(ProductCatalog(FakeDb().connect))
    args = dict(query="Daily Calm", domain="product", ingredients_text=None, ingredients=[],
                ingredient_status="not_applicable", allergen_notice_raw=None, cross_contact_raw=None,
                evidence_status=None, allergens_declared=[], allergies=["milk"])
    reco.recommend(**args, category="Medicine")
    reco.recommend(**args)
    assert seen == ["Medicine", "not passed"]


@pytest.mark.parametrize("selected", [None, "food", "product"])
@pytest.mark.parametrize("table", ["general", "consumables"])
@pytest.mark.parametrize("category, title", [
    ("Beauty", "Gentle Face Wash"), ("Medicine", "Daily Calm"), ("General", "Desk Cleaner")])
def test_no_not_detected_for_cosmetics_medicines_or_goods(table, category, title, selected):
    row = viewed(title, "Water, glycerin, sea salt", category=category)
    db = FakeDb([row]) if table == "general" else FakeDb(consumable_rows=[row])
    data = run(db, **({"selected_domain": selected} if selected else {}))
    assert data["state"] == "completed", data["error"]
    assert set(evidence(data["allergy"]).values()) == {"unknown"}
    assert data["allergy"]["ingredient_status"] != "complete"


def test_the_name_of_a_general_item_with_a_food_signal_is_searched():
    data = run(FakeDb(consumable_rows=[viewed("Peanut Snack Tin", "Sea salt", category="General")]))
    assert data["product"]["domain"] == "unknown" and evidence(data["allergy"])["peanut"] == "contains"


def test_a_medicine_twin_of_an_alternative_is_not_offered():
    db = FakeDb([general("a:dup", "Oat Cookies Plus", category="Medicine")],
                [viewed("Butter Cookies", "Wheat flour, butter, sugar"),
                 food("a:dup", "Oat Cookies Plus"), food("a:ok", "Oat Cookies")])
    data = run(db)
    assert data["state"] == "completed" and names(data) == ["Oat Cookies"]


def test_a_uid_in_both_tables_does_not_fail_the_analysis():
    twins = [f"Butter Cookies number {i}" for i in range(105)]
    db = FakeDb([general("a:dup", "Almond Butter Cookies Special")],
                [viewed("Butter Cookies", "Wheat flour, butter, sugar"), food("a:dup", "Oat Cookies"),
                 *(food(f"a:{i}", t, "Butter, sugar") for i, t in enumerate(twins))])
    data = run(db)
    assert data["state"] == "completed", data["error"]
    assert names(data) == ["Oat Cookies"]


@pytest.mark.parametrize("budget, batches", [(0, 1), (60, 3)])
def test_no_new_batch_after_the_time_budget(monkeypatch, budget, batches):
    rows = [food(f"a:{i}", f"Butter Cookies number {i}", "Butter, sugar") for i in range(250)]
    calls, real = [], api_reco.recommend
    monkeypatch.setattr(reco_module, "BUDGET_SECONDS", budget)
    monkeypatch.setattr(api_reco, "recommend", lambda *a, **k: calls.append(1) or real(*a, **k))
    result = CatalogRecommender(ProductCatalog(FakeDb(consumable_rows=rows).connect)).recommend(
        query="Butter Cookies", domain="food", ingredients_text=None, ingredients=[], ingredient_status="not_found",
        allergen_notice_raw=None, cross_contact_raw=None, evidence_status=None, allergens_declared=[],
        allergies=["milk"])
    assert len(calls) == batches and result.excluded["allergen"] == min(batches * 100, 250)
