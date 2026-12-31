import socket
from datetime import datetime
from decimal import Decimal

import psycopg
import pytest

from services.backend.adapters import products
from services.backend.adapters.products import (CONSUMABLES, GENERAL, ProductCatalog, to_product, url_key)
from services.backend.adapters.tests.fake_db import SEEN, FakeDb, food, general
from services.backend.ports import Unavailable
from services.backend.rules import catalog_complete
from services.recommendation import api

FIELDS = {"product_id", "source", "source_listing_id", "variant_key", "name", "domain", "price", "currency",
          "condition", "availability", "url", "image_url", "ingredients_raw", "allergen_notice_raw",
          "cross_contact_raw", "allergens_declared", "evidence_status", "price_observed_at", "evidence_observed_at",
          "category"}
TABLE_FACTS = "Supplement Facts: Vitamin C 500 mg. Other ingredients: cellulose"


def test_consumable_row_becomes_a_ch1_product():
    p = to_product(food("amazon:B00ABC123", "Oat Granola 12 oz", price=Decimal("6.50"), observed_at=SEEN,
                        image_url="https://img.example.com/a.jpg", availability="available"), CONSUMABLES)
    assert set(p) == FIELDS
    assert (p["product_id"], p["source"], p["source_listing_id"], p["variant_key"]) == (
        "amazon:B00ABC123", "amazon", "B00ABC123", "default")
    assert (p["domain"], p["price"], p["currency"], p["condition"]) == ("food", "6.50", "USD", "unknown")
    assert (p["price_observed_at"], p["evidence_observed_at"]) == ("2026-12-28T08:00:00Z", None)
    assert p["allergens_declared"] is None and catalog_complete(p)


def test_missing_optional_columns_and_values_are_null_or_unknown():
    p = to_product(general("amazon:B1", "Desk Lamp", condition="open box", availability="", image_url="N/A"), GENERAL)
    assert (p["condition"], p["availability"], p["image_url"], p["price_observed_at"]) == (
        "unknown", "unknown", None, None)
    assert p["ingredients_raw"] is None and p["evidence_status"] is None
    assert to_product(general("amazon:B1", "Lamp", observed_at=datetime(2026, 12, 28)), GENERAL)[
        "price_observed_at"] is None  # no zone


@pytest.mark.parametrize("category, table, domain", [
    ("Food", GENERAL, "food"), ("Supplements", GENERAL, "food"), ("General", GENERAL, "product"),
    ("Beauty", GENERAL, "product"), ("Medicine", GENERAL, "product"), ("Toys", GENERAL, "unknown"),
    (None, GENERAL, "unknown"), ("Beauty", CONSUMABLES, "product"), (None, CONSUMABLES, "food")])
def test_domain(category, table, domain):
    assert to_product(general("a:1", "Thing", category=category), table)["domain"] == domain


def test_label_text_is_a_food_signal_in_any_table():
    for category, domain in ((None, "food"), ("General", "unknown"), ("Beauty", "product")):
        row = general("a:1", "Thing", category=category, allergen_notice_raw="Contains: Milk")
        assert to_product(row, GENERAL)["domain"] == domain


@pytest.mark.parametrize("price, currency, expected", [
    (Decimal("12.00"), "USD", "12.00"), (Decimal("15000.00"), "KRW", None), (Decimal("1.00"), None, None),
    (None, "USD", None), (Decimal("0.00"), "USD", None), (Decimal("-1"), "USD", None), (Decimal("NaN"), "USD", None),
    ("abc", "USD", None), (4.5, "USD", "4.5")])
def test_price_is_usd_or_nothing(price, currency, expected):
    p = to_product(general("a:1", "Thing", price=price, currency=currency), GENERAL)
    assert (p["price"], p["currency"]) == (expected, "USD" if expected else None)


def test_refurbished_is_used():
    assert to_product(general("a:1", "Phone", condition="refurbished"), GENERAL)["condition"] == "used"


@pytest.mark.parametrize("status", [None, "", "N/A", "verified"])
def test_unknown_evidence_status_is_not_reported_as_read(status):
    assert to_product(food("a:1", "Bar", evidence_status=status), CONSUMABLES)["evidence_status"] is None


def test_odd_labels_are_kept_but_not_trusted():
    p = to_product(food("a:1", "Bar", allergen_notice_raw=["Contains: Milk"]), CONSUMABLES)
    assert p["allergen_notice_raw"] == "Contains: Milk" and p["evidence_status"] is None
    long = to_product(food("a:1", "Bar", "oats, " * 1000), CONSUMABLES)
    assert len(long["ingredients_raw"]) == 4000 and not catalog_complete(long)
    cut = to_product(food("a:1", "Bar " + "x" * 600), CONSUMABLES)
    assert len(cut["name"]) == 500 and cut["evidence_status"] is None
    assert to_product(food("a:1", "Bar", "N/A"), CONSUMABLES)["ingredients_raw"] is None


