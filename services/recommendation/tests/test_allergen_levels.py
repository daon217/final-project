"""알레르기 4단계 판정(함유 / 혼입 가능 / 확인 불가 / 감지 안 됨)과 영어 성분표 회귀 테스트."""
import pytest

from services.recommendation.allergens import (
    CONTAINS, MAY_CONTAIN, NOT_DETECTED, UNKNOWN, assess, detect, focus_query, mentions, page_warnings)
from services.recommendation.contracts import CollectedProduct, UserProfile
from services.recommendation.pipeline import Recommender
from services.recommendation.rankers import RuleRanker
from services.recommendation.tests.test_food_types import Fake, food

TREE_NUTS = ("almond", "cashew", "pistachio", "hazelnut", "macadamia", "walnut", "pine_nut")


def verdict(code, text=None, *, name="item", profile=None, **fields):
    if text is not None:
        fields["ingredients_raw"] = text
    p = CollectedProduct.from_dict({"source": "t", "source_listing_id": "x", "name": name, **fields})
    return assess(p, UserProfile("u", allergens=[code], **(profile or {})))


def level(code, text=None, **kw):
    return verdict(code, text, **kw).levels[code]


# --- 미탐 ---------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "shrimp", "Shrimps", "PRAWNS", "crab", "Crab meat", "lobster", "crayfish", "crawfish", "langoustine", "krill oil",
    "crustacean shellfish", "Shellfish", "새우", "게", "바닷가재", "랍스터"])
def test_shellfish_allergy_catches_crustaceans(text):
    for field in ("ingredients_raw", "allergen_notice_raw"):
        v = verdict("shellfish", **{field: text})
        assert not v.safe and v.levels == {"shellfish": CONTAINS} and v.detected == ["shellfish"]


@pytest.mark.parametrize("declared", ["shrimp", "crab", "shellfish", "crustacean_shellfish"])
def test_shellfish_allergy_catches_declared_crustacean_codes(declared):
    assert level("shellfish", allergens_declared=[declared]) == CONTAINS


def test_shellfish_label_is_not_clean_for_shrimp_and_crab_users():
    for code in ("shrimp", "crab"):
        assert level(code, "potato, salt", allergen_notice_raw="Contains: Shellfish") == CONTAINS
        assert level(code, "lobster") == NOT_DETECTED
    # 신고 코드 shellfish 는 갑각류·조개류·연체류를 모두 뜻해, 그중 하나만 고른 사용자에게는 어느 쪽인지 알 수 없다
    for code in ("shrimp", "crab", "squid", "octopus"):
        assert level(code, "potato, salt", allergens_declared=["shellfish"]) == UNKNOWN


@pytest.mark.parametrize("text", [
    "clam", "Clams", "clam juice", "mussels", "oyster", "Oyster Sauce", "scallops", "abalone", "cockles", "whelk", "conch",
    "squid", "calamari", "cuttlefish", "octopus", "escargot", "mollusk", "Molluscs", "조개", "굴", "굴소스", "전복", "오징어", "낙지"])
def test_shellfish_allergy_includes_mollusks(text):
    """2026-12-28 사용자 결정: shellfish 는 갑각류와 조개류(연체류 포함)를 모두 뜻한다."""
    assert level("shellfish", text) == CONTAINS
    assert level("shellfish", "rice", allergen_notice_raw=f"May contain {text}") == MAY_CONTAIN


@pytest.mark.parametrize("text", [
    "oyster mushroom", "King Oyster Mushrooms", "scalloped potatoes", "oyster crackers", "clamshell", "crabapple"])
def test_shellfish_lookalikes(text):
    # 크래커와 감자 요리는 속 성분이 없고 clamshell(용기)은 성분 이름이 아니라 끝까지 읽은 것이 아니다. '함유'로 잘못 잡지만 않으면 된다
    assert level("shellfish", f"{text}, water") == (UNKNOWN if text in ("scalloped potatoes", "oyster crackers", "clamshell") else NOT_DETECTED)
    assert level("shellfish", f"{text}, oysters") == CONTAINS


