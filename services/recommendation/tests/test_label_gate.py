"""'감지 안 됨'은 성분표의 모든 낱말을 알 때만 낸다(label_gate.py). 번호는 보고/security_reco_재검사.md 의 문제 번호다."""
import re

import pytest

from services.recommendation import allergens as al, known_words as kw, label_gate
from services.recommendation.allergens import CONTAINS, MAY_CONTAIN, NOT_DETECTED, UNKNOWN
from services.recommendation.tests.test_allergen_safety import _dictionary, level, verdict

ALL = list(al.ALLERGENS)
# 실제 표시를 옮긴 것이다. 출처는 보고/reco.md 에 있다. 두 번째는 'Oat base (water, oats)' 의 괄호만 풀었다: 실제 원료가 하나라 이제 전체 목록으로 보지 않는다
LABELS = [
    "WHOLE GRAIN WHEAT, CANOLA OIL, SEA SALT. CONTAINS: WHEAT.",
    "Water, oats. Contains 2% or less of: low erucic acid rapeseed oil, dipotassium phosphate, calcium carbonate, tricalcium phosphate, "
    "sea salt, dicalcium phosphate, riboflavin, vitamin A acetate, vitamin D2, vitamin B12.",
    "Tomato concentrate from red ripe tomatoes, distilled vinegar, high fructose corn syrup, corn syrup, salt, spice, onion powder, natural flavoring.",
    "Whole Grain Oats, Corn Starch, Sugar, Salt, Tripotassium Phosphate. Vitamin E (mixed tocopherols) Added to Preserve Freshness.",
    "Enriched flour (wheat flour, niacin, reduced iron, thiamine mononitrate, riboflavin, folic acid), sugar, palm oil. May contain milk, soy.",
]
STRANGE = ["nueces", "cacahuetes", "Molke", "crevettes", "noci", "burro", "latte", "salad", "mil", "eanut", "almo", "mi1k", "nueces®", "*nata*", "«lait»", "молоко",
           "牛乳", "nueces-nata", "nu-\neces", "qzx", "호밀빵가루셋트", "낙화생유", "설탕", "?", "not", "or without", "unverified", "✗"]


@pytest.mark.parametrize("label", LABELS)
def test_a_strange_word_anywhere_leaves_nothing_not_detected(label):
    before = verdict(ALL, label)
    assert before.ingredient_status == "complete" and NOT_DETECTED in before.levels.values()
    left = []
    for at in [0, *(m.end() for m in re.finditer(r"[\s(,.:]+|(?=[),.])|$", label))]:
        for word in STRANGE:
            text = f"{label[:at]} {word} {label[at:]}"
            left += [(text, c) for c, x in verdict(ALL, text).levels.items() if x == NOT_DETECTED]
    assert not left, (len(left), left[:5])


@pytest.mark.parametrize("label", LABELS)
def test_the_gate_only_lowers_not_detected(label, monkeypatch):
    """관문이 있든 없든 '함유'와 '혼입 가능'은 같다."""
    texts = [label, f"{label} nueces", f"nueces, {label}"]
    gated = [verdict(ALL, t).levels for t in texts]
    monkeypatch.setattr(al, "review", lambda text, statement=False: label_gate.Review((), (), False, frozenset(), False, 1))
    for text, seen in zip(texts, gated):
        for code, open_level in verdict(ALL, text).levels.items():
            assert seen[code] == open_level or (seen[code] == UNKNOWN and open_level == NOT_DETECTED), (text, code)


def test_known_words_hide_no_allergen():
    """아는 말 가운데 알레르기 사전의 이름이 있으면 그 이름은 반드시 잡힌다. 외국어·완제품 이름은 목록에 없다."""
    names = {n.lower() for _, n in _dictionary() if n.isascii() and n.isalpha()}
    known = {" ".join(name) for name in label_gate._NAMES} | set(kw.QUALITY.replace("*", "").split())
    for word in known & names:
        assert al._codes(word), word
    for word in ("latte mix salad pizza burrito granola cookie bread nata nueces lait leche noci burro molke poisson yema mariscos sesamo "
                 "camarones avellanas huitres moules sahne").split():
        assert word not in known, word


