"""03_형식.md 2장·4장의 recommend(), supported_allergens(). DB 없이 메모리 후보로 확인한다."""
import json

import pytest

from services.recommendation.api import recommend, supported_allergens


def row(i, name, ingredients=None, **kw):
    return {"product_id": f"p_{i}", "source": "shop", "source_listing_id": str(i), "variant_key": "default", "name": name,
            "domain": "food", "price": "4.99", "currency": "USD", "condition": "new", "availability": "available",
            "url": None, "image_url": None, "ingredients_raw": ingredients, "allergen_notice_raw": None, "cross_contact_raw": None,
            "allergens_declared": None, "evidence_status": "reported" if ingredients else "not_reported",
            "price_observed_at": None, "evidence_observed_at": None, **kw}


COOKIES = [
    row(1, "Oat Cookies", "Oats, sugar, sunflower oil"),
    row(2, "Butter Cookies", "Wheat flour, butter, sugar"),
    row(3, "Ginger Cookies", "Rice flour, ginger, sugar", cross_contact_raw="Made in a facility that also processes milk."),
    row(4, "Lemon Cookies"),
    row(5, "Almond Cookies", "Almonds, sugar", evidence_status="ocr_unverified"),
    row(6, "Ribeye Steak", "Beef"),
    row(7, "Coconut Cookies", "Coconut, sugar", price=None, currency=None),
    row(8, "Vanilla Cookies", "Rice flour, sugar", domain="unknown"),
    row(9, "Sugar Cookies", "Rice flour, sugar", availability="ended"),
]


def test_supported_codes_use_client_spelling():
    codes = supported_allergens()
    assert {"soybean", "shellfish", "fish", "tree_nut", "coconut", "almond", "shrimp"} <= set(codes) and "soy" not in codes


def test_recommend_end_to_end():
    r = recommend("Chocolate Chip Cookies", "food", "Sugar, whey powder. May contain peanuts.", ingredient_status="partial",
                  allergies=["milk", "peanut", "sesame", "nickel"], candidates=COOKIES)
    assert set(r) == {"viewed", "items", "excluded", "domain", "medicine"} and r["domain"] == "food" and r["medicine"] is False
    assert r["viewed"] == {
        "ingredient_status": "partial", "applied": ["milk", "peanut", "sesame"], "unsupported": ["nickel"],
        "results": [
            {"allergen": "milk", "evidence": "contains", "basis": [{"source": "ingredients", "text": "whey powder"}],
             "message": "Contains milk."},
            {"allergen": "peanut", "evidence": "may_contain", "basis": [{"source": "ingredients", "text": "May contain peanuts"}],
             "message": "May contain peanut."},
            {"allergen": "sesame", "evidence": "unknown", "basis": [],
             "message": "We could not read the full ingredient list. Sesame is not ruled out."}]}
    # 함유·혼입(2, 3)과 확인 불가(4, 5, 8)를 나눠 세고, 다른 품목·USD 가격 없음·판매 종료는 세지 않는다
    assert [i["product_id"] for i in r["items"]] == ["p_1"]
    assert r["excluded"] == {"allergen": 2, "unknown_ingredients": 3}
    block = r["items"][0]["allergy"]
    assert block["ingredient_status"] == "complete" and block["unsupported"] == ["nickel"]
    assert [x["evidence"] for x in block["results"]] == ["not_detected"] * 3
    json.dumps(r)


@pytest.mark.parametrize("domain,status,evidence,want", [
    ("food", "complete", "reported", "not_detected"), ("food", "partial", "reported", "unknown"),
    ("food", "complete", None, "unknown"), ("food", "complete", "conflicting", "unknown"),
    ("product", "complete", "reported", "unknown"), ("unknown", "complete", "reported", "unknown"),
])
def test_viewed_not_detected_only_for_complete_reported_food(domain, status, evidence, want):
    r = recommend("Rice Crackers", domain, "Rice, salt", ingredient_status=status, evidence_status=evidence, allergies=["milk"])
    assert [x["evidence"] for x in r["viewed"]["results"]] == [want]
    assert want == "not_detected" or r["viewed"]["ingredient_status"] == "partial"


def test_every_code_has_exactly_one_result():
    codes = supported_allergens()
    r = recommend("Mystery", allergies=codes + ["soy", "milk", "lupin", "sulfites"])
    assert [x["allergen"] for x in r["viewed"]["results"]] == r["viewed"]["applied"] == codes
    # 목록에 없는 철자는 별칭이어도 받은 철자 그대로 미지원으로 돌려준다(백엔드 검사와 같은 기준)
    assert r["viewed"]["unsupported"] == ["soy", "lupin", "sulfites"]
    assert {x["evidence"] for x in r["viewed"]["results"]} == {"unknown"}


