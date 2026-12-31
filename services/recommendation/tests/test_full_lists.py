"""괄호가 전체 목록인지, 9종 밖의 원료, 빠진 자리, 상품명의 경고. 번호는 보고/security_reco_재검사.md '4차 검사' 의 문제 번호다."""
import itertools
import random

import pytest

from services.recommendation import allergens as al, known_words as kw, label_gate
from services.recommendation.allergens import CONTAINS, NOT_DETECTED, UNKNOWN
from services.recommendation.api import recommend, supported_allergens
from services.recommendation.label_gate import review
from services.recommendation.tests.test_allergen_safety import level, verdict
from services.recommendation.tests.test_api import row
from services.recommendation.tests.test_ingredient_names import ALL, FIRST, OILS, OTHER, safe

PLAIN = "Oats, sugar, salt"


# --- 1. 괄호는 전체 목록이라는 근거가 있을 때만 인정한다 ------------------------------------
@pytest.mark.parametrize("codes,texts", [
    (OILS, ["vegetable oil (made with canola oil)", "vegetable oil (refined with palm oil)", "vegetable oil (refined with canola oil)", "vegetable shortening (hydrogenated with palm oil)",
            "vegetable oil (TBHQ, with canola oil)", "vegetable oil (citric acid, including sunflower oil)", "vegetable oil (organic, with canola oil)",
            "vegetable oil (contains canola oil)", "vegetable oil (contains 2% or less of canola oil)", "vegetable oil (canola oil, garlic)", "vegetable oil (canola oil used)"]),
    ("soy wheat milk celery fish", ["chicken broth (made with chicken)", "chicken broth (cooked with chicken)", "chicken broth (salt, with chicken)", "chicken broth (chicken)",
                                    "sauce (cooked with tomatoes)", "sauce (tomato paste (tomatoes), salt)", "sauce (tomatoes, garlic (with onion))"]),
    ("cashew almond soy", ["vegan cheese (made with coconut oil)", "vegan cheese (salt, with coconut oil)", "vegan butter (made with palm oil)", "dairy-free butter (salted with palm oil)",
                           "vegan cheese (coconut oil)", "vegan cheese (coconut, coconut oil, water)"]),
    ("soy wheat milk", ["chocolate (made with cocoa, sugar)", "chocolate (sugar, with cocoa)"]),
    (OTHER, ["spices (salt, including garlic)", "spices (garlic, with onion)", "spices (garlic, salt)"]),
    ("peach mango celery tomato", ["fruit (dried with apple)", "vegetable (water, with carrot)", "vegetables (carrot)"]),
    ("wheat milk soy egg", ["enriched bread (niacin, iron, corn starch)", "enriched penne (iron, niacin, modified food starch)", "enriched bread (niacin, iron, pea protein)",
                            "enriched bread (sugar, honey, corn starch)"]),
    ("beef pork", ["marshmallow (sugar)"])])
def test_1_a_partial_bracket_is_not_a_list(codes, texts):
    assert not [(text, found) for text in texts if (found := safe(codes, f"{FIRST}{text}, salt"))]


# 괄호의 주인: (배제하면 안 되는 코드, 전체 목록으로 인정되는 속 성분)
OWNERS = {
    "vegetable oil": (OILS, "canola oil", "sunflower oil", "safflower oil"), "vegetable shortening": (OILS, "canola oil", "cottonseed oil", "safflower oil"),
    "chicken broth": ("soy wheat milk fish", "chicken", "carrots", "onions"), "sauce": ("soy wheat milk fish", "tomatoes", "garlic", "basil"),
    "bread": ("soy milk egg", "wheat flour", "sugar", "yeast"), "chocolate": ("soy milk", "sugar", "cocoa", "vanilla"),
    "vegan cheese": ("cashew almond soy", "coconut oil", "potatoes", "garlic"), "plant-based butter": ("cashew almond soy", "canola oil", "carrots", "sunflower oil"),
    "spices": (OTHER, "garlic", "onion", "paprika"), "seasoning": (OTHER, "garlic", "onion", "paprika"), "vegetables": (OTHER.replace("celery", "tomato"), "carrots", "onions", "peas")}
WORDS = [*kw.PARTIAL.split(), "made with", "made from", "cooked with", "refined with", "contains 2% or less of", "(with", "salt, including"]
PLACES = ["{w} {a}, {b}, {c}", "{a}, {w} {b}, {c}", "{a} {w} {b}, {c}", "{a}, {b}, {w} {c}", "{a}, {b} {w} {c}", "{a}, {b}, {c} {w}", "{a}, {b}, {c} ({w} salt)",
          "salt, {w} {a}, {b}, {c}", "{a} ({w} {b}), {c}", "{a}; {w} {b}, {c}", "{a}\n{w} {b}, {c}", "{a}, {b}. {w} {c}"]