# --- 1. 모르는 외국어·기호 ------------------------------------------------------
@pytest.mark.parametrize("codes,text", [
    ("milk tree_nut hazelnut", "Natural cocoa, caramel, vanilla, cinnamon, nata, avellanas, nueces, sal"),
    ("shellfish shrimp", "Water, sugar, salt, oil, mariscos, camarones, almejas, mejillones"),
    ("fish shellfish shrimp", "Water, sugar, salt, oil, poisson, crevette, huitres, moules"),
    ("milk fish shellfish shrimp", "Cocoa, vanilla, caramel, cinnamon, Sahne, Molke, Fisch, Garnelen"),
    ("sesame milk egg", "Water, sugar, salt, oil, sesamo, nata, lactosa, yema"),
    ("milk tree_nut", "Cocoa, vanilla, caramel, sugar, latte, burro, noci, sale"), ("milk tree_nut", "Arroz®, nueces®, sal®, nata®")])
def test_1_foreign_words(codes, text):
    assert NOT_DETECTED not in verdict(codes.split(), text).levels.values()


# --- 2. 부정·의문 ---------------------------------------------------------------
@pytest.mark.parametrize("code,text", [
    *[("peanut", t) for t in (
        "Non-peanut-free facility.", "May be peanut-free.", "Is this peanut-free?", "Peanut-free? Maybe", "Peanut-free? Unlikely.", "Peanut-free: Unverified",
        "Peanut-free: TBD", "Peanut-free status unverified.", "Previously peanut-free.", "Peanut-free: Nope", "Contains no 100% peanut-free ingredients.",
        "Unverified whether it\ndoes not contain milk, eggs, or peanuts.", "Check if it\ndoes not contain milk, eggs, or peanuts.")],
    *[("milk", t) for t in (
        "Non-dairy-free product.", "Might be dairy-free.", "Milk-free: Unknown", "Milk-free: X", "Milk-free: ✗", "Dairy-free: 0", "Dairy-free / no",
        "Ingredients with/without milk.", "Made with and without milk.", "This product may be\nfree of milk, eggs, and soy.")],
    ("wheat", "Non-gluten-free oats."), ("tree_nut", "Could be nut-free.")])
def test_2_unclear_claims(code, text):
    assert level(code, f"Oats, sugar. {text}") != NOT_DETECTED


@pytest.mark.parametrize("text", ["Dairy-free.", "Contains no milk.", "Does not contain milk, eggs, or peanuts."])
def test_2_whole_sentence_claims_are_erased(text):
    assert level("milk", f"Oats, sugar. {text}") == NOT_DETECTED


# --- 3. 식물성 대체품(낮음 8번 포함) ------------------------------------------------
@pytest.mark.parametrize("name", ["vegan cheese", "dairy-free butter", "plant-based milk"])
def test_8_substitutes_without_their_ingredients(name):
    assert set(verdict(["milk", "cashew", "soy", "coconut", "almond"], f"Oats, sugar, {name}, salt").levels.values()) == {UNKNOWN}
    listed = verdict(["cashew", "peanut", "milk"], f"Oats, sugar, {name} (water, cashews, garlic, salt)").levels
    assert listed == {"cashew": CONTAINS, "peanut": NOT_DETECTED, "milk": UNKNOWN}


# --- 4. 잘린 글, 제품 이름 ---------------------------------------------------------
@pytest.mark.parametrize("text", [
    *[f"Oats, sugar. {t}" for t in ("Contains less than 2%", "Contains 2% or less of the following", "May contain one or more of the following",
                                    "Made in a facility that also processes", "Full list on package.", "Ingredients may change without notice.", "Allergy information")],
    "Oats, sugar, such as", "Oats, sugar, e.g.", "Oats, sugar (salt, etc.)", "Oats, sugar [truncated]", "Oats, sugar, organic", "Baking Mix", "Gluten-free cookies, sugar, salt"])
def test_4_cut_off_text(text):
    assert set(verdict(["milk", "peanut"], text).levels.values()) == {UNKNOWN}


@pytest.mark.parametrize("text", ["Chai Tea Latte", "Iced Coffee Drink", "Instant Coffee Mix", "Cocoa Beverage", "Chocolate Syrup", "Whole Grain Cereal", "Potato Salad"])
def test_4_a_name_copied_from_the_title(text):
    assert level("peanut", text, name=f"Brand X {text} 16 oz") == level("peanut", text) == UNKNOWN