def test_no_allergies_and_ocr_error():
    r = recommend("Chocolate Chip Cookies", "food", ingredient_status="error", candidates=COOKIES)
    assert r["viewed"]["ingredient_status"] == "error" and r["viewed"]["results"] == []
    assert {"p_1", "p_2", "p_3", "p_4"} <= {i["product_id"] for i in r["items"]}
    assert r["excluded"] == {"allergen": 0, "unknown_ingredients": 0}


def test_non_food_is_never_reported_as_not_detected():
    laptops = [row(1, "Apple MacBook Air Laptop", domain="product"), row(2, "Dell XPS Laptop", domain="product")]
    # 백엔드는 확인할 표시가 없는 일반 상품에만 not_applicable 을 보낸다. 추천은 그보다 덜 조심스러운 상태를 내지 않는다(security 4번)
    r = recommend("HP Laptop 15", "product", ingredient_status="not_applicable", allergies=["apple"], candidates=laptops)
    assert r["viewed"]["ingredient_status"] == "not_applicable" and r["viewed"]["results"][0]["evidence"] == "unknown"
    # 3.4 예외(사용자 승인): 둘 다 일반 상품이면 unknown 이어도 남기고 확인하지 않았다고 알린다
    assert {i["product_id"] for i in r["items"]} == {"p_1", "p_2"} and r["excluded"] == {"allergen": 0, "unknown_ingredients": 0}
    for item in r["items"]:
        assert item["allergy"]["ingredient_status"] == "not_applicable"
        assert item["allergy"]["results"][0]["evidence"] == "unknown"
        assert "did not check allergens" in item["reason"] and "detected" not in item["reason"]


def test_non_food_exception_needs_both_products_and_no_finding():
    laptops = [row(1, "Dell XPS Laptop", domain="product"), row(2, "Acer Laptop", "Contains milk", domain="product"),
               row(3, "Asus Laptop", domain="product", cross_contact_raw="May contain milk")]
    r = recommend("HP Laptop 15", "product", ingredient_status="not_applicable", allergies=["milk"], candidates=laptops)
    assert [i["product_id"] for i in r["items"]] == ["p_1"] and r["excluded"] == {"allergen": 2, "unknown_ingredients": 0}
    # 지금 상품의 종류를 모르면 예외가 아니다
    r = recommend("HP Laptop 15", "unknown", allergies=["milk"], candidates=laptops)
    assert r["items"] == [] and r["excluded"] == {"allergen": 2, "unknown_ingredients": 1}
    # 식품은 그대로 빠진다
    r = recommend("Oat Cookies", "food", allergies=["milk"], candidates=[row(1, "Ginger Cookies")])
    assert r["items"] == [] and r["excluded"] == {"allergen": 0, "unknown_ingredients": 1}


def test_text_lengths_stay_within_backend_limit():
    filler = "organic cane sugar and natural vanilla extract with sea salt " * 14
    codes = supported_allergens()
    r = recommend("Cookies", "food", f"{filler} skim milk powder", cross_contact_raw=f"Made on equipment that also handles {filler} shrimp",
                  allergies=["milk", "shellfish"], candidates=[row(1, "Oat Cookies", "Water, salt")])
    for result, word in zip(r["viewed"]["results"], ("milk", "shrimp")):
        text = result["basis"][0]["text"]
        assert len(text) <= 500 and word in text
    r = recommend("Cookies", "food", allergies=codes, candidates=[row(1, "Plain Cookies", "Water, salt")])
    assert len(r["items"]) == 1 and len(r["items"][0]["reason"]) <= 500
    assert all(len(x["message"]) <= 500 for x in r["viewed"]["results"])


def test_at_most_ten_items():
    r = recommend("Cookies", "food", allergies=["milk"], candidates=[row(i, f"Cookies No {i}", "Oats, sugar") for i in range(30)])
    assert len(r["items"]) == 10


def test_page_named_only_after_the_allergen_still_gets_alternatives():
    r = recommend("Cheddar Cheese", "food", allergies=["milk"], candidates=[
        row(1, "Vegan Cheese Slices", "Water, coconut oil, starch"), row(2, "Swiss Cheese", "Milk, salt")])
    # 'Vegan Cheese' 는 상품명에 치즈가 남아 있어 우유가 확인 불가다(2026-12-28 결정). 비교 대상으로 찾기는 했다
    assert r["items"] == [] and r["excluded"] == {"allergen": 1, "unknown_ingredients": 1}
    r = recommend("Almonds", "food", allergies=["almond"], candidates=[row(1, "Cashews", "Cashews, salt"), row(2, "Sliced Almonds", "Almonds")])
    assert [i["product_id"] for i in r["items"]] == ["p_1"] and r["excluded"]["allergen"] == 1


def test_misclassified_food_still_warns():
    r = recommend("Snack Box", "product", "Wheat flour, butter", allergies=["milk"])
    assert r["viewed"]["results"][0]["evidence"] == "contains"


def test_bad_domain_is_rejected():
    with pytest.raises(ValueError):
        recommend("x", "cosmetic")
