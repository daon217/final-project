"""ports.Recommender on services.recommendation.api, with candidates read from the product catalog.

api.recommend() ranks by text similarity and compares only the top 100 of what it gets, BEFORE the allergy check.
So it is never given more than 100 at once: candidates go in batches until 10 alternatives are found. Items with
the user's allergens therefore cannot push clean ones out, and no rule of recommendation is copied here.
"""
import time
from collections import Counter
from functools import lru_cache

from services.recommendation import api
from services.recommendation.allergens import focus_query, normalize_code
from services.recommendation.food_types import food_type, same_kind
from services.recommendation.pipeline import name_keywords
from services.recommendation.product_types import product_same_kind, product_type
from services.recommendation.substitutes import alternative_to, is_kind

from ..ports import RecoResult

BATCH = 100
# shortcut: a request looks at no more than 2,000 candidates (most similar names first); raise it, or narrow in SQL,
# if a kind grows past that.
MAX_BATCHES = 20
# No further batch is started after this long: what was found until then is the answer (security AD-4).
BUDGET_SECONDS = 8

_food_type = lru_cache(maxsize=200_000)(food_type)  # classifying 10,000 titles takes seconds, so once per title


def _squash(name):
    return "".join(name.split()).casefold()


def _candidate_ids(titles, query, domain, allergies):
    """Ids worth comparing: the same kind, mixed 7:3 with what can be bought instead (milk -> oat drink)."""
    kind = domain
    if kind == "unknown":
        kind = "food" if _food_type(query) and not product_type(query) else "product"
    words = [w.lower() for w in name_keywords(query)]
    if kind == "food":
        codes = [c for c in map(normalize_code, allergies) if c]
        words = [w.lower() for w in name_keywords(focus_query(query, codes)[0])] or words
    overlap = lambda t: -sum(w in t[1].lower() for w in words)

    if kind == "food":
        wanted = _food_type(query)
        if wanted is None:  # recommendation borrows the kind from products that share words; do the same
            borrowed = Counter(_food_type(t) for _, t in titles if same_kind(None, t, None, words))
            borrowed.pop(None, None)
            wanted = borrowed.most_common(1)[0][0] if borrowed else None
        same = [(i, t) for i, t in titles
                if wanted and _food_type(t) == wanted or _food_type(t) is None and same_kind(None, t, None, words)]
    else:
        wanted = product_type(query)
        same = [(i, t) for i, t in titles if product_same_kind(wanted, t, None)]

    instead = alternative_to(query) if domain == "food" else None
    taken = {i for i, _ in same}
    others = [(i, t) for i, t in titles if i not in taken and is_kind(instead[1], t)] if instead else []
    same.sort(key=overlap)
    others.sort(key=overlap)
    mixed = []
    for n in range(max(len(same) // 7, len(others) // 3) + 1):
        mixed += same[7 * n:7 * n + 7] + others[3 * n:3 * n + 3]
    # A general product of unknown kind has no "same kind": only the closest batch, not every product in the DB.
    limit = BATCH if kind == "product" and wanted is None else BATCH * MAX_BATCHES
    return [i for i, _ in mixed[:limit]]


class CatalogRecommender:
    def __init__(self, catalog):
        self.catalog = catalog

    def supported_allergens(self):
        return api.supported_allergens()

    def recommend(self, *, query, domain, ingredients_text, ingredients, ingredient_status, allergen_notice_raw,
                  cross_contact_raw, evidence_status, allergens_declared, allergies, category=None):
        deadline = time.monotonic() + BUDGET_SECONDS
        ids = _candidate_ids(self.catalog.titles(), query, domain, allergies) if query else []
        products = self.catalog.get_products(ids)
        candidates = []
        for i in ids:
            p = products.get(i)
            if p is None or p["category"] == "Medicine":
                continue
            # The item on screen (its id is not passed to us) is not an alternative to itself.
            raw = p["ingredients_raw"]
            if _squash(p["name"]) == _squash(query) and (not raw or not ingredients_text or raw in ingredients_text):
                continue
            candidates.append(p)

        # Passed only when there is one: leaving it out is the same as null, also for a recommend() without it.
        viewed = {} if category is None else {"category": category}

        def run(batch):
            return api.recommend(query, domain, ingredients_text, ingredients, ingredient_status, allergen_notice_raw,
                                 cross_contact_raw, evidence_status, allergens_declared, allergies, candidates=batch,
                                 **viewed)

        result = run(candidates[:BATCH])
        for start in range(BATCH, len(candidates), BATCH):
            if result["medicine"] or len(result["items"]) >= api.MAX_ITEMS or time.monotonic() >= deadline:
                break
            more = run(candidates[start:start + BATCH])
            result["items"] += more["items"]
            result["excluded"] = {k: v + more["excluded"][k] for k, v in result["excluded"].items()}
        result["items"] = result["items"][:api.MAX_ITEMS]
        return RecoResult(**result)