# --- 5. 붙임표 ------------------------------------------------------------------
@pytest.mark.parametrize("code,name", [
    *[("wheat", n) for n in ("stone-ground-fl-\nour", "all-purpose-fl-\nour", "organic-all-purpose-fl-\nour", "enriched-fl-\nour", "unbleached-en-\nriched-fl-\nour",
                             "organic-se-\nmolina", "organic-sp-\nelt", "stone-ground-fl\u200bour", "bread -crumbs", "enriched macaroni product")],
    *[("fish", n) for n in ("wild-caught-co-\nd", "pacific-co-\nd")], *[("egg", n) for n in ("cage-free-yo-\nlk", "dried-yo-\nlk", "pasteurized-al-\nbumen", "simplesse", "bearnaise")],
    *[("soy", n) for n in ("non-gmo-to-\nfu", "organic-to-\nfu")], *[("sesame", n) for n in ("roasted-ta-\nhini", "organic-ta-\nhini")], ("almond", "al -mond"),
    *[("milk", n) for n in ("grass-fed-gh-\nee", "smoked-pa-\nrmesan", "white -chocolate", "half -and-half", "crème", "crème brûlée", "comté", "tres leches", "emmentaler",
                            'm<span class="x">i</span>lk', '<b class="a">mi</b><b class="a">lk</b>')]])
def test_names_behind_hyphens_tags_and_accents(code, name):
    assert level(code, f"Sugar, {name}, salt") == CONTAINS


@pytest.mark.parametrize("name", ["&#x202e;klim&#x202c;", "&#8238;klim&#8236;", "m\u2071lk"])
def test_hidden_characters_are_unknown(name):
    assert level("milk", f"Sugar, {name}, salt") == UNKNOWN


def test_a_line_end_hyphen_is_not_a_plain_hyphen():
    assert level("wheat", "Oats, all-purpose oil-\nflour") == CONTAINS
    assert level("milk", "Oat-\nmilk, sugar") == NOT_DETECTED and level("shellfish", "Oats, suri-\nmi") == UNKNOWN
    for word in ("gluco-\nsamine", "chito-\nsan", "sea-\nfood"):
        assert level("shellfish", f"Oats, sugar, {word}") != NOT_DETECTED
    assert set(verdict(["tree_nut", "pine_nut", "walnut"], "Oats, sugar, pes-\nto").levels.values()) <= {CONTAINS, UNKNOWN}


# --- 5~7. 속 성분을 밝히지 않는 말, 표시 ----------------------------------------------
@pytest.mark.parametrize("text", [
    *[f"Oats, sugar, {t}" for t in (
        "natural fla-\nvor", "spi-\nces", "natural flavo\u200br", "food coloring", "food colors", "certified colors", "synthetic colors", "U.S. certified color",
        "vegetable juice for color", "fruit juice for color", "contains color", "seasoning", "seasonings", "mixed herbs", "natural extracts", "oleoresins")],
    "No artificial colors or preservatives, oats, sugar, spices, natural flavors", "Oats, sugar. Contains no artificial flavors, colors, or preservatives, spices."])
def test_5_undisclosed_words(text):
    assert set(verdict(["mustard", "celery", "coconut", "shellfish"], text).levels.values()) == {UNKNOWN}


def test_7_statements():
    for text in ("Oats, sugar. May contain peanuts, also contains milk.", "Oats, sugar. Made on shared equipment with peanuts, also contains milk."):
        assert level("milk", text) == CONTAINS and level("peanut", text) == MAY_CONTAIN
    assert level("milk", "Oats, sugar, almonds", allergen_notice_raw="Contains: Tree Nuts and Peanuts") == UNKNOWN  # 성분표에 땅콩이 없다
    assert level("milk", "Almonds, peanuts, salt", allergen_notice_raw="Contains: Tree Nuts and Peanuts") == NOT_DETECTED


# --- 오탐 4종 --------------------------------------------------------------------
@pytest.mark.parametrize("code,text,name", [
    ("wheat", "Tomatoes, water, salt", "Barilla Marinara Pasta Sauce"), ("egg", "Tomatoes, water, salt", "Classico Tomato & Basil Pasta Sauce"),
    ("wheat", "Peanut flour, salt", "Peanut Powder"), ("wheat", "Walnut flour, hazelnut flour, salt", "Nut Flour"),
    ("sesame", "Tomatoes, onions, salt", "Fresh 'til Opened Salsa"), ("egg", "Cane sugar, cocoa butter, fleur de sel", "Dark Bar"),
    ("egg", "U.S.D.A. organic apples, water", "Apple Sauce")])
def test_false_alarms_from_the_review(code, text, name):
    assert level(code, text, name=name) == NOT_DETECTED