def test_squid_and_octopus_codes_stay_separate():
    assert level("squid", "octopus") == NOT_DETECTED and level("octopus", "squid") == NOT_DETECTED
    assert level("squid", "clam") == NOT_DETECTED and level("shrimp", "clam") == NOT_DETECTED
    assert level("squid", "mollusks") == CONTAINS and level("octopus", "Contains: shellfish") == UNKNOWN


MISSES = {
    "milk": ["ghee", "butter", "cheddar cheese", "cream", "Heavy Cream", "BUTTERMILK", "half and half", "Half & Half",
             "mozzarella", "parmesan", "Parmigiano Reggiano", "ricotta", "feta", "yogurt", "yoghurt", "kefir", "curds",
             "sodium caseinate", "whey protein isolate", "lactalbumin", "ice cream", "crème fraîche", "custard",
             "milk powder", "nonfat dry milk", "skimmilk", "milkpowder", "goat milk", "lactose-free milk",
             "almond milk chocolate", "white chocolate", "hazelnut cream", "potato cream soup", "coconut cream pie", "dairy", "non-dairy creamer", "butterfat", "dulce de leche"],
    "egg": ["mayonnaise", "Mayo", "eggs", "Egg Whites", "albumen", "albumin", "ovalbumin", "meringue", "eggnog", "aioli",
            "dried eggwhite"],
    "wheat": ["semolina", "durum", "spelt", "farro", "farina", "einkorn", "emmer", "kamut", "triticale", "bulgur",
              "couscous", "seitan", "graham flour", "matzo", "panko", "bread crumbs", "all-purpose flour", "flour",
              "enriched flour", "Unbleached Flour", "wheatflour", "vital wheat gluten", "freekeh"],
    "soy": ["soya lecithin", "soybeans", "tofu", "edamame", "tempeh", "miso", "tamari", "textured vegetable protein"],
    "peanut": ["peanuts", "ground nuts", "groundnut oil", "arachis oil", "mixed nuts"],
    "sesame": ["tahini", "halva", "sesame seeds", "hummus"],
    "almond": ["almonds", "marzipan", "almond milk"], "hazelnut": ["filberts", "gianduja", "praline"],
    "pine_nut": ["pine nuts", "pinenuts", "pignoli"], "walnut": ["walnuts"], "cashew": ["cashews"],
    "pistachio": ["pistachios"], "macadamia": ["macadamias"],
    "squid": ["calamari"], "salmon": ["lox", "fish"], "tuna": ["albacore", "Fish"], "mackerel": ["fish"],
    "pork": ["ham", "bacon", "lard"], "corn": ["maize", "polenta", "cornstarch", "popcorn"], "tomato": ["ketchup", "tomatoes"],
    "sulfite": ["sulfur dioxide", "sodium metabisulfite", "sulphites"],
}


@pytest.mark.parametrize("code,text", [(c, t) for c, ts in MISSES.items() for t in ts])
def test_english_misses(code, text):
    assert level(code, text) == CONTAINS
    assert level(code, f"Salt, {text.upper()} (2%), water") == CONTAINS


def test_tree_nuts_label_hits_every_individual_nut():
    for text in ("tree nuts", "Tree Nut", "TREE NUTS", "nuts", "mixed nuts"):
        for code in TREE_NUTS:
            assert level(code, "sugar", allergen_notice_raw=f"Contains: {text}") == CONTAINS, (text, code)
    assert level("almond", allergens_declared=["tree_nuts"]) == CONTAINS
    assert level("peanut", "tree nuts") == NOT_DETECTED