@pytest.mark.parametrize("owner", OWNERS)
def test_1_no_linking_word_anywhere_in_a_bracket(owner):
    codes, a, b, c = OWNERS[owner]
    assert safe(codes, f"{FIRST}{owner} ({a}, {b}, {c}), salt") == codes.split()
    wrong = []
    for word, place in itertools.product(WORDS, PLACES):
        if word.startswith("contains 2%") and place != PLACES[0]:
            continue  # '…, contains 2% or less of vanilla' 는 전체 목록의 끝부분이다
        inside = place.format(w=word, a=a, b=b, c=c)
        inside += ")" * (inside.count("(") - inside.count(")"))
        for text in (inside, inside.upper()):
            if found := safe(codes, f"{FIRST}{owner} ({text}), salt"):
                wrong.append((text, found))
    assert not wrong, (len(wrong), wrong[:8])


@pytest.mark.parametrize("codes,text", [
    (OILS, "vegetable oil (canola oil)"), (OILS, "vegetable oil (canola, sunflower)"), (OILS, "vegetable oil (contains one or more of the following: canola oil, palm oil)"),
    (OILS, "vegetable oil (palm)"), ("milk soy", "chocolate chips (sugar, cocoa butter, contains 2% or less of: vanilla)"), ("milk egg", "tortillas (corn flour, canola oil, water, salt)"),
    ("milk soy", "coating (chocolate (sugar, cocoa, vanilla))"), (OTHER, "spices (garlic, paprika)"), ("milk egg", "Vitamin E (mixed tocopherols) Added to Preserve Freshness"),
    ("milk egg", "sodium benzoate (to protect quality), cellulose (added to prevent caking), cocoa processed with alkali, canola oil (expeller pressed)")])
def test_1_full_lists_still_pass(codes, text):
    assert safe(codes, f"{FIRST}{text}, salt") == codes.split()


# --- 2. 9종 밖은 원료가 이름에 드러나거나 확인한 것만 -----------------------------------------
@pytest.mark.parametrize("codes,names", [
    ("pork", ["pepsin", "lard"]), ("beef lamb", ["rennet", "rennin", "calf rennet"]), ("beef pork lamb", ["enzymes", "cheese enzymes", "lipase"]), ("beef pork", ["gelatin", "collagen", "glycerin", "stearic acid"]),
    ("corn", ["grit", "grits", "dextrin", "glucose syrup", "glucose syrup solids", "confectioner's sugar", "confectioners sugar", "powdered sugar", "organic powdered cane sugar", "dextrose", "glucose",
              "maltodextrin", "modified food starch", "baking powder", "caramel color", "distilled vinegar", "citric acid", "xanthan gum", "alcohol", "vodka"]),
    ("tomato", ["lycopene"]), ("apple", ["pectin", "vinegar"]), ("beef pork corn coconut", ["mono- and diglycerides", "polysorbate 80", "vitamin D3"])])
def test_2_a_hidden_source_is_unknown(codes, names):
    assert not [(name, found) for name in names if (found := safe(codes, f"Oats, salt, {name}, water"))]


@pytest.mark.parametrize("codes,text", [
    ("beef pork lamb corn mustard celery apple banana", "Oats, sugar, salt, water, carrots, brown sugar, baking soda, niacin, reduced iron, thiamine mononitrate, riboflavin, folic acid"),
    ("corn", "Oats, tapioca maltodextrin, potato starch, cane sugar, rice syrup, pepsin, rennet"), ("beef pork lamb", "Oats, microbial enzymes, vegetarian rennet, vegetable glycerin, starch"),
    ("beef pork lamb chicken corn coconut", "Oats, potassium sorbate, sorbic acid, acesulfame potassium, sucralose"), ("beef pork lamb chicken coconut", "Oats, aspartame, neotame"),
    ("mustard celery banana tomato", "Oats, pepsin, enzymes, starch, glucose syrup, mono- and diglycerides, pectin"), ("apple", "Oats, citrus pectin, distilled vinegar")])
def test_2_unrelated_codes_stay(codes, text):
    assert safe(codes, text) == codes.split()


def test_2_an_unconfirmed_additive_hides_every_common_source():
    assert label_gate._origins(("newname",), "ADDITIVE") == label_gate._origins(("newname",), "SUGAR") == set(kw.UNCONFIRMED.split())
    unused = [name for name in label_gate._ORIGINS if tuple(name.split("_")) not in label_gate._NAMES and not name.startswith("-")]
    assert not unused and not {code for codes in kw.ORIGINS for code in codes.split()} - set(al.ALLERGENS)