@pytest.mark.parametrize("code,name", [
    ("milk", "pepper jack"), ("milk", "monterey jack"), ("milk", "swiss"), ("milk", "reggiano"), ("milk", "creamy tomato"), ("milk", "coated raisins"),
    ("milk", "scalloped potatoes"), ("milk", "truffles"), ("milk", "italian blend"), ("wheat", "sourdough"), ("wheat", "bran"), ("wheat", "raisin bran"),
    ("wheat", "corn flakes"), ("wheat", "fried onions"), ("wheat", "meal"), ("wheat", "apple tart"), ("wheat", "grain"), ("soy", "fried rice"),
    ("mustard", "baked beans"), ("fish", "sushi"), ("sesame", "seeds"), ("sesame", "mixed seeds"), ("soy", "hydrolyzed plant protein"), ("milk", "solids"),
    *[("fish", n) for n in ("marine collagen", "marine oil", "omega 3 oil", "collagen", "docosahexaenoic acid")], ("wheat", "beer"),
    *[("soy", n) for n in ("fermented black beans", "fermented bean paste", "bean paste", "bean flour", "bean sprouts", "hydrolyzed vegetable protein")],
    ("wheat", "hydrolyzed vegetable protein"), ("wheat", "fermented bean paste"), ("tree_nut", "shea butter"), ("tree_nut", "lychee"), ("tree_nut", "ginkgo")])
def test_plain_words_that_together_name_a_made_food_are_not_known(code, name):
    """낱말은 흔해도 이어지면 치즈나 완제품이 되는 이름. 여기 걸리면 목록에서 그 앞말을 뺀다."""
    assert level(code, f"Sugar, {name}, salt") != NOT_DETECTED


@pytest.mark.parametrize("oil", ["vegetable oil", "Vegetable Oils", "partially hydrogenated vegetable oil", "vegetable shortening", "vegetable fat", "oil",
                                 "shortening (vegetable oil)"])
def test_oil_without_its_source_hides_plant_allergens(oil):
    levels = verdict(["soy", "peanut", "sesame", "tree_nut", "almond", "corn", "milk", "egg"], f"Sugar, {oil}, salt").levels
    assert [levels.pop(c) for c in ("milk", "egg")] == [NOT_DETECTED] * 2 and set(levels.values()) == {UNKNOWN}


@pytest.mark.parametrize("oil", ["vegetable oil (palm oil)", "vegetable oils (canola, sunflower)", "palm fruit oil", "cottonseed oil", "sunflower seed oil", "palm shortening"])
def test_oil_with_its_source_is_read(oil):
    assert set(verdict(["soy", "peanut", "sesame", "tree_nut"], f"Sugar, {oil}, salt").levels.values()) == {NOT_DETECTED}


@pytest.mark.parametrize("oil", ["seed oil", "kernel oil", "pine kernel oil"])
def test_oil_of_an_unnamed_part_is_unknown(oil):
    assert set(verdict(["soy", "peanut", "sesame", "tree_nut", "milk"], f"Sugar, {oil}, salt").levels.values()) == {UNKNOWN}


def test_animal_names_are_known_only_next_to_milk():
    assert level("milk", "Rice\u2003milk powder (cow), sugar") != NOT_DETECTED
    assert level("milk", "Rice milk powder (goat), sugar") != NOT_DETECTED
    assert level("egg", "Romano cheese (cow's milk, salt, enzymes), sugar") == NOT_DETECTED


def test_claims_after_the_list_do_not_hide_a_cut_off_name():
    assert level("milk", "Oats, sugar, vitamin A, salt. Vegan. Non-GMO.") == NOT_DETECTED
    assert level("milk", "Oats, sugar, vegan") == UNKNOWN


# --- 상품명의 '~-free' (2026-12-28 결정) --------------------------------------------
def test_title_free_claim_is_no_evidence_either_way():
    name = "Dairy-Free Dark Bar"
    assert level("milk", "Cane sugar, cocoa butter", name=name) == NOT_DETECTED       # 성분표가 정한다
    assert level("milk", "Cane sugar, milk", name=name) == CONTAINS
    assert level("milk", name=name) == level("milk", "Cane sugar, nueces", name=name) == UNKNOWN


@pytest.mark.parametrize("name", ["Not Dairy-Free Bar", "Non-dairy-free Bar", "Dairy-free? Bar", "Dairy-Free: No", "May be Dairy-Free", "Isn't Dairy-Free",
                                  "Dairy-Free Cheese", "Dairy-Free Butter Milk Spread"])
def test_title_with_doubt_or_the_same_allergen_is_unknown(name):
    assert level("milk", "Water, coconut oil, salt", name=name) == UNKNOWN


def test_gluten_free_title_is_not_read_as_wheat_free():
    assert level("wheat", "Wheat starch, sugar", name="Gluten-Free Bar") == CONTAINS
    assert level("wheat", name="Gluten-Free Bar") == UNKNOWN
    assert level("wheat", "Rice flour, water", name="Gluten-Free Penne Pasta") == UNKNOWN