# --- 오탐 ---------------------------------------------------------------
FALSE_ALARMS = {
    "egg": ["eggplant", "Eggplants", "veggie broth", "Parmigiano Reggiano", "nutmeg ground", "vegan mayonnaise",
            "egg-free mayo", "eggless noodles"],
    "wheat": ["buckwheat", "Buckwheat Flour", "rice flour", "almond flour", "corn gluten meal", "glutinous rice",
              "gluten-free oats"],
    "milk": ["oat milk", "Oatmilk", "soy milk", "almond milk", "coconut milk", "coconut cream", "rice milk", "cashew milk",
             "peanut butter", "Creamy Peanut Butter", "almond butter", "cocoa butter", "shea butter", "apple butter",
             "vegan butter", "plant-based butter", "dairy-free cheese", "vegan cream cheese", "butternut squash",
             "cream of tartar", "milk thistle", "lactic acid", "butter beans", "oat creamer"],
    "corn": ["peppercorns", "acorn squash", "corned beef", "cornichons"],
    "apple": ["pineapple", "Pineapples"], "mango": ["mangosteen"], "crab": ["crabapple", "crab apples"],
    "beef": ["beefsteak tomato", "plant-based beef"], "pork": ["graham flour", "hamburger bun", "collards", "turkey bacon"],
    "peanut": ["pine nuts", "coconut", "nutmeg", "donuts", "butternut squash", "water chestnuts", "macadamia nuts"],
    "almond": ["coconut", "pine nuts", "peanuts", "walnuts", "nutritional yeast", "doughnut", "cashew nuts"],
    "salmon": ["shellfish", "goldfish crackers"],
}


@pytest.mark.parametrize("code,text", [(c, t) for c, ts in FALSE_ALARMS.items() for t in ts])
def test_english_false_alarms(code, text):
    # 완제품·대체품 이름은 속 성분을 적어야 끝까지 읽은 것이고, 이름과 함께 나온 부정('gluten-free oats')은 확인 불가다.
    # 다른 성분과 함께 적혀 있어도 같다(security 재검사 1·3번. 예전에는 '감지 안 됨'을 기대했다). '함유'로 잡지는 않는다.
    made = any(w in text for w in ("vegan", "plant-based", "-free", "eggless", "broth", "bun", "donut", "doughnut", "crackers", "creamer", "bacon",
                                    "corned", "cornichon"))  # 절인 물의 덱스트로스와 식초(security 5차 2번과 같은 기준)
    for label in (text, f"Salt, {text.upper()} (2%), water"):
        assert level(code, label) == (UNKNOWN if made else NOT_DETECTED)


def test_false_friend_does_not_hide_a_real_allergen_next_to_it():
    assert level("egg", "eggplant, egg") == CONTAINS
    assert level("milk", "oat milk, milk") == CONTAINS
    assert level("wheat", "buckwheat flour, wheat flour") == CONTAINS
    assert level("milk", "peanut butter (peanuts, butter)") == CONTAINS
    assert set(detect(["buckwheat"])) == {"buckwheat"}


# --- 혼입 가능 -----------------------------------------------------------
@pytest.mark.parametrize("text", [
    "Oats, sugar. May contain peanuts.",
    "Oats, sugar. May contain traces of milk, eggs, and peanuts.",
    "Oats, sugar, may contain peanuts",
    "Oats, sugar. Processed in a facility that also processes milk, eggs and peanuts.",
    "Oats, sugar. Made on shared equipment with peanuts.",
    "Oats, sugar\nManufactured on equipment that processes products containing peanuts",
    "Oats, sugar. This facility also handles tree nuts, peanuts.",
    "Oats, sugar. Peanuts may be present.",
    "Oats, sugar. Packed in the same factory as peanuts.",
    "Oats, sugar. Peanut-free recipe. May contain peanuts.",
    "귀리, 설탕. 이 제품은 우유, 땅콩을 사용한 제품과 같은 제조시설에서 제조하고 있습니다.",
])
def test_cross_contact_statements(text):
    for kw in ({"ingredients_raw": text}, {"ingredients": text.split(", ")}):
        v = verdict("peanut", **kw)
        assert v.levels == {"peanut": MAY_CONTAIN} and not v.safe and "혼입" in v.reasons[0]
        loose = verdict("peanut", profile={"exclude_cross_contact": False}, **kw)
        assert loose.safe and loose.levels == {"peanut": MAY_CONTAIN}  # 추천은 허용해도 '감지 안 됨'이라 하지 않는다


