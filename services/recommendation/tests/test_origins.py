"""이름과 꾸미는 말이 뜻보다 넓게 배제하지 않는지, 라벨에 안 적히는 원료. 번호는 보고/security_reco_재검사.md '5차 검사' 의 문제 번호고, 맨 아래 round6 은 '6차 검사' 의 것이다."""
import itertools
import re

import pytest

from services.recommendation import allergens as al, known_words as kw, label_gate, substitutes
from services.recommendation.allergens import CONTAINS, NOT_DETECTED, UNKNOWN
from services.recommendation.api import recommend
from services.recommendation.label_gate import review
from services.recommendation.tests.test_allergen_safety import level, verdict
from services.recommendation.tests.test_api import row
from services.recommendation.tests.test_ingredient_names import ALL, FIRST, OILS, safe

MEAT = "beef pork lamb chicken"
OUTSIDE = sorted(set(al.ALLERGENS) - al.MAJOR)  # FDA 9종 밖


# --- 1. '~-free' 는 그것 하나만 배제한다 ------------------------------------------------
@pytest.mark.parametrize("word", ["dairy-free", "milk-free", "non-dairy", "nondairy", "egg-free", "eggless", "kosher", "gluten-free", "organic", "non-GMO", "vegetarian", "microbial"])
def test_1_only_vegan_rules_out_animals(word):
    for name in ("collagen", "gelatin", "glycerin", "mono- and diglycerides", "vitamin D3", "stearic acid", "polysorbate 80", "natural flavor"):
        assert not safe(MEAT, f"{FIRST}{word} {name}, salt"), name
    if word not in ("vegetarian", "microbial"):  # 효소에 붙으면 동물에서 온 것이 아니라는 말이다
        assert not safe("beef lamb", f"{FIRST}{word} enzymes, salt") and not safe("beef lamb", f"{FIRST}{word} rennet, salt") and not safe("pork", f"{FIRST}{word} pepsin, salt")


def test_1_reported_inputs():
    for text in ("Coconut milk powder, dairy-free collagen, salt", "Oats, non-dairy collagen, salt", "Oats, sugar, dairy-free cheese enzymes, salt", "Oats, vegan collagen, salt",
                 "Oats, plant-based collagen, salt", "Oats, sugar, dairy-free gelatin (apple, pear), salt", "Oats, halal gelatin, salt"):
        assert not safe("beef pork lamb", text), text
    for word in ("vegan", "plant-based"):
        assert safe(MEAT, f"{FIRST}{word} glycerin, {word} enzymes, {word} vitamin D3, salt") == MEAT.split()
        assert not safe("corn coconut", f"{FIRST}{word} glycerin, salt")
    assert safe("beef lamb", f"{FIRST}vegetarian enzymes, microbial rennet, salt") == ["beef", "lamb"]
    assert level("soy", "Oats, sugar. Non-dairy.") == NOT_DETECTED  # 따로 적은 문장


def _hidden(text):
    found = review(f"oats, {text}, salt")
    return found.by_default if found.complete and not found.undisclosed else None


def test_1_no_modifier_loosens_a_name():
    """꾸미는 말을 붙여서 줄어드는 것은 아래 네 가지뿐이다."""
    one_each = {(label_gate._HIDDEN[name], group, name[-1] in label_gate._ENZYME): " ".join(name) for name, group in label_gate._NAMES.items() if label_gate._HIDDEN[name]}
    names = [*one_each.values(), "vinegar", "pectin", "vanilla", "cheese", "whey", "collagen", "gelatin", "monoglycerides", "glycerin", "vitamin d3", "rennet", "pepsin", "lipase"]
    words = [*(w for part in (kw.QUALITY, kw.SUBSTITUTE, kw.NOT_ANIMAL, kw.USE, kw.LABEL) for w in label_gate._words(part)), "dairy-free", "non-dairy", "egg-free", "eggless", "plant-based",
             "non-animal", "gluten-free", "halal", "cage-free", "low-fat", "enzyme modified", "whole grain", "freeze-dried", "hickory smoked", "wild-caught"]
    for name in names:
        plain = _hidden(name)
        for word in words:
            found = _hidden(f"{word} {name}")
            if plain is None or found is None or not (lost := plain - found):
                continue
            enzyme = name.split()[-1].rstrip("s") in label_gate._ENZYME
            assert (word in ("vegan", "plant-based") and lost <= label_gate._ANIMALS or word in ("microbial", "vegetarian", "non-animal") and enzyme
                    or word in ("distilled", "white") and name == "vinegar" and lost == {"apple"} or name.startswith("glycerin") and word == "vegetable"), (word, name, lost)