def test_supplement_without_its_table_is_not_a_whole_list():
    plain = food("a:1", "Daily Glow", "Ascorbic acid, cellulose", category="Supplements")
    assert to_product(plain, CONSUMABLES)["evidence_status"] is None
    table = food("a:1", "Daily Glow", TABLE_FACTS, category="Supplements")
    assert to_product(table, CONSUMABLES)["evidence_status"] == "reported"


def test_bad_rows_are_counted_and_do_not_stop_the_rest():
    rows = [food("a:1", "Bar"), food(None, "Bar"), food("a:2", "N/A"), None, food("x", "Bar", source_mall=None),
            food("a:3", "Cookie")]
    result = ProductCatalog(None).load_products(rows, table=CONSUMABLES)
    assert [p["product_id"] for p in result["accepted"]] == ["a:1", "a:3"]
    assert [(r["index"], r["reason"]) for r in result["rejected"]] == [
        (1, "product_uid"), (2, "title"), (3, "AttributeError"), (4, "source_mall")]


def test_get_products_reads_both_tables_with_parameters():
    db = FakeDb([general("a:1", "Lamp")], [food("a:2", "Bar")])
    catalog = ProductCatalog(db.connect)
    assert catalog.get_products([]) == {} and not db.queries
    assert set(catalog.get_products(["a:1", "a:2", "a:'; DROP TABLE x"])) == {"a:1", "a:2"}
    assert all("DROP" not in sql and "a:1" not in sql for sql, _ in db.queries)


AMAZON = "https://www.amazon.com/Oat-Granola/dp/B00ABC1234"


@pytest.mark.parametrize("url", [
    AMAZON, AMAZON + "/ref=sr_1_3?keywords=granola&qid=17", "https://amazon.com/dp/B00ABC1234?tag=x&th=1",
    "https://www.amazon.com/gp/product/B00ABC1234/"])
def test_amazon_links_match_by_asin(url):
    catalog = ProductCatalog(FakeDb(consumable_rows=[food("amazon:1", "Bar", product_url=AMAZON)]).connect)
    assert catalog.find_by_url(url)["product_id"] == "amazon:1"


def test_tracking_is_ignored_and_the_product_number_in_the_query_is_not():
    rows = [general("a:1", "Lamp", product_url="https://shop.example.com/item?id=1"),
            general("a:2", "Desk", product_url="https://shop.example.com/item?id=2")]
    catalog = ProductCatalog(FakeDb(rows).connect)
    assert catalog.find_by_url("https://shop.example.com/item?utm_source=a&id=2&gclid=z#reviews")["product_id"] == "a:2"
    assert catalog.find_by_url("https://shop.example.com/item?id=3") is None
    assert catalog.find_by_url("https://shop.example.com/item") is None
    assert catalog.find_by_url("https://shop.example.com/item?id=1&color=red") is None
    assert catalog.find_by_url("https://other.example.com/item?id=1") is None
    assert catalog.find_by_url("javascript:alert(1)") is None
    assert url_key("https://shop.example.com:99999/a") is None


def test_two_products_behind_one_link_is_not_found():
    url = "https://shop.example.com/same"
    db = FakeDb([general("a:1", "Lamp", product_url=url)], [food("a:2", "Bar", product_url=url + "?utm_medium=x")])
    assert ProductCatalog(db.connect).find_by_url(url) is None


def test_database_failure_is_unavailable_not_empty(caplog):
    db = FakeDb()
    db.down = True
    catalog = ProductCatalog(db.connect)
    for call in (lambda: catalog.find_by_url(AMAZON), lambda: catalog.get_products(["a:1"]), catalog.titles):
        with pytest.raises(Unavailable) as e:
            call()
        assert e.value.retryable
    assert "ConnectionError" in caplog.text and "db is down" not in caplog.text


def test_a_real_driver_error_is_unavailable_and_retryable():
    with socket.socket() as s:  # a port nothing listens on; there is no database
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    catalog = ProductCatalog(lambda: psycopg.connect(f"host=127.0.0.1 port={port} dbname=none user=none",
                                                     connect_timeout=2))
    with pytest.raises(Unavailable) as e:
        catalog.get_products(["a:1"])
    assert e.value.retryable and isinstance(e.value.__cause__, psycopg.OperationalError)


# --- AD-1: the category decides what may be food ---

LABEL = "Water, glycerin, sea salt"


@pytest.mark.parametrize("category, table, label, domain", [
    ("Food", GENERAL, None, "food"), ("Food", CONSUMABLES, LABEL, "food"),
    ("Supplements", CONSUMABLES, TABLE_FACTS, "food"),
    ("Beauty", CONSUMABLES, LABEL, "product"), ("Beauty", GENERAL, LABEL, "product"),
    ("Medicine", CONSUMABLES, LABEL, "product"), ("Medicine", GENERAL, None, "product"),
    ("General", CONSUMABLES, LABEL, "unknown"), ("General", GENERAL, LABEL, "unknown"),
    ("General", CONSUMABLES, None, "unknown"), ("General", GENERAL, None, "product"),
    (None, CONSUMABLES, LABEL, "food"), (None, GENERAL, LABEL, "food"), (None, GENERAL, None, "unknown")])