def test_cross_contact_scope_ends_at_the_statement():
    # 'Contains' 표시의 대두가 성분표에도 있어야 한다. 없으면 서로 다른 근거라 밀이 확인 불가가 된다(security 6번)
    text = "Ingredients: oats, sugar, soy lecithin. May contain milk, eggs, and tree nuts. Contains soy."
    got = {c: level(c, text) for c in ("milk", "egg", "almond", "soy", "wheat")}
    assert got == {"milk": MAY_CONTAIN, "egg": MAY_CONTAIN, "almond": MAY_CONTAIN, "soy": CONTAINS, "wheat": NOT_DETECTED}
    assert level("milk", "May contain nuts; Contains: milk") == CONTAINS
    assert level("milk", "May contain nuts Contains: milk") == CONTAINS
    assert level("milk", "Ingredients: milk, sugar, may contain peanuts") == CONTAINS
    assert level("milk", "milk, may contain milk") == CONTAINS  # 함유가 혼입보다 우선


def test_cross_contact_heading_on_its_own_line():
    assert level("milk", "Oats, sugar\nMay contain:\nmilk, eggs") == MAY_CONTAIN


def test_cross_contact_field_and_notice_field():
    assert level("peanut", "rice", cross_contact_raw="peanuts, soy") == MAY_CONTAIN
    assert level("shellfish", "rice", cross_contact_raw="May contain shrimp") == MAY_CONTAIN
    assert level("milk", "rice", allergen_notice_raw="Contains wheat. May contain milk.") == MAY_CONTAIN
    assert level("milk", "rice", allergens_declared=["may contain milk"]) == MAY_CONTAIN


def test_mentions_keep_cross_contact_for_http_warnings():
    # http_service 는 detect() 로 경고를 만든다. 혼입 문구를 빼면 지금 나가던 경고가 사라진다.
    assert set(detect(["may contain peanuts"])) == {"peanut"}
    assert set(mentions("shellfish", detect(["prawn crackers"]))) == {"shrimp"}
    assert mentions("shellfish", detect(["rice"])) == []


# --- 부정 표현 -----------------------------------------------------------
@pytest.mark.parametrize("code,text", [
    ("milk", "dairy-free"), ("milk", "Dairy Free"), ("milk", "milk-free"), ("wheat", "gluten-free"),
    ("milk", "contains no milk"), ("milk", "Does not contain milk, eggs, or peanuts."), ("egg", "Does not contain milk, eggs, or peanuts."),
    ("egg", "Free from milk, eggs and nuts"), ("peanut", "made in a peanut-free facility"), ("almond", "tree nut free"),
    ("egg", "without eggs"), ("sulfite", "no added sulfites"), ("soy", "soy-free"), ("shellfish", "shellfish-free"),
])
def test_negated_mentions_are_not_contains(code, text):
    assert level(code, f"rice, salt. {text}") == NOT_DETECTED


def test_non_dairy_is_not_a_milk_free_claim():
    assert level("milk", "rice, salt. non-dairy") == UNKNOWN  # 카세인(우유)이 든 크리머에도 쓰는 말이다


@pytest.mark.parametrize("text", [
    "dairy-free, sodium caseinate", "lactose-free milk", "Dairy free. Contains: milk", "milk, free range eggs",
    "no preservatives, milk, sugar", "Free from artificial colors, milk, wheat flour", "Free from nuts, milk, sugar",
    "contains no nuts or eggs, milk", "butter, gluten-free"])
def test_negation_never_hides_a_positive_mention(text):
    assert level("milk", text) == CONTAINS


@pytest.mark.parametrize("code,text", [
    ("milk", "Sugar, milk\nFree from artificial colors"), ("soy", "Contains: milk, soy Free from: nuts"),
    ("wheat", "Oats, wheat\nFree of GMOs"), ("milk", "Artificial colors: No\nMilk, sugar"),
    ("milk", "Dairy free\nmilk, sugar"), ("milk", "Vegan\nMilk, sugar"), ("peanut", "Contains no milk or\npeanuts")])
