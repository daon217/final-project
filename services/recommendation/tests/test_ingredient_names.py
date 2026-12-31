"""관문은 낱말이 아니라 성분 이름 하나를 안다(label_gate.py). 번호는 보고/security_reco_재검사.md '3차 검사' 의 문제 번호다."""
import time

import pytest

from services.recommendation import allergens as al, known_words as kw, label_gate
from services.recommendation.allergens import CONTAINS, NOT_DETECTED, UNKNOWN
from services.recommendation.label_gate import review
from services.recommendation.tests.test_allergen_safety import level, verdict

ALL = list(al.ALLERGENS)
OTHER = "mustard celery coconut shellfish"  # 9종 밖
OILS = "soy peanut sesame tree_nut"
FIRST, LISTED = "Oats, sugar, ", sorted(name for name in label_gate._NAMES if name == tuple(word.lower() for word in name))  # 대문자는 글로 적을 수 없는 표시어다


def safe(codes, text, **fields):
    return [code for code, found in verdict(codes.split(), text, **fields).levels.items() if found == NOT_DETECTED]


# --- 1. and, or, &, /, + 도 성분을 나눈다 --------------------------------------------
@pytest.mark.parametrize("codes,texts", [
    (OILS, ["canola and/or vegetable oil, salt", "palm/vegetable oil, salt", "sunflower oil or vegetable oil, salt", "vegetable oil and salt", "salt and vegetable oil",
            "vegetable oil & salt", "vegetable shortening and sugar, salt"]),
    ("sesame", ["oats and mixed seeds", "salt (mixed seeds)"]), ("wheat", ["rice and whole grains", "oats and sprouted grains", "salt (whole grains)"]),
    ("soy milk", ["water and isolated protein"]), ("milk", ["water and nonfat solids", "salt (nonfat solids)"]),
    ("pine_nut tree_nut", ["salt and pine kernels", "salt (pine kernels)"]), (OTHER, ["salt and natural extracts", "salt (natural extracts)"]),
    ("milk wheat", ["salt and organic", "salt and enriched", "chocolate & glaze (sugar, water)", "broth / sauce (water, salt)", "cookies + glaze (sugar, water)",
                    "cookies chocolate (cocoa butter, sugar)"]),
    (OTHER, ["salt and artificial color", "water and color added", "salt & coloring"]), ("apple celery tomato", ["water and fruit juice, salt", "water and vegetable juice, salt"])])
def test_1_connectors_split_ingredients(codes, texts):
    assert not [(text, found) for text in texts if (found := safe(codes, FIRST + text))]


# --- 2. 괄호는 내용으로 판단하고 바로 앞 성분에만 붙는다 ----------------------------------
@pytest.mark.parametrize("codes,texts", [
    (OILS, ["vegetable oil (with TBHQ to preserve freshness), salt", "vegetable oil (citric acid added to preserve freshness), salt",
            "vegetable oil (tocopherols added to preserve freshness), salt", "vegetable oil (vitamin E added for freshness), salt", "vegetable shortening (with BHT), salt",
            "vegetable shortening (with mono and diglycerides), salt", "vegetable oil (soy lecithin, TBHQ), salt", "vegetable oil (corn starch), salt",
            "vegetable oil, (palm oil), salt", "vegetable oil (organic), salt", "vegetable oil (refined, vegetable oil), salt", "vegetable oil: palm oil, salt"]),
    ("wheat milk soy egg", ["enriched bread (niacin, iron, folic acid), salt", "enriched penne (iron, niacin), salt", "enriched rotini (iron, folic acid), salt",
                            "enriched noodles (iron, riboflavin), salt", "sourdough (iron, niacin), salt", "bread (sugar, salt, water), salt"]),
    ("cashew soy coconut almond", ["vegan cheese (calcium carbonate, vitamin B12), salt", "vegan cheese (fortified with calcium, vitamin B12), salt",
                                   "dairy-free butter (with vitamin A, vitamin D), salt"]),
    ("soy wheat milk fish", ["chicken broth (with salt, pepper), salt", "sauce (with garlic, onion), salt", "sauce. (water, salt)", "sauce (tomatoes, sauce), salt",
                             "cookies (sugar, cookie), salt"]),
    ("milk soy", ["chocolate, (water, salt)", "chocolate (sugar, water), salt"])])
def test_2_brackets_are_judged_by_what_they_hold(codes, texts):
    assert not [(text, found) for text in texts if (found := safe(codes, FIRST + text))]
    assert not safe("soy wheat milk fish", "Oats, chicken broth: sugar, salt")