# --- 3. 야자 ---------------------------------------------------------------------
@pytest.mark.parametrize("name", ["palm kernel oil", "palm kernel", "palm", "organic palm", "vegetable oil (palm kernel oil)", "vegetable oil (palm kernel, canola)", "fractionated palm kernel oil"])
def test_palm_kernel_is_unknown(name):
    assert level("tree_nut", f"{FIRST}{name}, salt") == UNKNOWN and level("almond", f"{FIRST}{name}, salt") == NOT_DETECTED


@pytest.mark.parametrize("name", ["palm oil", "palm fruit oil", "palm olein", "palm sugar", "vegetable oil (palm, canola)"])
def test_palm_oil_is_read(name):
    assert level("tree_nut", f"{FIRST}{name}, salt") == NOT_DETECTED


# --- 4(보고서 3번). 빠진 자리 -----------------------------------------------------------
@pytest.mark.parametrize("text", [
    *[f"Oats, sugar, {word}{end}" for end in (", salt", ".") for word in (
        "all-purpose", "low-moisture part-skim", "part-skim", "cage-free", "wild-caught", "farm-raised", "mechanically separated", "with rib meat", "expeller-pressed", "high-oleic",
        "cold-pressed", "processed with alkali", "added to preserve freshness", "from concentrate", "raised without antibiotics", "long grain", "grass-fed")],
    "Oats, sugar, , salt", ", Oats, sugar, salt", "Oats, sugar, .", "Oats, sugar, salt (), water", "Oats, sugar, salt [], water", "Oats, sugar, salt ( ), water", "Oats, sugar,\n, salt",
    "Oats, sugar, *, salt", "Oats, sugar, <b></b>, salt", "Oats, sugar, ®, salt", "Oats, sugar, \u200b, salt", "Oats; ; salt", "Oats • • salt", "Oats (, sugar), salt", "Oats (sugar, ), salt",
    "Oats, sugar, (), salt", "Oats, sugar, salt. , water"])
def test_3_an_empty_slot_is_a_missing_name(text):
    found = verdict(ALL, text)
    assert found.ingredient_status == "partial" and NOT_DETECTED not in found.levels.values()


def test_3_empty_slots_elsewhere():
    assert not safe("milk wheat egg", PLAIN, cross_contact_raw="May contain peanuts ().")
    assert not safe("milk", None, ingredients=["Oats", "", "salt"])
    for text in ("• Oats\n• sugar\n• salt", "Oats,\nsugar,\nsalt.", "Oats • sugar • salt", "Oats (may contain peanuts), sugar", "Oats, sugar, contains 2% or less of: salt",
                 "Oats, sugar, salt. Contains: Oats.", "Oats, all-purpose potato flour, sugar"):
        assert level("milk", text) == NOT_DETECTED, text


# --- 5(보고서 4번). 약해진 경고와 상충 -----------------------------------------------------
@pytest.mark.parametrize("code,names", [
    ("egg", ["Dairy-Free Mayonnaise", "Non-Dairy Mayonnaise", "Dairy-Free Egg Noodles", "Milk-Free Egg Pasta"]), ("chicken", ["Dairy-Free Chicken Soup"]), ("beef", ["Dairy-Free Beef Broth", "Egg-Free Beef Jerky"]),
    ("salmon", ["Dairy-Free Salmon Chowder"]), ("tuna", ["Dairy-Free Tuna Salad"]), ("fish", ["Dairy-Free Tuna Salad", "Egg-Free Tuna Salad", "Dairy-Free Salmon Chowder"]), ("shellfish", ["Dairy-Free Crab Cakes"]),
    ("pork", ["Dairy-Free Bacon Bits", "Dairy-Free Ham Sandwich"]),
    ("milk", ["Egg-Free Milk Chocolate", "Egg-Free Cheddar Cheese", "Egg-Free Butter Cookies", "Egg-Free Cream Cheese", "Eggless Butter Cake", "Eggless Cheese Crackers"]),
    ("wheat", ["Gluten-Free Wheat Starch", "Caputo Fioreglut Gluten-Free Wheat Flour", "Gluten-Free Wheat Bread", "Gluten-Free Wheat Beer", "Gluten-Free Durum Wheat Pasta", "Gluten-Free Durum Pasta"])])
def test_4_a_free_claim_denies_only_its_own_group(code, names):
    for name in names:
        assert level(code, name=name) == CONTAINS, name
        found = verdict([code, "banana"], PLAIN, name=name)  # 이름에는 있는데 성분표에 없다
        assert found.levels == {code: CONTAINS, "banana": UNKNOWN} and found.ingredient_status == "partial", name