def test_negation_does_not_cross_lines_or_statements(code, text):
    assert level(code, text) == CONTAINS


@pytest.mark.parametrize("text", ["Artificial colors: No Milk, sugar", "Dairy free: No", "with or without milk"])
def test_unclear_negation_is_unknown(text):
    """정해 둔 문장과 똑같지 않은 부정은 있다는 뜻도 없다는 뜻도 아니다(security 재검사 2번. 예전에는 '함유'로 보았다)."""
    assert level("milk", text) == level("milk", f"Oats, sugar. {text}") == UNKNOWN


def test_negation_does_not_leak_between_list_items():
    assert level("milk", ingredients=["contains no nuts", "milk"]) == CONTAINS


def test_negative_claim_alone_is_not_proof():
    assert level("milk", name="Dairy-Free Cookies") == UNKNOWN


# --- 확인 불가 -----------------------------------------------------------
@pytest.mark.parametrize("fields", [
    {}, {"ingredients_raw": ""}, {"ingredients_raw": "Ingredients:"}, {"ingredients_raw": "N/A"}, {"ingredients": ["unknown"]},
    {"ingredients_raw": "See package for ingredients"}, {"ingredients_raw": "Refer to product label"},
    {"ingredients_raw": "상세페이지 참조"}, {"allergen_notice_raw": "Not available"},
    {"cross_contact_raw": "May contain soy"},  # 혼입 문구만 있고 성분은 모름
    {"ingredients_raw": "Oats, sugar, natural fla..."}, {"ingredients_raw": "Oats, sugar, sal…"},
    {"ingredients_raw": "Oats, chocolate chips (sugar, cocoa"}, {"ingredients_raw": "Oats, su\ufffd\ufffdr"},
    {"ingredients_raw": "Oats, sugar,"}, {"ingredients_raw": "Oats, sugar and"}, {"ingredients_raw": "Oats, [illegible], salt"},
])
def test_missing_or_partial_information_is_unknown(fields):
    v = verdict("milk", **fields)
    assert v.levels == {"milk": UNKNOWN} and not v.safe and v.detected == []
    assert any(r.startswith("성분 정보 없음") for r in v.reasons)  # http_service.allergy_exclusions 가 세는 접두어
    assert verdict("milk", profile={"exclude_unknown": False}, **fields).levels == {"milk": UNKNOWN}


def test_partial_information_still_reports_what_was_read():
    assert level("milk", "Oats, milk, sug...") == CONTAINS
    assert level("milk", "Oats, sug... May contain milk.") == MAY_CONTAIN


def test_name_is_evidence_too():
    v = verdict("shrimp", "potato, salt", name="Shrimp Chips")
    assert v.levels == {"shrimp": CONTAINS} and v.basis["shrimp"] == ("title", "Shrimp Chips")
    assert level("milk", "oats, water", name="Oat Milk") == NOT_DETECTED


def test_complete_label_is_not_detected_not_safe_claim():
    v = verdict("milk", "Oats, sugar, salt.")
    assert v.safe and v.levels == {"milk": NOT_DETECTED} and v.reasons == []


# --- 미지원 코드 ----------------------------------------------------------
def test_unsupported_profile_code_is_reported_not_ignored():
    v = verdict("lupin", "rice, salt")
    assert v.unsupported == ["lupin"] and not v.safe and v.levels == {} and "미지원" in v.reasons[0]
    fake = Fake([food(1, "Rice Crackers", 0.9, ingredients_raw="rice, salt")])
    r = Recommender(fake, fake, fake, RuleRanker()).recommend(
        UserProfile("u", allergens=["lupin"]), "Rice Crackers", domain="food")
    assert r.picks == [] and any("미지원" in n and "lupin" in n for n in r.notes)