@pytest.mark.parametrize("codes,text", [
    (OILS, "vegetable oil (canola and/or sunflower oil, TBHQ), salt"), (OILS, "shortening (vegetable oil (palm)), salt"),
    ("milk soy egg", "enriched penne (durum wheat, spinach, niacin, iron), salt"), ("egg soy", "vegan cheese (water, coconut oil, potatoes, salt), salt"),
    ("peanut soy", "dark chocolate chips (sugar, cocoa butter, vanilla), salt"), ("milk egg", "leavening (baking soda, monocalcium phosphate), salt"),
    ("milk egg", "ascorbic acid (preservative), beet juice (color), cocoa (processed with alkali), natural and artificial flavors, mono- and diglycerides, half salt")])
def test_ordinary_brackets_still_pass(codes, text):
    text = text.replace("half salt", "salt")
    assert safe(codes, FIRST + text) == codes.split()


# --- 3. 이름의 조합 ----------------------------------------------------------------
@pytest.mark.parametrize("codes,names", [
    ("milk soy", ["white baking chocolate", "semisweet baking chocolate", "bittersweet baking chocolate", "sweet baking chocolate", "dark baking chocolate"]),
    ("sesame milk", ["seed butter", "seed milk", "poppy seed butter", "caraway seed butter", "fennel seed butter", "mustard seed butter"]), ("sesame wheat", ["seed flour"]),
    ("soy wheat", ["bean paste", "black bean paste", "chili bean paste", "fermented black bean", "miso"]), ("fish wheat milk", ["gold fish"]), ("milk", ["pepper jack"]),
    ("beef", ["bovine gelatin", "bovine collagen"]), ("apple", ["cider", "cider vinegar"]), (OTHER, ["colorant"]), ("coconut", ["medium chain triglycerides"]),
    (OILS, ["fruit oil", "butter flavored oil", "garlic flavored oil"]), ("soy coconut", ["vegan lard", "vegan ghee", "imitation lobster", "plant-based tuna"]), ("milk", ["lactitol"]), ("beef pork", ["gelatin"]),
    ("corn", ["modified food starch", "dextrose", "starch", "native starch", "starch (organic)"]), ("apple", ["vinegar", "organic vinegar", "pectin", "fruit pectin"])])
def test_3_combinations(codes, names):
    assert not [(name, found) for name in names if (found := safe(codes, f"{FIRST}{name}, salt"))]


@pytest.mark.parametrize("text", ["탈지유", "콩기름", "검은콩", "서리태", "검은깨", "흑임자", "대구", "밤", "식물성유지", "식물성 유지", "가공유지", "쇼트닝", "식용유", "옥배유", "야자유", "정제소금"])
def test_3_a_label_with_korean_is_never_complete(text):
    for label in (f"귀리, 설탕, {text}, 소금", f"Oats, sugar, {text}, salt"):
        found = verdict(ALL, label)
        assert found.ingredient_status != "complete" and NOT_DETECTED not in found.levels.values()
    assert level("milk", "귀리, 우유") == level("soy", "Oats, 대두") == CONTAINS  # 한국어 이름을 찾는 사전은 그대로다


# --- 4. 함유 경고를 약하게 만들지 않는다 --------------------------------------------------
@pytest.mark.parametrize("code,name", [
    ("milk", "Lactose-Free Whole Milk"), ("milk", "Lactose-Free Greek Yogurt"), ("milk", "Lactose-Free Cheddar Cheese"), ("milk", "No Sugar Added Milk Chocolate"),
    ("peanut", "No Salt Added Peanut Butter"), ("milk", "No Preservatives Cheese Crackers"), ("chicken", "No Antibiotics Chicken Broth"), ("milk", "Zero Calorie Butter Spray"),
    ("almond", "Zero Carb Almond Flour"), ("tree_nut", "Zero Carb Almond Flour")])
def test_4_titles_keep_contains(code, name):
    assert level(code, name=name) == CONTAINS


@pytest.mark.parametrize("text", ["No added sugar milk, salt", "Zero trans fat milk, salt", "Zero sugar milk, salt", "Without preservatives milk, salt", "Not from concentrate milk, salt"])
def test_4_a_denial_covers_only_the_next_name(text):
    assert level("milk", text) == CONTAINS


