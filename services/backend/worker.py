"""Takes one leased analysis, calls vision/catalog/recommendation, validates, stores the result."""
import logging
import threading
import unicodedata

from .ports import LeaseLost, Unavailable
from .rules import (ALLOWED_STATUS, EVIDENCE_FIELDS, STATUSES, Violation, blocked_as, catalog_complete, check_block,
                    has_label, has_text, require, usd_price)

log = logging.getLogger("coolpick.backend")
HEARTBEAT_SECONDS = 30
MAX_ITEMS_FROM_RECO = 50
MAX_ALTERNATIVES = 10
# Cosmetics are handled like any other non-food (user decision 2026-12-29).
VISION_DOMAIN = {"food": "food", "cosmetic": "product", "general_product": "product"}


class Failed(Exception):
    def __init__(self, code, retryable=False):
        super().__init__(code)
        self.code, self.retryable = code, retryable


def _squash(name):
    return "".join(name.split()).casefold() if isinstance(name, str) else None


def _name(value):
    """A product name from any source (none is trusted), or None when there is nothing to read in it."""
    if not isinstance(value, str):
        return None
    # A line break becomes a space: joined words would hide an allergen ("Almond\nMilk").
    value = "".join(" " if c.isspace() else c for c in value if c.isspace() or unicodedata.category(c) != "Cc").strip()[:500]
    return value if has_text(value) else None


def process_one(deps):
    """Returns False when there is nothing to do."""
    job = deps.store.lease_next()
    if not job:
        return False
    stop = threading.Event()

    def heartbeat():  # vision may take longer than one lease
        while not stop.wait(deps.heartbeat):
            try:
                deps.store.renew(job["id"], job["lease"])
            except LeaseLost:
                return
            except Exception as e:  # a DB blip must not lose the lease; try again next beat
                log.error("lease renewal failed: %s", type(e).__name__)

    threading.Thread(target=heartbeat, daemon=True).start()
    try:
        try:
            deps.store.complete(job["id"], job["lease"], analyze(deps, job))
        except Failed as e:
            deps.store.fail(job["id"], job["lease"], e.code, e.retryable)
        except LeaseLost:
            raise
        except Unavailable as e:
            deps.store.fail(job["id"], job["lease"], "DEPENDENCY_FAILED", e.retryable)
        except Exception as e:  # includes Violation; only the type is logged, messages may hold input
            log.error("analysis %s rejected: %s", job["id"], type(e).__name__)
            deps.store.fail(job["id"], job["lease"], "DEPENDENCY_FAILED", False)
    except LeaseLost:
        pass  # cancelled, expired, deleted or taken over: drop silently
    finally:
        stop.set()
    return True