def test_client_spelling_of_a_known_code_is_supported():
    assert not verdict("soybean", "soy flour").safe
    assert verdict("soybean", "soy flour").levels == {"soy": CONTAINS}


def test_unknown_declared_code_is_reported_and_blocks_not_detected():
    v = verdict("milk", "rice", allergens_declared=["A07"])
    assert v.unsupported == ["A07"] and v.levels == {"milk": UNKNOWN}


# --- 목록이 잘린 경우 / 보고 있는 페이지 경고(http_service) ---------------------
def test_list_at_the_transport_limit_may_be_truncated():
    # 원문은 4000자, 신고 코드는 32개까지라 꽉 찬 값은 뒤가 잘렸을 수 있다. 나뉜 목록만으로는 전체인지 알 수 없다.
    assert level("milk", "salt, " * 665 + "sugar oats") == UNKNOWN
    assert level("milk", "salt, " * 600 + "sugar") == NOT_DETECTED
    assert level("milk", ingredients=["salt"] * 100) == level("milk", ingredients=["salt"]) == UNKNOWN
    assert level("milk", ingredients=["milk"] + ["salt"] * 99) == CONTAINS
    assert level("milk", "salt", allergens_declared=["egg"] * 32) == UNKNOWN


def test_not_detected_needs_the_whole_ingredient_list_of_a_food():
    """2026-12-28 승인: '감지 안 됨'은 식품이고 성분표 전체가 있을 때만."""
    assert verdict("milk", "rice, salt").ingredient_status == "complete"
    assert level("milk", allergens_declared=["wheat"]) == UNKNOWN            # 신고 코드만 있음
    assert level("milk", allergen_notice_raw="Contains: wheat") == UNKNOWN   # 알레르기 표시만 있음
    for status in ("not_reported", "negative_claim_unverified", "conflicting", "image_only", "ocr_unverified"):
        assert level("milk", "rice, salt", evidence_status=status) == UNKNOWN
    p = CollectedProduct.from_dict({"source": "t", "source_listing_id": "x", "name": "Soap", "ingredients_raw": "salt"})
    v = assess(p, UserProfile("u", allergens=["milk"]), food=False)
    assert v.levels == {"milk": UNKNOWN} and v.safe


def test_fish_group():
    for text in ("anchovies", "Anchovy paste", "COD", "haddock", "pollock", "tilapia", "trout", "sardines", "surimi", "fish sauce",
                 "Worcestershire sauce", "salmon", "tuna", "mackerel", "Contains: Fish", "멸치", "고등어"):
        assert level("fish", text) == CONTAINS, text
    for text in ("shellfish", "crayfish"):
        assert level("fish", f"{text}, water") == NOT_DETECTED, text
    for text in ("goldfish crackers", "code"):  # 생선으로 잡지는 않지만 아는 성분 이름도 아니다
        assert level("fish", f"{text}, water") == UNKNOWN, text
    assert level("fish", "rice", allergens_declared=["tuna"]) == CONTAINS
    assert level("tuna", "rice", allergens_declared=["fish"]) == CONTAINS
    assert level("tuna", "cod") == NOT_DETECTED


def test_tree_nut_group():
    for text in ("pecans", "Brazil nuts", "chestnuts", "tree nuts", "nuts", "almonds", "cashews", "walnuts", "pistachios",
                 "hazelnuts", "macadamia nuts", "pine nuts", "호두", "견과류"):
        assert level("tree_nut", text) == CONTAINS, text
    for text in ("peanuts", "nutmeg", "water chestnuts", "coconut", "Coconut milk", "butternut squash"):
        assert level("tree_nut", f"{text}, water") == NOT_DETECTED, text
    for text in ("donuts", "tree nut-free salt"):
        assert level("tree_nut", f"{text}, water") == UNKNOWN, text
    assert level("tree_nut", "rice", allergens_declared=["almond"]) == CONTAINS
    assert level("almond", "pecans") == NOT_DETECTED
    for code in ("tree_nuts", "Tree Nuts", "treenut"):
        assert verdict(code, "pecans").levels == {"tree_nut": CONTAINS}


