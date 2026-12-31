"""FAKE adapters for tests and tests/run_fake_server.py. Not the real vision or recommendation."""
from services.backend.ports import RecoResult, Unavailable, VisionReading
from services.backend.rules import catalog_complete

SUPPORTED = ["milk", "peanut", "sesame", "shellfish", "fish", "tree_nut"]
WORDS = {"milk": "whey", "peanut": "peanut", "sesame": "sesame", "shellfish": "shrimp",
         "fish": "salmon", "tree_nut": "almond"}


def product(product_id, ingredients="Oats, sugar", **over):
    base = {"product_id": product_id, "name": "Item " + product_id, "domain": "food", "price": "4.99",
            "currency": "USD", "condition": "new", "availability": "available",
            "url": "https://shop.example.com/" + product_id, "image_url": None, "ingredients_raw": ingredients,
            "allergen_notice_raw": None, "cross_contact_raw": None, "allergens_declared": None,
            "evidence_status": "reported", "price_observed_at": "2026-12-28T08:00:00Z",
            "evidence_observed_at": "2026-12-20T08:00:00Z"}
    return {**base, **over}


def block(codes, domain, status, text):
    applied = [c for c in codes if c in SUPPORTED]
    results = []
    for code in applied:
        if WORDS[code] in (text or "").lower():
            evidence, basis = "contains", [{"source": "ingredients", "text": WORDS[code]}]
        elif domain == "food" and status == "complete":
            evidence, basis = "not_detected", []
        else:
            evidence, basis = "unknown", []
        results.append({"allergen": code, "evidence": evidence, "basis": basis, "message": f"{code}: {evidence}"})
    return {"ingredient_status": status, "applied": applied,
            "unsupported": [c for c in codes if c not in SUPPORTED], "results": results}


class FakeReco:
    def __init__(self, store, item_ids=()):
        self.store, self.item_ids = store, list(item_ids)
        self.calls = []
        self.tamper = None  # callable(RecoResult) used by tests to break the contract

    def supported_allergens(self):
        return SUPPORTED

    def recommend(self, **kw):
        self.calls.append(kw)
        text = " ".join([kw["ingredients_text"] or "", *kw["ingredients"], kw["query"]])
        items = []
        for pid, p in self.store.get_products(self.item_ids).items():
            status = "complete" if catalog_complete(p) else "partial"
            items.append({"product_id": pid, "reason": "Similar item.",
                          "allergy": block(kw["allergies"], p["domain"], status, p["ingredients_raw"])})
        result = RecoResult(viewed=block(kw["allergies"], kw["domain"], kw["ingredient_status"], text), items=items,
                            excluded={"allergen": 0, "unknown_ingredients": 0}, domain=kw["domain"], medicine=False)
        if self.tamper:
            self.tamper(result)
        return result


class FakeCatalog:
    def __init__(self, by_url=None):
        self.by_url = by_url or {}

    def find_by_url(self, url):
        return self.by_url.get(url)


class FakeVision:
    def __init__(self, ingredients=("flour", "sugar"), fail=False):
        self.ingredients, self.fail, self.calls = list(ingredients), fail, 0
        self.unreadable, self.category = False, "food"

    def read_image(self, image, product_name):
        self.calls += 1
        if self.fail:
            raise Unavailable(retryable=False)
        if self.unreadable:
            return VisionReading("analysis_unavailable")
        return VisionReading("success", product_name or "Photo Snack", self.category, self.ingredients, "complete")