# --- 2. 라벨에 안 적히는 원료 ----------------------------------------------------------
def test_2_extracts_and_carriers():
    for name in ("vanilla extract", "pure vanilla extract", "natural vanilla extract", "vanilla", "vanilla powder", "lemon extract", "orange extract", "peppermint extract", "spearmint extract", "almond extract",
                 "rosemary extract", "green tea extract", "annatto extract", "annatto", "stevia extract", "apple extract", "honey powder", "lemon juice powder", "powdered lemon juice", "dried vinegar",
                 "molasses granules", "coconut milk powder", "white wine", "tequila", "rice vinegar", "tofu", "sweetened coconut", "coconut (sweetened)", "sugar (powdered)", "iodized salt", "prepared mustard"):
        assert level("corn", f"{FIRST}{name}, salt") == UNKNOWN, name
    for name in ("vanilla beans", "ground vanilla bean", "garlic powder", "tomato powder", "cocoa powder", "beet powder", "onion powder", "milk powder", "yeast extract", "malt extract", "barley malt extract",
                 "lemon juice", "lemon juice concentrate", "honey", "unsweetened coconut", "sea salt", "red 40", "spinach powder", "apple cider vinegar"):
        assert level("corn", f"{FIRST}{name}, salt") == NOT_DETECTED, name
    assert level("corn", f"{FIRST}sweetened cranberries (cranberries, sugar), salt") == UNKNOWN  # 괄호가 있어도 같다(6차 1번)
    assert level("milk", f"{FIRST}vanilla extract, salt") == NOT_DETECTED


def test_2_cheese_and_other_made_foods():
    for name in ("cheese", "cheddar cheese", "whey", "rennet casein", "parmesan", "cheddar cheese (milk, cultures, salt, enzymes)", "cheddar cheese (milk, salt)"):
        assert not safe("beef lamb pork", f"{FIRST}{name}, salt"), name
    for name in ("cheddar cheese (milk, cultures, salt, microbial enzymes)", "butter", "cream", "nonfat dry milk"):
        assert safe("beef lamb pork", f"{FIRST}{name}, salt") == ["beef", "lamb", "pork"], name
    assert not safe("mustard celery corn", f"{FIRST}chili powder, salt") and not safe("mustard", f"{FIRST}wasabi, salt") and not safe("coconut", f"{FIRST}nuts, salt")
    assert level("peach", f"{FIRST}nectarines, salt") == CONTAINS == level("banana", f"{FIRST}plantains, salt")
    assert level("tree_nut", f"{FIRST}ground nuts, salt") == CONTAINS == level("peanut", f"{FIRST}ground nuts, salt")


def _reason(name, group, code):
    """9종 밖의 코드를 '감지 안 됨'으로 내는 까닭. 관문의 함수를 쓰지 않고 표만 보고 따로 정한다."""
    confirmed = {n.strip("*"): codes.split() for codes, names in kw.ORIGINS.items() for n in names.split()}
    plain = {w.strip("*") for w in (kw.NAMES["FOOD"] + kw.NAMES["SPICE"]).split()}
    whole = "_".join(name)
    if whole in confirmed:
        return "confirmed" if code not in confirmed[whole] else None
    if set(name) <= plain | set(kw.PARTS.split()) if group in ("FOOD", "SPICE") else set(name) & plain:
        return "visible"
    ends = [e for i in range(len(name)) if (e := "-" + "_".join(name[i:])) in confirmed]
    return "confirmed" if ends and code not in confirmed[ends[0]] else None