def analyze(deps, job):
    inp, codes = job["input"], job["snapshot"]["codes"]
    if deps.reco is None or (inp["page_url"] and deps.catalog is None):
        raise Failed("DEPENDENCY_FAILED", True)
    match = deps.catalog.find_by_url(inp["page_url"]) if inp["page_url"] else None
    match = match or {}
    complete = catalog_complete(match)
    pasted = inp["ingredients_text"]

    reading, vision_failed, outage = None, False, None
    if inp["image"] is not None:  # the photo may show something else than the catalog entry
        if deps.vision is None:
            raise Failed("DEPENDENCY_FAILED", True)
        try:
            reading = deps.vision.read_image(inp["image"], inp["product_name"] or match.get("name"))
            vision_failed = reading.status != "success"
        except Unavailable as e:
            if e.retryable and job["attempts"] < 3:
                raise
            vision_failed, outage = True, e
    ok = reading is not None and not vision_failed
    seen = [str(x) for x in reading.ingredients][:100] if ok else []
    # A label that could not be read may still show the name; its ingredients are never used. Only "food" is
    # believed from it: a failed photo must not turn off the food-allergen search in the name.
    category = reading.category if reading and (ok or reading.category == "food") else "unknown"

    name = (_name(inp["product_name"]) or _name(match.get("name"))
            or _name(reading.product_name if reading else None))
    catalog_text = match.get("ingredients_raw") if has_text(match.get("ingredients_raw")) else None
    if not name and not pasted and not seen and not catalog_text:
        if outage:  # not the picture's fault
            raise Failed("DEPENDENCY_FAILED", outage.retryable)
        if inp["image"] is not None:
            raise Failed("OCR_FAILED")
        raise Failed("NOT_IN_CATALOG")

    # Any food signal wins. "product" needs the catalog or vision to say so; the user's choice alone does not.
    same_name = not inp["product_name"] or _squash(inp["product_name"]) == _squash(match.get("name"))
    found = (match.get("domain"), VISION_DOMAIN.get(category))
    if "food" in (inp["selected_domain"], *found):
        domain = "food"
    elif match.get("domain") == "product" and not same_name:
        domain = "unknown"  # the page may be about something else than the name sent: no non-food exception
    else:
        domain = "product" if "product" in found else "unknown"

    # not_detected needs the catalog list alone: no photo, no pasted text, no other product name.
    if complete and not pasted and inp["image"] is None and same_name:
        status = "complete"
    elif pasted or seen or catalog_text:
        status = "partial"
    elif vision_failed:
        status = "error"
    elif domain == "product" and not has_label(match) and (inp["image"] is None or VISION_DOMAIN.get(category) == "product"):
        status = "not_applicable"  # non-food, and nothing on it or in its photo to check
    else:
        status = "not_found"

    supported = deps.reco.supported_allergens()
    shelf = match.get("category")  # the product DB's category, not the vision's
    declared = match.get("allergens_declared")
    declared = [declared] if isinstance(declared, str) else declared if isinstance(declared, list) else []
    reco = deps.reco.recommend(
        query=name or "", domain=domain,
        ingredients_text="\n".join(x for x in (catalog_text, pasted) if x) or None,
        ingredients=seen, ingredient_status=status,
        allergen_notice_raw=match.get("allergen_notice_raw"), cross_contact_raw=match.get("cross_contact_raw"),
        evidence_status=match.get("evidence_status"),
        allergens_declared=[x for x in declared if isinstance(x, str)], allergies=list(codes),
        category=shelf if isinstance(shelf, str) else None)

    require(reco.domain == domain and len(reco.items) <= MAX_ITEMS_FROM_RECO)
    medicine, allowed, excluded = reco.medicine, ALLOWED_STATUS[status], {}
    require(type(medicine) is bool)
    if medicine:  # nothing is compared; without 'complete', check_block refuses not_detected too
        require(not reco.items)
        allowed = allowed - {"complete"}
    else:
        excluded = {k: reco.excluded[k] for k in ("allergen", "unknown_ingredients")}
        require(all(type(v) is int and v >= 0 for v in excluded.values()))
    viewed = check_block(reco.viewed, codes, supported, domain, allowed)
    ids = [i["product_id"] for i in reco.items]
    require(all(isinstance(x, str) for x in ids) and len(set(ids)) == len(ids))
    products = deps.store.get_products(ids)

    alternatives = []
    for item in reco.items:
        product = products.get(item["product_id"])
        require(product is not None)  # an id that does not exist is a broken result
        reason = item["reason"]
        require(isinstance(reason, str) and len(reason) <= 500)
        allowed = STATUSES if catalog_complete(product) else set(STATUSES) - {"complete"}
        block = check_block(item["allergy"], codes, supported, product["domain"], allowed)
        if has_label(product) and block["ingredient_status"] == "not_applicable":  # there was something to read
            block["ingredient_status"] = "partial" if has_text(product.get("ingredients_raw")) else "not_found"
        if item["product_id"] == match.get("product_id") or not usd_price(product):
            continue
        # Non-food for non-food may show 'unknown': nothing to check, or ingredient text was read (user decision
        # 2026-12-30). Not 'not_found'/'error'. The status is the checked viewed block's, not our own earlier guess.
        non_food = (domain == "product" and product["domain"] == "product"
                    and viewed["ingredient_status"] in ("not_applicable", "partial"))
        why = blocked_as(block, non_food)
        if non_food and not has_label(product):
            block["ingredient_status"] = "not_applicable"  # shown as "allergens not checked"
        if why:
            excluded[why] += 1
        elif len(alternatives) < MAX_ALTERNATIVES:
            alternatives.append({"product_id": item["product_id"], "reason": reason, "allergy": block,
                                 "evidence": {k: product.get(k) for k in EVIDENCE_FIELDS}})

    return {"product": {"name": name, "domain": domain, "medicine": medicine}, "allergy": viewed, "alternatives": alternatives,
            "allergy_excluded": excluded if any(excluded.values()) else None}


def run(deps, stop, purge_every=60):
    """Worker loop; also runs the periodic purge."""
    next_purge = 0
    while not stop.is_set():
        try:
            if deps.store.clock() >= next_purge:
                deps.store.purge()
                next_purge = deps.store.clock() + purge_every
            if process_one(deps):
                continue
        except Exception as e:
            log.error("worker error: %s", type(e).__name__)
        stop.wait(0.2)
