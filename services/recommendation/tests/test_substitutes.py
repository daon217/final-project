"""알레르기가 든 식품 대신 살 상품(substitutes.py). 아래 상품은 모두 시험용으로 만든 것이고 실제 상품이 아니다."""
import re

import pytest

from services.recommendation import substitutes
from services.recommendation.allergens import CONTAINS, NOT_DETECTED
from services.recommendation.api import MAX_ITEMS, recommend
from services.recommendation.tests.test_api import row

# (상품명, 성분표). 성분표가 없는 것, 다른 알레르기가 든 것, 혼입 문구가 있는 것도 섞었다
MADE_UP = [
    ("Farm Whole Milk", "Milk, vitamin D3"), ("Oat Milk Original", "Water, oats, sunflower oil, salt"), ("Rice Drink", "Water, rice, sunflower oil, salt"),
    ("Soy Milk Unsweetened", "Water, soybeans"), ("Almond Milk Vanilla", "Water, almonds, vanilla extract, salt"), ("Coconut Milk Beverage", "Water, coconut cream, salt"),
    ("Oat Milk Barista", "Water, oats, natural flavor"), ("Oat Milk Chocolate Bar", "Sugar, cocoa butter, oats"), ("Vegan Cheese Slices", "Water, coconut oil, potatoes, salt"),
    ("Cheddar Cheese", "Milk, salt, cheese cultures, enzymes"), ("Salted Butter", "Cream, salt"), ("Virgin Coconut Oil", "Coconut oil"), ("Cooking Olive Oil", "Extra virgin olive oil"),
    ("Plain Yogurt", "Milk, live cultures"), ("Unsweetened Applesauce", "Apples, water"), ("Vanilla Ice Cream", "Milk, cream, sugar, egg yolks, vanilla"), ("Mango Sorbet", "Mangoes, water, sugar"),
    ("Creamy Peanut Butter", "Peanuts, salt"), ("Sunflower Seed Butter", "Sunflower seeds, salt"), ("Almond Butter", "Almonds"), ("Tahini", "Sesame seeds"), ("Peanut Butter Cookies", "Wheat flour, peanuts, sugar"),
    ("Pumpkin Seed Butter", "Pumpkin seeds, salt", "May contain peanuts and tree nuts."),
    ("Roasted Salted Almonds", "Almonds, salt"), ("Mixed Nuts", "Cashews, almonds, walnuts, salt"), ("Roasted Sunflower Seeds", "Sunflower seeds, salt"), ("Crunchy Chickpeas", "Chickpeas, olive oil, salt"),
    ("Spaghetti", "Semolina (wheat), durum wheat flour"), ("Egg Noodles", "Durum wheat flour, egg yolks"), ("Brown Rice Penne", "Brown rice, water"), ("Corn Spaghetti", "Corn flour, water"),
    ("Chickpea Rotini", "Chickpeas, tapioca, pea protein, xanthan gum"), ("Rice Noodles", None), ("Rice Pasta Sauce", "Tomatoes, garlic, salt"),
    ("Sandwich Bread", "Wheat flour, water, yeast, salt"), ("Corn Tortillas", "Corn flour, water, lime"), ("Brown Rice Cakes", "Brown rice, salt"),
    ("All Purpose Flour", "Wheat flour, malted barley flour"), ("White Rice Flour", "Rice flour"), ("Almond Flour", "Almonds"),
    ("Soy Sauce", "Water, wheat, soybeans, salt"), ("Coconut Aminos", "Coconut nectar, sea salt"), ("Tomato Ketchup", "Tomatoes, sugar, salt"),
    ("Large Brown Eggs", "Eggs"), ("Egg Replacer", "Potato starch, tapioca starch, baking soda"), ("Ground Flaxseed", "Flaxseeds"), ("Chia Seeds", "Chia seeds"),
    ("Mayonnaise", "Soybean oil, eggs, vinegar, salt"), ("Classic Hummus", "Chickpeas, tahini, olive oil, garlic, salt"), ("Guacamole", "Avocados, onions, salt"),
    ("Oat Milk Expired", "Water, oats"), ("Stainless Milk Frother", None)]
CANDIDATES = [row(i, name, text, **({"cross_contact_raw": more[0]} if more else {}) | ({"availability": "ended"} if "Expired" in name else {}) | ({"domain": "product"} if "Frother" in name else {}))
              for i, (name, text, *more) in enumerate(MADE_UP)]
NAMES = {c["product_id"]: c["name"] for c in CANDIDATES}
# 사용자의 알레르기 -> 보고 있는 상품(성분표 없이 이름만)
VIEWED = {"milk": ["Farm Whole Milk", "Plain Yogurt", "Salted Butter", "Vanilla Ice Cream"], "peanut": ["Creamy Peanut Butter", "Dry Roasted Peanuts"],
          "wheat": ["Spaghetti, 16 oz", "Whole Wheat Bread", "All Purpose Wheat Flour"], "egg": ["Large Brown Eggs", "Mayonnaise"], "tree_nut": ["Almond Milk Vanilla", "Almond Butter", "Mixed Nuts"],
          "soybean": ["Soy Sauce", "Soy Milk"]}


