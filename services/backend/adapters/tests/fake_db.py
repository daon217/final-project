"""A stand-in for the product DB: the three queries of products.py on lists of dicts. No SQL engine."""
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal

from services.backend.adapters.products import CONSUMABLES, GENERAL

SEEN = datetime(2026, 12, 28, 8, 0, tzinfo=timezone.utc)


def general(uid, title, **over):
    return {"product_uid": uid, "title": title, "brand": None, "price": Decimal("9.99"), "currency": "USD",
            "category": "General", "source_mall": "Amazon", "shippable_countries": ["US"],
            "product_url": f"https://shop.example.com/{str(uid).split(':')[-1]}", "condition": "new", **over}


def food(uid, title, ingredients="Whole grain oats, cane sugar, sunflower oil, sea salt", **over):
    row = general(uid, title, **{"category": "Food", **over})
    del row["condition"]
    return {**row, "ingredients_raw": ingredients, "allergen_notice_raw": over.get("allergen_notice_raw"),
            "cross_contact_raw": over.get("cross_contact_raw"),
            "evidence_status": over.get("evidence_status", "reported")}


class FakeDb:
    def __init__(self, general_rows=(), consumable_rows=()):
        self.tables = {GENERAL: list(general_rows), CONSUMABLES: list(consumable_rows)}
        self.queries, self.down = [], False

    @contextmanager
    def connect(self):
        if self.down:
            raise ConnectionError("db is down")
        yield self

    def cursor(self):
        return _Cursor(self)


class _Cursor:
    def __init__(self, db):
        self.db = db

    def execute(self, sql, params):
        self.db.queries.append((sql, params))
        rows = self.db.tables[sql.split(" FROM ")[1].split()[0]]
        if "ANY(%s)" in sql:
            rows = [r for r in rows if r.get("product_uid") in params[0]]
        elif "strpos" in sql:
            rows = [r for r in rows if params[0] in (r.get("product_url") or "")][:params[1] if "LIMIT" in sql else None]
        else:
            rows = [r for r in rows if r.get("currency") == params[0]
                    and str(r.get("category")).lower() != params[1]]
        wanted = sql.removeprefix("SELECT ").split(" FROM ")[0]
        columns = list(dict.fromkeys(k for r in rows for k in r)) if wanted == "*" else wanted.split(", ")
        self.description = [(c,) for c in columns]
        self.rows = [tuple(r.get(c) for c in columns) for r in rows]

    def fetchall(self):
        return self.rows