def test_4_titles_that_disagree_with_the_label():
    found = verdict(["peanut", "milk", "almond"], "Oats, sugar, salt", name="Nut-Free Almond Oat Cookies")
    assert found.ingredient_status == "partial" and found.levels == {"peanut": UNKNOWN, "milk": UNKNOWN, "almond": UNKNOWN}
    assert verdict(["egg"], "Milk, sugar", name="Dairy-Free Bar").ingredient_status == "partial"
    for word in ("99%", "Almost", "Nearly", "Partially", "Previously", "Formerly", "Unverified", "False", "TBD"):
        assert level("milk", "Oats, sugar, salt", name=f"{word} Dairy-Free Oat Cookies") == UNKNOWN, word
    for name in ("Dairy-Free Oat Bar", "Oat Bar, Dairy-Free", "Organic Gluten-Free Dairy-Free Oat Bar"):
        assert level("milk", "Oats, sugar, salt", name=name) == NOT_DETECTED, name


# --- 5. 속도 --------------------------------------------------------------------
@pytest.mark.parametrize("text", ["vegan " * 660, "vegan (" * 550, "and " * 990, "salt and " * 440, "vitamin a, " * 360, "2% or less of " * 280])
def test_5_long_labels_are_read_in_linear_time(text):
    al.clear_caches()
    start = time.perf_counter()
    verdict(["milk"], text[:3990])
    assert time.perf_counter() - start < 0.5


# --- 조합 시험 --------------------------------------------------------------------
def test_every_listed_name_is_read():
    assert not [name for name in LISTED if not review(" ".join(name)).complete]


def test_unlisted_pairs_are_never_read():
    """홀로 아는 이름과 조합에만 쓰는 낱말을 둘씩 모두 이어 붙인다. 읽히는 것은 목록에 있는 조합뿐이다."""
    singles = sorted({name[0] for name in LISTED if len(name) == 1} | {word for name in LISTED for word in name})
    singles = [word for word in singles if label_gate._KINDS[word] not in ("form", "quality")]  # 'garlic powder' 의 꼴
    compounds = set(label_gate._COMPOUNDS)
    wrong = []
    for first in singles:
        pairs = [(first, second) for second in singles if (first, second) not in label_gate._NAMES and (first, second) not in compounds]
        gaps = set(review(", ".join(map(" ".join, pairs))).gaps)
        wrong += [pair for pair in pairs if gaps.isdisjoint((f"{pair[0]} {pair[1]} ?", f"{pair[0]} {pair[1]} ()"))]  # 'almond bread': 속 성분이 없다
    assert not wrong, (len(wrong), wrong[:20])


def test_no_unlisted_pair_is_not_detected():
    """위 시험을 끝까지 이어 본다: 막힌 조합이 든 성분표에는 '감지 안 됨'이 하나도 없다."""
    foods = [name[0] for name in LISTED if len(name) == 1 and label_gate._NAMES[name] in ("FOOD", "SPICE")]
    for first, second in zip(foods, foods[7:] + foods[:7]):
        if (first, second) not in label_gate._NAMES:
            assert not safe(" ".join(ALL), f"Oats, {first} {second}, salt"), (first, second)


PARTNERS = ["salt", "milk", "almonds", "vegetable oil", "canola", "cookies", "artificial color", "mixed seeds", "organic", "fruit juice", "vegan cheese", "sea bass", "seed butter", "butter"]


@pytest.mark.parametrize("partner", PARTNERS)
def test_connectors_read_the_same_as_commas(partner):
    names = [" ".join(name) for name in LISTED if len(name) == 1]
    differ = []
    for i, name in enumerate(names):
        for a, b in ((name, partner), (partner, name)):
            word = ("and", "or", "&", "/", "+", "and/or")[i % 6] if partner not in ("milk", "vegetable oil") else None
            comma = verdict(ALL, f"Oats, {a}, {b}, salt")
            for link in [word] if word else ("and", "or", "&", "/", "+", "and/or"):
                joined = verdict(ALL, f"Oats, {a} {link} {b}, salt")
                if (joined.levels, joined.ingredient_status) != (comma.levels, comma.ingredient_status):
                    differ.append((f"{a} {link} {b}", {c: (comma.levels[c], x) for c, x in joined.levels.items() if x != comma.levels[c]}))
    assert not differ, (len(differ), differ[:8])


def test_quality_words_do_not_name_a_food():
    """이름을 바꾸는 말은 품질 표시가 아니다. 품질 표시만으로는 토막이 통과하지 못한다."""
    quality = kw.QUALITY.replace("*", "").split()
    assert not {"gold", "pine", "sea", "butter", "seed", "malted", "hickory", "baking", "swiss", "french"} & set(quality)
    for word in quality:
        assert not review(f"oats, {word}, salt").complete and not al._codes(word), word