def test_2_every_name_has_a_reason():
    assert set(kw.UNCONFIRMED.split()) == set(OUTSIDE) - {"sulfite"}
    wrong = []
    for name, group in label_gate._NAMES.items():
        if group != "GENERIC":  # 'vegetable' 은 괄호가 없으면 전부 확인 불가다
            levels = verdict(OUTSIDE, f"{FIRST}{' '.join(name)}, salt").levels
            wrong += [(name, code) for code, found in levels.items() if found == NOT_DETECTED and code != "sulfite" and not _reason(name, group, code)]
    assert not wrong, (len(wrong), wrong[:10])
    assert label_gate._origins(("newname",), "FOOD") == set(kw.UNCONFIRMED.split())  # 분류하지 않은 이름은 통과하지 못한다


# --- 3. 상품명 -----------------------------------------------------------------------
def test_3_free_claims_cover_only_their_own_food():
    for name in ("Egg-Free Half and Half", "Eggless Half & Half", "Egg-Free Half n Half"):
        assert level("milk", None, name=name) == CONTAINS and verdict(["milk"], "Oats, sugar, salt", name=name).ingredient_status == "partial"
    assert level("milk", "Oats, egg-free half and half, salt") == CONTAINS
    assert level("milk", None, name="Dairy-Free Half and Half") == UNKNOWN == level("milk", None, name="Vegan Half & Half")
    for grain in ("Semolina Pasta", "Farina", "Bulgur", "Bulghur", "Seitan", "Freekeh"):
        assert level("wheat", None, name=f"Gluten-Free {grain}") == CONTAINS and verdict(["wheat"], "Oats, sugar, salt", name=f"Gluten-Free {grain}").ingredient_status == "partial"
    assert level("wheat", None, name="Gluten-Free Penne Pasta") == UNKNOWN


# --- 4. 공백과 줄바꿈 -----------------------------------------------------------------
SPACED = ["vegetable oil (contains 2% or less of canola oil)", "vegetable oil (2% or less of canola oil)", "vegetable oil (2% of canola oil)", "vegetable oil [less than 2% of canola oil]",
          "chicken broth (contains 2% or less of chicken, carrots)", "vegetable oil (made with canola oil)", "vanilla extract", "powdered sugar", "sugar (powdered)", "dairy-free collagen", "palm kernel oil",
          "marshmallow (sugar, cane sugar)", "cheddar cheese (milk, cultures, salt, enzymes)", "mono- and diglycerides", "egg-free half and half", "peach kernels"]


@pytest.mark.parametrize("name", SPACED)
def test_4_a_space_anywhere_never_loosens(name):
    text = f"{FIRST}{name}, salt"
    before = verdict(ALL, text).levels
    for at in range(len(FIRST), len(FIRST) + len(name) + 1):
        for gap in (" ", "\n", " \n "):
            for spaced in {text[:at] + gap + text[at:], text[:at] + gap + text[at:].lstrip()}:
                assert not [c for c, found in verdict(ALL, spaced).levels.items() if found == NOT_DETECTED != before[c]], spaced


def test_4_reported_inputs():
    assert not safe(OILS, "Oats, sugar, vegetable oil ( contains 2% or less of canola oil), salt") and not safe(OILS, "Oats, sugar, vegetable oil ( 2%\nor less of canola oil), salt")
    assert not safe("soy wheat milk", "Oats, sugar, chicken broth ( contains 2% or less of chicken, carrots), salt")


