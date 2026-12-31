"""영어 상품명 품목 분류. 영어는 보통 마지막 명사가 품목이다('Peanut Butter Cookies'는 과자)."""
import pytest

from services.recommendation.contracts import UserProfile
from services.recommendation.food_types import food_type, same_kind
from services.recommendation.pipeline import Recommender
from services.recommendation.product_types import ACCESSORY, product_type
from services.recommendation.rankers import RuleRanker
from services.recommendation.tests.test_food_types import Fake, food


@pytest.mark.parametrize("name,kind", [
    ("Oatly Original Oat Milk, 64 fl oz", "마시는 우유류"), ("Organic Whole Milk 1 Gallon", "마시는 우유류"),
    ("Silk SOYMILK Vanilla", "마시는 우유류"), ("Chocolate Milk 12 Pack", "마시는 우유류"),
    ("Milk Chocolate Bar 3.5 oz", "과자·간식"), ("Almond Milk Yogurt", "요거트·치즈"), ("Greek Yogurt Plain", "요거트·치즈"),
    ("Sharp Cheddar Cheese Slices", "요거트·치즈"), ("Unsalted Butter Sticks", "요거트·치즈"),
    ("Skippy Creamy Peanut Butter 16oz", "스프레드·잼"), ("Strawberry Jam", "스프레드·잼"),
    ("Peanut Butter Cookies", "과자·간식"), ("Chocolate Chip Cookies", "과자·간식"), ("Lay's Potato Chips", "과자·간식"),
    ("Cheese Crackers", "과자·간식"), ("Vanilla Ice Cream", "아이스크림"), ("Chocolate Chip Protein Bars", "간식바"),
    ("Chicken Noodle Soup", "국·탕·찌개"), ("Tomato Soup", "국·탕·찌개"), ("Beef Stew", "국·탕·찌개"),
    ("Barilla Spaghetti", "면"), ("Instant Ramen Noodles", "면"), ("Macaroni & Cheese", "면"),
    ("Frozen Pepperoni Pizza", "피자·버거"), ("Pork Dumplings", "만두"), ("Chicken Nuggets", "튀김·까스"),
    ("Whole Wheat Bread", "빵·베이커리"), ("Blueberry Muffins", "빵·베이커리"),
    ("Orange Juice", "음료"), ("Green Tea Bags", "음료"), ("Ground Coffee Dark Roast", "음료"),
    ("Extra Virgin Olive Oil", "장·소스"), ("Tomato Ketchup", "장·소스"), ("Low Sodium Soy Sauce", "장·소스"),
    ("Real Mayonnaise", "장·소스"), ("Extra Firm Tofu", "두부·콩가공"), ("Napa Cabbage Kimchi", "김치·반찬"),
    ("Wild Caught Salmon Fillets", "수산물"), ("Frozen Raw Shrimp", "수산물"), ("Canned Tuna in Water", "수산물"),
    ("Ribeye Steak", "정육"), ("Boneless Chicken Breast", "정육"), ("Smoked Bacon", "정육"),
    ("Jasmine Rice 5 lb", "쌀·곡물"), ("Honey Nut Cereal", "쌀·곡물"), ("Rolled Oats", "쌀·곡물"),
    ("Raw Wildflower Honey", "꿀·시럽"), ("Pure Maple Syrup", "꿀·시럽"), ("Fresh Bananas", "과일·채소"),
    ("Vitamin D3 Gummies", "건강기능식품"), ("Protein Shake Vanilla", "영양식"),
    ("Large Brown Eggs", "달걀"), ("Roasted Almonds", "견과"), ("Mixed Nuts Lightly Salted", "견과"),
    ("Egg Noodles", "면"), ("Almond Milk", "마시는 우유류"), ("Peanut Butter", "스프레드·잼"),
    # 낱말 경계: tea/steak, ham/graham, oil/foil, egg/veggie
    ("Aluminum Foil", None), ("Graham Crackers", "과자·간식"), ("Veggie Burger Patties", "피자·버거"),
])
def test_english_food_type(name, kind):
    assert food_type(name) == kind
    assert food_type(name.upper()) == kind


def test_english_category_is_used_when_name_is_unknown():
    assert food_type("Oreo Double Stuf", "Snacks > Cookies") == "과자·간식"
    assert food_type("Mystery Item", "food") is None


@pytest.mark.parametrize("name,kind", [
    ("Dell 27 inch 4K Monitor", "모니터"), ("iPhone 15 Silicone Case", ACCESSORY), ("USB-C Charger 65W", ACCESSORY),
    ("Laptop Stand Aluminum", ACCESSORY), ("Tempered Glass Screen Protector", ACCESSORY),
    ("Seagate External Hard Drive 2TB", "저장장치"), ("SanDisk 128GB USB Flash Drive", "저장장치"),
    ("Samsung Galaxy S24 Ultra 256GB", "스마트폰"), ("Unlocked Smartphone 128GB", "스마트폰"),
    ("Samsung Galaxy Tab S9", "태블릿"), ("Android Tablet 10 inch", "태블릿"),
    ("HP Laptop 15.6 with Charger", "노트북"), ("AirPods Pro with Charging Case", "이어폰"),
    ("Digital Baby Monitor", None), ("Blood Pressure Monitor", None), ("Vitamin C 60 Tablets", None),
])
def test_english_product_type(name, kind):
    assert product_type(name) == kind


def test_generic_english_words_do_not_make_the_same_kind():
    assert not same_kind(None, "Organic Raw Wildflower Honey", None, ["Organic", "Dried", "Figs"])
    assert same_kind(None, "Turkish Dried Figs", None, ["Organic", "Dried", "Figs"])


def test_english_milk_page_recommends_only_safe_same_kind():
    rows = [food(1, "Organic Whole Milk", 0.9, ingredients_raw="Milk, Vitamin D3"),
            food(2, "Original Oat Milk", 0.3, ingredients_raw="Water, oats, sea salt"),      # 점수가 낮아도 품목 이름으로 찾는다
            food(3, "Almond Milk Unsweetened", 0.8, ingredients_raw="Water, almonds. May contain milk."),
            food(4, "Vanilla Soy Milk", 0.8),                                              # 성분 모름
            food(5, "Ribeye Steak", 0.8, ingredients_raw="Beef")]
    fake = Fake(rows)
    fake.name_matches = lambda words, limit, modifiers=(): [
        i for i, p in fake.items.items() if any(w.lower() in p.name.lower() for w in words)][:limit]
    r = Recommender(fake, fake, fake, RuleRanker()).recommend(
        UserProfile("u", allergens=["milk"]), "Whole Milk", min_score=0.5, score_margin=0.25, domain="food")
    assert [p.name for p in r.picks] == ["Original Oat Milk"]
    assert {v.product_id: v.levels["milk"] for v in r.excluded} == {
        "t:1": "contains", "t:3": "may_contain", "t:4": "unknown"}
