"""Chapter 2 of 03_형식.md: what a recommendation result must satisfy before it is shown."""
import re
import unicodedata
from urllib.parse import urlsplit

EVIDENCE = ("contains", "may_contain", "unknown", "not_detected")
STATUSES = ("complete", "partial", "not_found", "error", "not_applicable")
SOURCES = ("title", "ingredients", "allergen_notice", "cross_contact", "seller_declared")
# Fields whose change makes a stored allergy verdict stale.
EVIDENCE_FIELDS = ("domain", "name", "ingredients_raw", "allergen_notice_raw", "cross_contact_raw",
                   "allergens_declared", "evidence_status", "evidence_observed_at")


# The status we computed -> the statuses recommendation may report for the viewed item (never a less careful one).
ALLOWED_STATUS = {
    "complete": {"complete", "partial", "not_found", "error"},
    "partial": {"partial", "not_found", "error"},
    "not_found": {"not_found", "error"},
    "error": {"error"},
    "not_applicable": {"partial", "not_found", "error", "not_applicable"},
}
PRICE = re.compile(r"[0-9]{1,16}(\.[0-9]{1,4})?")
HOST = re.compile(r"(?=.{1,253}$)([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z][a-z0-9-]*")  # a name, never an IP


class Violation(Exception):
    pass


def require(ok):
    if not ok:
        raise Violation()


def has_text(value):
    """A string with at least one letter or digit (blank, zero-width or punctuation-only is no ingredient list)."""
    return isinstance(value, str) and any(c.isalnum() for c in value)


def clean_text(value, limit):
    return (isinstance(value, str) and 0 < len(value) <= limit
            and not any(unicodedata.category(c) == "Cc" for c in value))


def usd_price(product):
    price = product.get("price")
    return product.get("currency") == "USD" and isinstance(price, str) and bool(PRICE.fullmatch(price))


def safe_link(url, hosts):
    """The url if it is https on an allowed host (or a subdomain of one), else None."""
    # Checked before parsing: urlsplit silently drops tabs/newlines and browsers read "\\" as "/".
    if not isinstance(url, str) or len(url) > 2048 or any(c in "\\\"'<>`" or c.isspace() or not c.isprintable()
                                                          for c in url):
        return None
    try:
        u = urlsplit(url)
        u.port  # raises on a bad port
    except ValueError:
        return None
    host = u.hostname or ""
    # Only the default port: "host" or "host:443" (not ":8443", ":0" or an empty ":").
    if u.scheme != "https" or u.netloc.lower() not in (host, host + ":443") or not HOST.fullmatch(host):
        return None
    return url if any(host == h or host.endswith("." + h) for h in hosts) else None


def has_label(product):
    """Anything printed or declared about ingredients or allergens."""
    return any(product.get(k) for k in ("ingredients_raw", "allergen_notice_raw", "cross_contact_raw",
                                        "allergens_declared"))


def catalog_complete(product):
    """D5: only a whole, untruncated catalog ingredient list counts as complete."""
    if not product or product.get("domain") != "food" or product.get("evidence_status") != "reported":
        return False
    raw = product.get("ingredients_raw")
    notice, cross = product.get("allergen_notice_raw"), product.get("cross_contact_raw")
    declared = product.get("allergens_declared")
    if not (clean_text(product.get("name"), 500) and has_text(raw) and isinstance(notice, str | None)
            and isinstance(cross, str | None) and isinstance(declared, list | None)
            and all(isinstance(x, str) for x in declared or [])):
        return False
    return (len(raw) < 4000  # the collector cuts silently at these lengths
            and len(notice or "") < 1000 and len(cross or "") < 1000 and len(declared or []) < 32)


def check_block(block, codes, supported, domain, allowed):
    """Validate one allergy block and return a clean copy. `allowed` statuses are the backend's own judgement."""
    require(isinstance(block, dict))
    applied, unsupported, results = block.get("applied"), block.get("unsupported"), block.get("results")
    status = block.get("ingredient_status")
    require(isinstance(applied, list) and isinstance(unsupported, list) and isinstance(results, list))
    require(all(isinstance(c, str) for c in applied + unsupported))
    require(sorted(applied + unsupported) == sorted(codes))
    require(set(unsupported) == set(codes) - set(supported))
    require(status in STATUSES and status in allowed)
    clean = []
    for r in results:
        require(isinstance(r, dict))
        evidence, basis, message = r.get("evidence"), r.get("basis"), r.get("message")
        require(evidence in EVIDENCE and isinstance(basis, list) and len(basis) <= 20)
        require(isinstance(message, str) and 0 < len(message) <= 500)
        require(isinstance(r.get("allergen"), str))
        if evidence == "not_detected":
            require(domain == "food" and status == "complete")
        if evidence in ("unknown", "not_detected"):
            require(not basis)
        else:
            require(basis)
        for b in basis:
            require(isinstance(b, dict) and b.get("source") in SOURCES)
            require(isinstance(b.get("text"), str) and 0 < len(b["text"]) <= 500)
        clean.append({"allergen": r["allergen"], "evidence": evidence, "message": message,
                      "basis": [{"source": b["source"], "text": b["text"]} for b in basis]})
    require(sorted(r["allergen"] for r in clean) == sorted(applied))
    if status == "not_applicable":  # a screen may replace the per-allergen lines with "not checked"
        require(domain == "product" and not {r["evidence"] for r in clean} & {"contains", "may_contain"})
    return {"ingredient_status": status, "applied": list(applied), "unsupported": list(unsupported),
            "results": clean}


def blocked_as(block, non_food):
    """Why an alternative must be hidden, or None. Every applied code has to be not_detected, except that
    'unknown' is allowed when the viewed item and the alternative are both non-food (`non_food`).
    """
    found = {r["evidence"] for r in block["results"]}
    if found & {"contains", "may_contain"}:
        return "allergen"
    return "unknown_ingredients" if "unknown" in found and not non_food else None