# --- 5. 같은 원료의 다른 이름 ----------------------------------------------------------
def test_5_two_names_of_one_ingredient_are_not_a_list():
    for codes, owner, pairs in (
            ("beef pork", "marshmallow", ["sugar, cane sugar", "beet sugar, sucrose", "sugar, sugar syrup", "corn syrup, glucose", "dextrose, corn sugar"]),
            ("milk", "caramel", ["sugar, cane sugar", "brown sugar, invert sugar"]), ("milk soy", "chocolate", ["cocoa, cacao", "cocoa butter, cocoa mass", "unsweetened chocolate, cocoa powder"]),
            ("cashew soy", "vegan cheese", ["canola oil, rapeseed oil", "coconut oil, coconut milk", "flaxseed, linseed oil", "chickpeas, garbanzo flour", "tomatoes, cherry tomatoes"]),
            ("soy wheat milk", "sauce", ["apples, apple cider vinegar", "apples, cider", "apples, apple butter"]), ("mustard celery", "spices", ["cayenne, cayenne pepper"]),
            ("milk soy", "cereal", ["corn, corn syrup"]),
            ("milk egg soy", "bread", ["wheat flour, flour", "semolina, durum wheat flour"])):
        for pair in pairs:
            assert not safe(codes, f"{FIRST}{owner} ({pair}), salt"), (owner, pair)
    assert safe("beef pork", f"{FIRST}marshmallow (sugar, tapioca syrup), salt") == ["beef", "pork"]
    # 첫 낱말이 같은 이름끼리는 어느 짝도 둘로 세지 않는다
    names = [name for name, group in label_gate._NAMES.items() if group != "ADDITIVE"]
    same_first = [(" ".join(a), " ".join(b)) for a, b in itertools.combinations(names, 2) if a[0] == b[0]]
    assert len(same_first) > 500 and not [pair for pair in same_first if review(f"oats, sauce ({pair[0]}, {pair[1]}), spices ({pair[0]}, {pair[1]}), salt").complete]
    known = {name[:size] for name in label_gate._NAMES for size in range(1, len(name) + 1)}
    assert set(label_gate._SAME) <= known  # 쓰이지 않는 이름이 없다


# --- 6. 부르는 쪽의 product_id ---------------------------------------------------------
def test_6_bad_ids_do_not_stop_the_rest():
    good = row(9, "Oat Milk Original", "Water, oats, salt")
    ask = lambda *rows: [i["product_id"] for i in recommend("Farm Whole Milk", "food", allergies=["milk"], candidates=[*rows, good])["items"]]
    clean = [row(i, f"Oat Milk {i}", "Water, oats, salt", product_id="same") for i in (1, 2)]
    assert sorted(ask(*clean)) == ["p_9", "same"]
    for bad in (12345, None, "", ["a"], {"a": 1}, 1.5, b"id", True):
        assert ask(row(1, "Oat Milk", "Water, oats, salt", product_id=bad)) == ["p_9"], bad
    assert ask(None, 3, {}) == ["p_9"]
    # 같은 ID 의 다른 행에 알레르기가 있거나 성분표가 없으면 그 ID 는 추천하지 않는다. 순서와 가격은 상관없다
    for other in (row(2, "Oat Milk B", "Water, milk", product_id="same"), row(2, "Oat Milk B", None, product_id="same"), row(1, "Oat Milk 1", "Water, milk", product_id="same"),
                  row(2, "Oat Milk B", "Water, milk", product_id="same", price=None)):
        assert ask(clean[0], other) == ask(other, clean[0]) == ["p_9"], other
    many = [row(i, f"Oat Milk {i}", "Water, oats, salt", product_id=f"id{i % 5}") for i in range(20)]
    assert len(set(ask(*many))) == len(ask(*many)) == 6


# --- 7. 대신 살 상품 ------------------------------------------------------------------
def test_7_pairs_and_domain():
    label = lambda name: (substitutes.alternative_to(name) or [None])[0]
    assert {label(f"{nut} Butter") for nut in ("Pistachio", "Macadamia", "Pecan", "Hazelnut", "Creamy Peanut")} == {"nut butter"} and label("Salted Butter") == "butter"
    for name in ("Shea Butter", "Cocoa Butter", "Sunflower Butter", "Pumpkin Seed Butter", "Soynut Butter", "Milk Fudge", "Milk Duds", "Butter Toffee", "Butter Frosting", "Milk Pudding"):
        assert label(name) is None, name
    assert (label("Corn Pasta"), label("Rice Flour")) == ("pasta", "flour") and not any("wheat" in name for name, *_ in substitutes._FOODS)
    offers = [row(1, "Cooking Olive Oil", "Extra virgin olive oil"), row(2, "Oat Milk Latte", "Water, oats, salt")]
    for name in ("Butter Knife", "Butter Dish"):
        assert not recommend(name, "unknown", allergies=["milk"], candidates=offers)["items"], name
    assert not any(re.search("Alternative", i["reason"]) for i in recommend("Milk Cleanser", "unknown", allergies=["milk"], candidates=offers)["items"])