def test_basis_names_the_source():
    v = verdict("milk", "oats, whey powder")
    assert v.basis == {"milk": ("ingredients", "whey powder")}
    assert verdict("peanut", "oats. May contain peanuts.").basis["peanut"] == ("ingredients", "May contain peanuts")
    assert verdict("peanut", "oats", cross_contact_raw="Made with peanuts nearby").basis["peanut"][0] == "cross_contact"
    assert verdict("milk", "oats").basis == {}


def warned(allergens, name="Snack", ingredients=(), declared=(), food=True):
    return page_warnings(name, list(ingredients), list(declared), allergens, food=food)


def test_page_warnings_cover_shellfish_and_declared_codes():
    assert warned(["shellfish"], declared=["shrimp"]) == {"shellfish": "declared"}
    assert warned(["shellfish"], ingredients=["lobster"]) == {"shellfish": "text"}
    assert warned(["almond"], declared=["tree_nuts"]) == {"almond": "declared"}
    assert warned(["peanut"], name="Creamy Peanut Butter") == {"peanut": "text"}
    assert warned(["milk"], name="Oat Milk", ingredients=["water", "oats"]) == {}


def test_page_warnings_do_not_drop_cross_contact_statements():
    assert warned(["milk"], ingredients=["귀리", "이 제품은 우유", "땅콩을 사용한 제품과 같은 제조시설에서 제조"]) == {"milk": "text"}
    assert warned(["milk"], ingredients=["oats", "made in a facility that also processes milk"]) == {"milk": "text"}


def test_page_warnings_when_food_is_misclassified_as_product():
    # 성분표나 신고 코드는 일반 상품으로 분류됐어도 확인한다. 상품명은 'Apple MacBook'이 사과로 잡히므로 식품일 때만 본다.
    assert warned(["milk"], ingredients=["wheat flour", "butter"], food=False) == {"milk": "text"}
    assert warned(["milk"], declared=["milk"], food=False) == {"milk": "declared"}
    assert warned(["apple"], name="Apple MacBook Air", food=False) == {}


def test_product_domain_checks_candidates_that_have_a_label():
    rows = [food(1, "Snack Gift Box A", 0.9, ingredients_raw="peanuts, salt"), food(2, "Snack Gift Box B", 0.8, ingredients_raw="rice, salt"),
            food(3, "Gift Box", 0.7)]
    fake = Fake(rows)
    r = Recommender(fake, fake, fake, RuleRanker()).recommend(
        UserProfile("u", allergens=["peanut"]), "Gift Box", domain="product")
    assert {p.product_id for p in r.picks} == {"t:2", "t:3"} and r.excluded[0].levels == {"peanut": CONTAINS}
    # 일반 상품 검색어에서는 알레르기 단어를 빼지 않는다('Apple MacBook')
    fake = Fake([food(1, "Apple MacBook Air", 0.9)])
    r = Recommender(fake, fake, fake, RuleRanker()).recommend(
        UserProfile("u", allergens=["apple"]), "Apple MacBook", domain="product")
    assert [p.product_id for p in r.picks] == ["t:1"] and not any("대신" in n for n in r.notes)


# --- 검색어 --------------------------------------------------------------
def test_focus_query_english():
    assert focus_query("Eggplant Dip", ["egg"]) == ("Eggplant Dip", [])
    assert focus_query("Oat Milk", ["milk"]) == ("Oat Milk", [])
    assert focus_query("Creamy Peanut Butter", ["milk"]) == ("Creamy Peanut Butter", [])
    assert focus_query("Buckwheat Noodles", ["wheat"]) == ("Buckwheat Noodles", [])
    assert focus_query("Shrimp Tempura", ["shellfish"])[0] == "Tempura"
    assert focus_query("Butter Cookies", ["milk"])[0] == "Cookies"
    assert focus_query("Eggs Benedict", ["egg"])[0] == "Benedict"