def look(name, allergies, **kw):
    """보고 있는 상품과 이름이 같은 후보는 뺀다. 추천에 나온 {이름: 이유}."""
    found = recommend(name, "food", allergies=allergies, candidates=[c for c in CANDIDATES if c["name"] != name.split(",")[0]], **kw)
    for item in found["items"]:  # 판정 기준은 비슷한 상품과 같다
        assert {r["evidence"] for r in item["allergy"]["results"]} == {NOT_DETECTED} and item["allergy"]["ingredient_status"] == "complete", item
        assert "safe" not in item["reason"].lower() and len(item["reason"]) <= 500
    assert len(found["items"]) <= MAX_ITEMS and len({i["product_id"] for i in found["items"]}) == len(found["items"])
    return {NAMES[i["product_id"]]: i["reason"] for i in found["items"]}


@pytest.mark.parametrize("allergy,name,new", [
    ("milk", "Farm Whole Milk", ["Oat Milk Original", "Rice Drink", "Coconut Milk Beverage"]), ("milk", "Salted Butter", ["Cooking Olive Oil"]),
    ("peanut", "Creamy Peanut Butter", ["Sunflower Seed Butter", "Almond Butter"]), ("wheat", "Spaghetti, 16 oz", ["Brown Rice Penne", "Corn Spaghetti"]),
    ("wheat", "Whole Wheat Bread", ["Corn Tortillas", "Brown Rice Cakes"]), ("soybean", "Soy Sauce", ["Coconut Aminos"]), ("egg", "Large Brown Eggs", ["Ground Flaxseed", "Unsweetened Applesauce"])])
def test_a_food_with_the_allergen_gets_another_kind(allergy, name, new):
    found = look(name, [allergy])
    label = substitutes.alternative_to(name)[0]
    assert all(found[n].startswith(f"Alternative to {label}. No {allergy} detected") for n in new), found


def test_every_allergy_is_checked():
    assert "Almond Milk Vanilla" in look("Farm Whole Milk", ["milk"]) and "Oat Milk Barista" not in look("Farm Whole Milk", ["peanut", "milk", "mustard"])
    assert not {"Almond Milk Vanilla", "Soy Milk Unsweetened"} & set(look("Farm Whole Milk", ["milk", "tree_nut", "soybean"]))
    assert not {"Almond Butter", "Pumpkin Seed Butter"} & set(look("Creamy Peanut Butter", ["peanut", "tree_nut"]))
    assert not look("Soy Sauce", ["soybean", "coconut"]).keys() & {"Coconut Aminos"}


def test_a_label_that_only_repeats_the_name_is_still_not_a_label():
    assert "Virgin Coconut Oil" not in look("Salted Butter", ["milk"])  # 성분표가 'Coconut oil' 뿐이다. 판정 기준은 바꾸지 않았다


def test_similar_items_come_first_and_the_limit_holds():
    many = [row(100 + i, f"Oat Milk No {i}", "Water, oats") for i in range(12)]
    plain = [row(i, n, t) for i, (n, t) in enumerate([("Coconut Aminos", "Coconut nectar, salt"), ("Tomato Ketchup", "Tomatoes, sugar, salt")])]
    found = recommend("Soy Sauce", "food", allergies=["soybean"], candidates=plain)["items"]
    assert [i["product_id"] for i in found] == ["p_1", "p_0"] and found[0]["reason"].startswith("Similar item")
    assert len(recommend("Farm Whole Milk", "food", allergies=["milk"], candidates=many)["items"]) == MAX_ITEMS


def test_when_no_substitute_is_offered():
    aminos = [row(1, "Coconut Aminos", "Coconut nectar, salt")]
    ask = lambda name="Soy Sauce", domain="food", **kw: recommend(name, domain, candidates=aminos, **{"allergies": ["soybean"]} | kw)["items"]
    assert ask() and not ask(domain="unknown")  # 백엔드는 화장품을 unknown 으로 보낸다(security 5차 7번)
    assert not ask(allergies=["milk"]) and not ask(allergies=[]) and not ask(domain="product")  # 알레르기가 들어 있다고 확인된 식품일 때만
    assert not recommend("Soy Sauce", "food", allergies=["soybean"], candidates=[a | {"availability": "ended"} for a in aminos])["items"]
    found = recommend("Soy Sauce", "food", allergies=["soybean", "coconut", "milk"], candidates=aminos + [row(2, "Coconut Aminos Garlic Blend", None)])
    assert not found["items"] and found["excluded"] == {"allergen": 2, "unknown_ingredients": 0}


def test_no_vegan_cheese_and_no_other_foods():
    assert not any(re.search("cheese", label) for label, *_ in substitutes._FOODS)
    for name in VIEWED["milk"] + ["Cheddar Cheese"]:
        assert not {"Vegan Cheese Slices", "Oat Milk Chocolate Bar", "Oat Milk Expired", "Stainless Milk Frother"} & set(look(name, ["milk"])), name
    for name in ("Milk Chocolate", "Peanut Butter Cookies", "Oat Milk Chocolate Bar", "Rice Pasta Sauce", "Butter Popcorn", "Whole Milk Ricotta Cheese", "Bread Crumbs", "Chocolate Eggs", "Egg Salad", ""):
        assert substitutes.alternative_to(name) is None, name


def test_nothing_with_an_allergen_or_a_doubt_is_recommended():
    for allergy, names in VIEWED.items():
        for name in names:
            viewed = recommend(name, "food", allergies=[allergy], candidates=[])["viewed"]
            assert viewed["results"][0]["evidence"] == CONTAINS and look(name, [allergy]) and look(name, [allergy, "banana"]) is not None, name