# --- 8. 각주와 씨 ---------------------------------------------------------------------
def test_8_footnotes_and_kernels():
    for note in ("[1]", " [1]", "[a]", "{1}", "(1)", "<sup>1</sup>", "*"):
        assert level("milk", "Oats, sugar, salt", name=f"Dairy-Free{note} Oat Cookies") == UNKNOWN, note
    assert level("milk", "Oats, sugar, salt", name="[Dairy-Free] Oat Cookies") == NOT_DETECTED
    for fruit in ("apricot", "peach", "plum", "cherry"):
        assert level("tree_nut", f"{FIRST}{fruit} kernels, salt") == UNKNOWN == level("tree_nut", f"{FIRST}{fruit} kernel oil, salt") and level("tree_nut", f"{FIRST}{fruit} juice, salt") == NOT_DETECTED


# --- 6차 1. 괄호는 숨은 원료의 경고를 풀지 않는다 -----------------------------------------
def test_round6_reported_brackets():
    for codes, text in (
            ("corn", "Tomatoes, white wine (sulfur dioxide), olive oil, salt"), ("corn", "Tomatoes, wine (potassium metabisulfite), olive oil, salt"), ("corn", "Tomatoes, sherry (sulfur dioxide), salt"),
            ("corn", "Water, cooking wine (salt), garlic"), ("corn", "Oats, sugar, iodized salt (potassium iodide)"), ("beef lamb pork", "Oats, cheddar cheese (milk, salt, lactase enzyme), salt"),
            (" ".join(set(OUTSIDE) - {"sulfite"}), "Water, miso (soybeans), salt"), (" ".join(set(OUTSIDE) - {"sulfite"}), "Water, miso (salt), seaweed"), ("corn", "Rice, tofu (water), salt"),
            ("beef pork corn", "Yogurt (milk), strawberries"), ("corn apple", "Water, prepared mustard (water), salt"), ("corn celery", "Uncured turkey (salt), water"),
            (kw.FATS, "Oats, sugar, fortified oats (water), salt"), ("beef pork corn", "Oats, dressing (cultured buttermilk, garlic), salt")):
        assert not safe(codes, text), text
        assert not recommend("Salad Mix", "food", allergies=codes.split()[:1], candidates=[row(1, "Salad Mix", text)])["items"], text
    assert level("soy", "Water, miso (soybeans), salt") == CONTAINS == level("tomato", "Oats, white wine (tomatoes), salt")  # 괄호에서 찾은 것은 그대로다


CLOTTING = ["microbial enzymes", "microbial rennet", "non-animal enzymes", "non-animal rennet"]
BRACKETS = ["salt", "water", "sulfur dioxide", "potassium sorbate", "oats", "milk", "oats, sugar", "milk, cultures, salt", "oats, salt, garlic", "enzymes", "rennet", "lactase enzyme",
            "microbial lactase enzyme", "microbial lipase", "vegetarian enzymes", *CLOTTING]


def test_round6_no_bracket_loosens_a_hidden_source():
    one_each = {(label_gate._HIDDEN[name], group): " ".join(name) for name, group in label_gate._NAMES.items() if label_gate._HIDDEN[name]}
    names = [*one_each.values(), *(f"{word} oats" for word in label_gate._ADDS), "cheddar cheese", "whey", "skyr", "vanilla extract", "lemon juice powder", "powdered sugar", "chili powder", "sour cream",
             "cultured milk", "mozzarella"]
    for name in names:
        hidden = _hidden(name)
        for inside in BRACKETS:
            for text in (f"{name} ({inside})", f"{name} (milk, {inside})", f"sauce ({name} ({inside}), carrots, garlic)"):
                if (found := _hidden(text)) is not None and (lost := hidden - found):
                    assert hidden == label_gate._CLOTTED == lost and inside in CLOTTING, (text, lost)
    assert _hidden("cheddar cheese (milk, microbial enzymes)") == set() and _hidden("cheddar cheese (milk, microbial enzymes, rennet)") == {"beef", "lamb"}


