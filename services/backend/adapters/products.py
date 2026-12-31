"""Product DB rows (products_general, products_consumables; 이다온) -> 03_형식.md ch.1 products, and the Catalog on them.

The connection comes from outside: `connect()` returns a context manager giving a DB-API connection with tuple rows
(psycopg: `lambda: psycopg.connect(dsn)` or `pool.connection`). Values only ever go in as parameters.
"""
import logging
import re
import unicodedata
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qsl, urlsplit

from services.recommendation.food_types import is_protein_powder
from services.recommendation.medicine import SUPPLEMENT, full_label

from ..ports import Unavailable
from ..rules import HOST, PRICE, has_text
from ..worker import _name

log = logging.getLogger("coolpick.backend")

GENERAL, CONSUMABLES = "products_general", "products_consumables"
TABLES = (GENERAL, CONSUMABLES)  # consumables last: on a duplicated uid the row with the label wins
CATEGORIES = ("Food", "Supplements", "Medicine", "Beauty", "General")
EATEN = ("Food", "Supplements")  # the only categories whose label may count as a whole food ingredient list
# A shop address with more rows than this behind one path is not looked through (security AD-4).
MAX_URL_ROWS = 200
EVIDENCE_STATUSES = ("reported", "not_reported", "negative_claim_unverified", "conflicting", "image_only",
                     "ocr_unverified")

# Only parameters known to be tracking. Anything else may name the product, so it stays in the key.
TRACKING = re.compile(r"utm_\w+|gclid|gbraid|wbraid|dclid|fbclid|msclkid|yclid|ttclid|twclid|igshid|mc_cid|mc_eid|"
                      r"_ga|_gl|srsltid|_trkparms|_trksid|mkevt|mkcid|mkrid|campid|toolid")
AMAZON = re.compile(r"(^|\.)amazon\.(com|[a-z]{2}|co\.[a-z]{2}|com\.[a-z]{2})$")
ASIN = re.compile(r"/(?:dp|gp/product|gp/aw/d)/([A-Z0-9]{10})(?=/|$)")


class Rejected(ValueError):
    """The row cannot be a product at all. The message is the column, never its value."""


def _missing(value):
    return value is None or isinstance(value, str) and value.strip().lower() in ("", "n/a")


def _known(value, allowed, default=None):
    value = value.strip().lower() if isinstance(value, str) else None
    return next((a for a in allowed if a.lower() == value), default)


def _label(value, limit):
    """(text as printed, True when it was not the text we expected). Never stripped: a cut list must stay long."""
    if _missing(value):
        return None, False
    if isinstance(value, str):
        return value[:limit], False  # exactly `limit` long is read as cut off, never as a whole list
    text = ", ".join(map(str, value)) if isinstance(value, (list, tuple)) else str(value)
    return text[:limit] or None, True  # kept so a warning in it still shows, but not trusted


def _price(value, currency):
    if currency != "USD" or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    # The exponent first: format() of 1e2000000 (or 1e-2000000) builds megabytes.
    if not number.is_finite() or number <= 0 or not -4 <= number.adjusted() <= 15:
        return None
    text = format(number, "f")
    return text if PRICE.fullmatch(text) else None


def _utc(value):
    """ISO-8601 UTC, or None. A time without a zone is not guessed."""
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.strip())
        except ValueError:
            return None
    if not isinstance(value, datetime) or value.utcoffset() is None:
        return None
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _slug(value):
    slug = re.sub(r"[^a-z0-9_-]+", "_", value.lower()).strip("_-")[:64] if isinstance(value, str) else ""
    return slug if re.match("[a-z]", slug) else None


def _parts(url):
    """urlsplit() of an address with nothing odd in it, else None. Checked first: urlsplit drops tabs and newlines."""
    if len(url) > 2048 or not url.isprintable() or any(c.isspace() or c == "\\" for c in url):
        return None
    try:
        parts = urlsplit(url)
        parts.port  # raises on a bad port
    except ValueError:
        return None
    return None if "@" in parts.netloc else parts


def _link(value):
    """An https address on a named host, or None."""
    if _missing(value) or not isinstance(value, str):
        return None
    value = value.strip()
    parts = _parts(value)
    ok = parts and parts.scheme == "https" and HOST.fullmatch(parts.hostname or "")
    return value if ok else None