def test_4_claims_that_still_hide_their_group():
    for code, name in [("milk", "Dairy-Free Cheese"), ("egg", "Egg-Free Mayonnaise"), ("milk", "Vegan Butter"), ("chicken", "Vegan Chicken"), ("wheat", "Gluten-Free Penne Pasta"),
                       ("wheat", "Gluten-Free Wheat-Free Cookies"), ("wheat", "Gluten-Free Flour")]:
        assert level(code, name=name) == UNKNOWN and level(code, PLAIN, name=name) != CONTAINS, name
    assert level("wheat", "Buckwheat flour, water", name="Gluten-Free Buckwheat Noodles") != CONTAINS
    assert level("milk", "Oats, egg-free butter, salt") == CONTAINS and level("egg", "Oats, egg-free mayonnaise, salt") == UNKNOWN
    assert verdict(["milk", "egg"], "Milk, salt", name="Vegan Butter").levels == {"milk": CONTAINS, "egg": UNKNOWN}  # 상품명과 성분표가 어긋난다
    assert level("egg", "Wheat starch, sugar", name="Gluten-Free Flour") == NOT_DETECTED


# --- 6(보고서 5번). 깊은 괄호와 예외 -------------------------------------------------------
@pytest.mark.parametrize("text", ["oil(" * 995 + "canola", "mix(" * 995 + "oats", "jam(" * 995 + "sugar", ("oil(" * 800 + "canola" + ")" * 800)[:3999], "(" * 3999, "oats " + "(" * 9 + "salt" + ")" * 9], ids=range(6))
def test_5_deep_brackets(text):
    found = recommend("Snack", "food", text, ingredient_status="complete", evidence_status="reported", allergies=["milk"], candidates=[row(1, "Oat Snack", text)])
    assert found["viewed"]["results"][0]["evidence"] == UNKNOWN and not found["items"]
    assert level("milk", "Oats (salt (sugar (water))), rice") == NOT_DETECTED


def test_5_no_input_raises():
    pieces = ["oats", "milk", "(", ")", "[", "}", ",", ".", ":", ";", "\n", "|", "&#", "9" * 5000, "&#x202e;", ";", "\ud800", "\ue000", "\ue001", "\x00", "%", "2% or less of", "contains", "may contain",
              "no", "-", "-\n", "¬", "¹", "*", "dairy-free", "vegan", "<b", ">", "땅콩", "é", "oil", "vegetable oil (", "with", "made", "and", "/", "•", "", " ", "🥜", "ﬁ", "`", "%s", "\\"]
    pick = random.Random(4).choices
    allergies = supported_allergens()
    for size in (1, 2, 3, 5, 9, 25) * 25:
        text, other, name = ("".join(pick(pieces, k=size)) for _ in range(3))
        recommend(name, "food", text, [other, name], "complete", other, text, "reported", [name], allergies, candidates=[row(1, f"Snack {name}", text, allergen_notice_raw=other), row(2, f"Snack {name}", PLAIN)])
    assert verdict("milk", "Oats, &#" + "9" * 5000 + ";").ingredient_status == "partial"


def test_a_private_character_does_not_fill_a_slot():
    for char in ("\ue000", "\ue001"):
        assert level("milk", f"Oats, {char}, salt") == UNKNOWN


def test_names_added_from_collected_labels():
    assert safe("milk mustard celery", "Oats, bay leaves, tomato flakes, salt") == ["milk", "mustard", "celery"] and level("tomato", "Oats, tomato flakes") == CONTAINS
    assert not safe(" ".join(ALL), "Oats, leaves, salt")


# --- 7(보고서 6번) ----------------------------------------------------------------
def test_6_dairy_grown_cultures_and_footnotes():
    for name in ("starter culture", "starter cultures", "lactic acid culture", "nisin", "nisin preparation", "diacetyl"):
        assert level("milk", f"Oats, {name}, salt") == UNKNOWN, name
    assert level("milk", "Oats, diacetyl tartaric acid esters, bacterial culture, salt") == NOT_DETECTED
    for code, claim in itertools.product(("milk", "peanut"), ("{}-Free*", "{}-Free†", "{}-Free¹", "{}-Free<sup>1</sup>", "{}-Free1", "{}-Free &dagger;", "{}-Free‡", "{}-Free #")):
        name = claim.format("Dairy" if code == "milk" else "Peanut")
        assert level(code, PLAIN, name=f"{name} Oat Cookies") == UNKNOWN, name
    assert level("milk", PLAIN, name="Dairy-Free Oat Bar 12 oz") == NOT_DETECTED


def test_every_blocked_input_stays_out_of_the_items():
    texts = ["vegetable oil (made with canola oil)", "chicken broth (made with chicken)", "enriched bread (niacin, iron, corn starch)", "vegan cheese (made with coconut oil)", "all-purpose", "part-skim", ""]
    found = recommend("Oat Snack", "food", allergies=["soybean", "wheat", "milk"], candidates=[row(i, f"Oat Snack {i}", f"Oats, {text}, salt") for i, text in enumerate(texts)])
    assert not found["items"] and review("oats, salt").complete