# --- 6차 2. 절인 것 ------------------------------------------------------------------
def test_round6_pickled_foods():
    for name in ("cornichons", "maraschino cherries", "pickles"):
        assert not safe("mustard celery corn", f"{FIRST}{name}, salt"), name
        assert level("mustard", f"{FIRST}{name} (cucumbers, salt), salt") == UNKNOWN and level("mustard", f"{FIRST}{name} (cucumbers, cherries, salt), salt") == NOT_DETECTED, name
    assert not recommend("Salad Mix", "food", allergies=["mustard"], candidates=[row(1, "Salad Mix", "Cucumbers, cornichons, olive oil, salt")])["items"]
    assert not safe("beef pork lamb corn", f"{FIRST}skyr, salt")


# --- 6차 3. 섞인 product_id 와 내부 표시어 -------------------------------------------------
def test_round6_mixed_rows_of_one_id():
    ask = lambda query, domain, *rows: [i["product_id"] for i in recommend(query, domain, allergies=["milk"], ingredient_status="not_applicable" if domain == "product" else "not_found", candidates=rows)["items"]]
    laptop = row(1, "Dell Laptop", product_id="same", domain="product")
    assert ask("HP Laptop", "product", laptop) == ask("HP Laptop", "product", laptop, row(2, "Dell Laptop 15", product_id="same", domain="product")) == ["same"]
    for other in (row(2, "Whole Milk", product_id="same"), row(2, "Mystery Box", product_id="same", domain="unknown"), row(2, "Dell Laptop", product_id="same", domain="product", availability="out_of_stock"),
                  row(2, "Dell Laptop", product_id="same", domain="product", condition="used")):
        assert ask("HP Laptop", "product", laptop, other) == ask("HP Laptop", "product", other, laptop) == [], other
    # 둘 다 식품 검사를 통과해도 내지 않는다: 백엔드는 일반 상품에 붙은 not_detected 를 거부한다
    bar, box = row(2, "Oat Bar", "Oats, sugar, salt", product_id="same"), row(1, "Dell Laptop", "Oats, sugar, salt", product_id="same", domain="product")
    for rows in ((bar, box), (box, bar)):
        assert ask("HP Laptop", "product", *rows) == ask("Granola Bar", "food", *rows) == []
    oat, gone = (row(i, f"Oat Milk {i}", "Water, oats, salt", product_id="same", availability=state) for i, state in ((1, "available"), (2, "out_of_stock")))
    assert ask("Farm Whole Milk", "food", oat) == ["same"] and ask("Farm Whole Milk", "food", oat, gone) == ask("Farm Whole Milk", "food", gone, oat) == []


def test_round6_internal_markers_are_unknown_words():
    made_up = {word for _, name in label_gate._PHRASES for word in name.split() if word != word.lower()}
    assert made_up == {"FDCCOLOR", "CARAMELCOLOR", "FREECLAIM"}
    for word in made_up:
        for typed in (word, word.lower(), word.title(), f"{word}s", f"{word[:3]}-{word[3:]}", f"{word[:3]}-\n{word[3:]}", f"{word[:3]}\u200b{word[3:]}", f"{word} oats"):
            assert level("milk", f"{FIRST}{typed}, salt") == UNKNOWN, typed
    for char in ("\ue000", "\ue001", label_gate.SOFT):
        assert level("milk", f"Oats, su{char}gar, salt") == level("milk", f"Oats, {char}sugar, salt") == UNKNOWN, ascii(char)
    assert level("milk", "Oats, red 40, caramel color, caramel-color, salt. Dairy-free.") == NOT_DETECTED  # 라벨에 쓰는 말은 전과 같다