def to_product(row, table):
    """One row of `table` as a ch.1 product (plus `category`). Raises Rejected."""
    if table not in TABLES:
        raise ValueError("unknown table")
    uid = row.get("product_uid")
    if _missing(uid) or not isinstance(uid, str) or len(uid) > 180 or not uid.isprintable():
        raise Rejected("product_uid")
    title = row.get("title")
    name = None if _missing(title) else _name(title)
    if not name:
        raise Rejected("title")
    prefix, _, rest = uid.partition(":")
    source = _slug(row.get("source_mall")) or (_slug(prefix) if rest else None)
    if not source:
        raise Rejected("source_mall")
    distrust = len(title) > 500 or any(unicodedata.category(c) == "Cc" and not c.isspace() for c in title)

    category = _known(row.get("category"), CATEGORIES)
    ingredients, odd = _label(row.get("ingredients_raw"), 4000)
    if ingredients and not has_text(ingredients):
        ingredients = None
    notice, odd_notice = _label(row.get("allergen_notice_raw"), 1000)
    cross, odd_cross = _label(row.get("cross_contact_raw"), 1000)
    distrust = distrust or odd or odd_notice or odd_cross

    signal = table == CONSUMABLES or bool(ingredients or notice or cross)
    if category in ("Beauty", "Medicine"):  # never food, whatever the table and the label text say (security AD-1)
        domain = "product"
    elif category in EATEN:
        domain = "food"
    elif category:  # General: with a food signal it may be food, so the name is searched for allergens too
        domain = "unknown" if signal else "product"
    else:
        domain = "food" if signal else "unknown"

    status = _known(row.get("evidence_status"), EVIDENCE_STATUSES) if table == CONSUMABLES else None
    # A supplement's list is only whole with its Supplement Facts table (2026-12-29). The worker does not pass the
    # category to recommendation, so a supplement with a neutral name has to be held back here.
    if status == "reported" and (category not in EATEN or distrust or category == "Supplements" and full_label(
            name, SUPPLEMENT, ingredients, is_protein_powder(name)) is None):
        status = None

    price = _price(row.get("price"), row.get("currency"))
    condition = _known(row.get("condition"), ("new", "used", "refurbished"), "unknown")
    return {
        "product_id": uid, "source": source,
        "source_listing_id": rest if rest and prefix.lower() == source else uid,
        "variant_key": "default", "name": name, "category": category, "domain": domain,
        "price": price, "currency": "USD" if price else None,
        "condition": "used" if condition == "refurbished" else condition,
        "availability": _known(row.get("availability"), ("available", "out_of_stock", "ended"), "unknown"),
        "url": _link(row.get("product_url")), "image_url": _link(row.get("image_url")),
        "ingredients_raw": ingredients, "allergen_notice_raw": notice, "cross_contact_raw": cross,
        "allergens_declared": None, "evidence_status": status,
        # observed_at is when the price was seen. Evidence time stays unknown: it would change with every re-crawl
        # and drop every stored alternative (rules.EVIDENCE_FIELDS).
        "price_observed_at": _utc(row.get("observed_at")), "evidence_observed_at": None,
    }


def url_key(url):
    """What two links to the same product share, or None."""
    u = _parts(url.strip()) if isinstance(url, str) else None
    if u is None:
        return None
    port = u.port
    host = (u.hostname or "").removeprefix("www.")
    if u.scheme not in ("http", "https") or not host:
        return None
    asin = ASIN.search(u.path) if AMAZON.search(host) else None
    if port not in (None, 80 if u.scheme == "http" else 443):
        host = f"{host}:{port}"
    if asin:  # the path slug, /ref=... and the query vary by where the link was clicked
        return (host, "asin", asin[1])
    query = tuple(sorted((k, v) for k, v in parse_qsl(u.query, keep_blank_values=True)
                         if not TRACKING.fullmatch(k.lower())))
    fragment = u.fragment if u.fragment.startswith(("/", "!")) else ""  # a route, not an anchor
    return (host, u.path.rstrip("/"), query, fragment)


class ProductCatalog:
    """ports.Catalog, and `get_products` for the store (the worker and the API read alternatives through it)."""

    def __init__(self, connect):
        self.connect = connect

    def _query(self, sql, params):
        try:
            with self.connect() as connection:
                cursor = connection.cursor()
                cursor.execute(sql, params)
                columns = [c[0] for c in cursor.description]
                return [dict(zip(columns, row)) for row in cursor.fetchall()]
        except Exception as e:  # never an empty result: "nothing found" would look like an answer
            log.warning("product db query failed: %s", type(e).__name__)  # not the message: it may name the server
            raise Unavailable(retryable=True) from e

    def load_products(self, records, *, table):
        accepted, rejected = [], []
        for index, row in enumerate(records):
            try:
                accepted.append(to_product(row, table))
            except Exception as e:  # one bad row must not stop the rest
                rejected.append({"index": index, "reason": str(e) if isinstance(e, Rejected) else type(e).__name__})
        if rejected:
            log.warning("%s: %d rows rejected (%s)", table, len(rejected),
                        ", ".join(sorted({r["reason"] for r in rejected})))
        return {"accepted": accepted, "rejected": rejected}

    def get_products(self, ids):
        ids = list(ids)
        if not ids:
            return {}
        products, medicines = {}, set()
        for table in TABLES:
            rows = self._query(f"SELECT * FROM {table} WHERE product_uid = ANY(%s)", (ids,))
            medicines |= {r.get("product_uid") for r in rows if _known(r.get("category"), CATEGORIES) == "Medicine"}
            products.update((p["product_id"], p) for p in self.load_products(rows, table=table)["accepted"])
        for uid in medicines & products.keys():  # one row saying medicine is enough (security AD-5)
            products[uid].update(category="Medicine", domain="product", evidence_status=None)
        return products

    def titles(self):
        """(product_id, title) of everything that may be offered: priced in USD and not a medicine."""
        found = {row["product_uid"]: row["title"]  # once each, though a uid may be in both tables
                 for table in TABLES
                 for row in self._query(f"SELECT product_uid, title FROM {table} WHERE currency = %s"
                                        " AND (category IS NULL OR lower(category) <> %s)", ("USD", "medicine"))
                 if isinstance(row["product_uid"], str) and isinstance(row["title"], str)}
        return list(found.items())

    def find_by_url(self, url):
        key = url_key(url)
        if key is None:
            return None
        # Narrows the scan; equality of the keys decides.
        needle = key[2] if key[1] == "asin" else key[1] or key[0]
        found = set()
        for table in TABLES:
            rows = self._query(f"SELECT * FROM {table} WHERE strpos(product_url, %s) > 0 LIMIT %s",
                               (needle, MAX_URL_ROWS + 1))
            if len(rows) > MAX_URL_ROWS:  # not looked through: a second product behind the link could be missed
                log.warning("%s: too many rows to look through for one link", table)
                return None
            found |= {r["product_uid"] for r in rows
                      if isinstance(r.get("product_uid"), str) and url_key(r.get("product_url")) == key}
        if len(found) != 1:  # two products behind one link: we do not know which one is on screen
            return None
        uid = found.pop()
        return self.get_products([uid]).get(uid)