def test_domain_and_evidence_by_category(category, table, label, domain):
    row = general("a:1", "Gentle Face Wash", category=category, ingredients_raw=label, evidence_status="reported")
    product = to_product(row, table)
    assert product["domain"] == domain
    assert (product["evidence_status"] == "reported") == (category in ("Food", "Supplements") and table == CONSUMABLES)


@pytest.mark.parametrize("table", [GENERAL, CONSUMABLES])
@pytest.mark.parametrize("category, title", [
    ("Beauty", "Gentle Face Wash"), ("Medicine", "Daily Calm"), ("General", "Desk Cleaner")])
def test_cosmetics_medicines_and_goods_are_never_not_detected(table, category, title):
    product = to_product(general("a:1", title, category=category, ingredients_raw=LABEL,
                                 evidence_status="reported"), table)
    for domain in (product["domain"], "food"):  # "food": the user may have chosen it
        viewed = api.recommend(
            title, domain, LABEL, ingredient_status="complete" if catalog_complete(product) else "partial",
            evidence_status=product["evidence_status"], allergies=["milk", "peanut"])["viewed"]
        assert [r["evidence"] for r in viewed["results"]] == ["unknown", "unknown"]
        assert viewed["ingredient_status"] != "complete"
    # and as an alternative to a food or to a general product
    for kind, query in (("food", "Oat Cookies"), ("product", title + " refill")):
        result = api.recommend(query, kind, allergies=["milk"], candidates=[product])
        assert all(r["evidence"] != "not_detected" for i in result["items"] for r in i["allergy"]["results"])


# --- AD-4, AD-5 ---

@pytest.mark.parametrize("price", ["1e2000000", "1e-2000000", "1e17", Decimal("1E+100000000"), "0.00001"])
def test_a_huge_exponent_is_dropped_before_it_is_written_out(price):
    assert to_product(general("a:1", "Pen", price=price), GENERAL)["price"] is None


def test_ordinary_prices_stay():
    for price, text in ((Decimal("9.99"), "9.99"), ("0.0001", "0.0001"), ("9999999999999999", "9999999999999999")):
        assert to_product(general("a:1", "Pen", price=price), GENERAL)["price"] == text


def test_too_many_rows_behind_one_link_is_not_found(monkeypatch):
    monkeypatch.setattr(products, "MAX_URL_ROWS", 3)
    rows = [general(f"a:{i}", "Pen", product_url=f"https://shop.example.com/item?id={i}") for i in range(3)]
    catalog = ProductCatalog(FakeDb(rows).connect)
    assert catalog.find_by_url("https://shop.example.com/item?id=2")["product_id"] == "a:2"
    rows.append(general("a:3", "Pen", product_url="https://shop.example.com/item?id=3"))
    db = FakeDb(rows)
    assert ProductCatalog(db.connect).find_by_url("https://shop.example.com/item?id=2") is None
    assert db.queries[0][1] == ("/item", 4)


@pytest.mark.parametrize("medicine_table", [GENERAL, CONSUMABLES])
def test_a_uid_in_both_tables_is_one_product_and_medicine_wins(medicine_table):
    url = "https://shop.example.com/oats"
    rows = {table: [general("a:m1", "Plain Oats", product_url=url,
                            category="Medicine" if table == medicine_table else "Food")] for table in (GENERAL, CONSUMABLES)}
    catalog = ProductCatalog(FakeDb(rows[GENERAL], rows[CONSUMABLES]).connect)
    assert catalog.titles() == [("a:m1", "Plain Oats")]
    for product in (catalog.get_products(["a:m1"])["a:m1"], catalog.find_by_url(url)):
        assert (product["category"], product["domain"], product["evidence_status"]) == ("Medicine", "product", None)


# --- AD-7 ---

@pytest.mark.parametrize("url", [
    "javascript:alert(1)", "data:text/html,<script>alert(1)</script>", "http://169.254.169.254/latest/meta-data/",
    "https://169.254.169.254/latest/", "file:///etc/passwd", "https://attacker:pw@shop.example.com/item",
    "https://shop.example.com/a\r\nb", "https://shop.example.com/a\tb", "https://shop.example.com\\@evil.example/",
    "https://shop.example.com/a b", "http://shop.example.com/item", "https:///item", "https://shop.example.com:99999/"])
def test_dangerous_links_do_not_leave_the_adapter(url):
    product = to_product(general("a:1", "Pen", product_url=url, image_url=url), GENERAL)
    assert product["url"] is None and product["image_url"] is None


def test_ordinary_links_stay():
    url = "https://img.example.com/pen@2x.jpg?w=200"
    assert to_product(general("a:1", "Pen", image_url=url), GENERAL)["image_url"] == url


@pytest.mark.parametrize("url", ["https://attacker@shop.example.com/item", "https://shop.example.com/i\ttem",
                                 "https://shop.example.com\\item"])
def test_a_poisoned_row_does_not_share_a_key(url):
    assert url_key(url) is None
    catalog = ProductCatalog(FakeDb([general("a:good", "Pen", product_url="https://shop.example.com/item"),
                                     general("a:poison", "Bad", product_url=url)]).connect)
    assert catalog.find_by_url("https://shop.example.com/item")["product_id"] == "a:good"
