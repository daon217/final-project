"""security 검사(2026-12-28)에서 찾은 '감지 안 됨' 오판정과 그 원인의 회귀 테스트. 번호는 보고/security.md 의 문제 번호다."""
import time

import pytest

from services.recommendation import allergens as al
from services.recommendation.allergens import CONTAINS, MAY_CONTAIN, NOT_DETECTED, UNKNOWN, assess
from services.recommendation.api import recommend, supported_allergens
from services.recommendation.contracts import CollectedProduct, UserProfile
from services.recommendation.product_types import product_type
from services.recommendation.tests.test_api import row


def verdict(codes, text=None, *, name="Item", **fields):
    p = CollectedProduct.from_dict({"source": "t", "source_listing_id": "x", "name": name, "ingredients_raw": text, **fields})
    return assess(p, UserProfile("u", allergens=[codes] if isinstance(codes, str) else codes))


def level(code, text=None, **kw):
    return verdict(code, text, **kw).levels[code]


# --- 1. 붙임표·공백·밑줄·줄바꿈 ------------------------------------------------
@pytest.mark.parametrize("code,name", [
    *[("tree_nut", n) for n in ("tree-nuts", "pine-nuts", "brazil-nuts", "bush-nuts", "beech-nut", "hickory-nut", "wal nut", "wal-nut",
                                "hazel nut", "hazel-nut", "al-\nmond", "al- mond", "mac-\nadamia nuts")],
    *[("peanut", n) for n in ("ground-nuts", "monkey-nuts", "pea nut", "pea-nut", "pea-\nnut")],
    *[("milk", n) for n in ("half-and-half", "white-chocolate", "mi-\nlk", "white\nchocolate", "half and\nhalf", "half-\nand-half",
                            "creme\nfraiche", "but-\nter\nmilk")],
    *[("shellfish", n) for n in ("shell-fish", "shell-\nfish", "lob-\nster")],
    *[("wheat", n) for n in ("bread-crumbs", "bread\ncrumbs", "all-\npurpose flour", "organic-\nsemolina")],
    *[("fish", n) for n in ("pacific_cod", "orange\nroughy", "john\ndory", "organic-\ncod")],
    ("sesame", "organic_tahini"), ("soy", "organic_tofu"), ("soy", "textured vegetable\nprotein"), ("soy", "textured\nvegetable\nprotein"),
    ("sulfite", "sulfur\ndioxide"), ("peanut", "땅\n콩"), ("milk", "탈지분\n유"), ("wheat", "국산 밀"),
])
def test_1_broken_names(code, name):
    assert level(code, f"Sugar, {name}, salt") == CONTAINS
    assert level(code, f"Sugar, {name.upper()}, salt") == CONTAINS


def test_1_line_breaks_never_hide_an_ingredient():
    assert level("milk", "Almond\nMilk\nSugar") == CONTAINS          # 한 줄에 하나씩 적은 목록
    assert level("soy", "Sugar-\nTofu") == CONTAINS
    assert level("milk", "Oat<br>Milk") == CONTAINS
    assert level("milk", "Sugar, half &amp; half") == CONTAINS
    assert level("milk", "Oats, sugar\nDairy-\nfree") == NOT_DETECTED


# 사전 전체: 모든 이름을 흔히 깨지는 모양으로 바꿔도 하나도 놓치지 않는다
def _dictionary():
    for code, (_, names) in al.ALLERGENS.items():
        yield from ((code, n) for n in names)
    for table in al._TABLES:
        yield from ((code, n) for code in table for n in al._names(table, code))


def _shapes(name):
    """이름 하나를 바꾼 (모양, 글)들. 한글 한 글자 이름은 나눌 곳이 없다."""
    yield "그대로", name
    yield "전각", "".join(chr(ord(c) + 0xFEE0) if "!" <= c <= "~" else c for c in name)
    if " " in name:
        for shape, sep in (("붙임표", "-"), ("U+2011", "\u2011"), ("밑줄", "_"), ("줄바꿈", "\n"), ("줄 끝 붙임표", "-\n"), ("두 칸", "  "), ("nbsp", "\u00a0"), ("붙여 씀", "")):
            yield shape, name.replace(" ", sep)
    for end in ("nut", "fish"):
        if name.endswith(end) and name[:-len(end)].isalpha():
            yield f"{end} 앞을 띄움", f"{name[:-len(end)]} {end}"
    for i in range(1, len(name)):
        if name[i - 1].isalpha() and name[i].isalpha():
            for shape, sep in (("낱말 속 줄 끝 붙임표", "-\n"), ("낱말 속 붙임표", "-"), ("ZWSP", "\u200b"), ("soft hyphen", "\u00ad"), ("낱말 속 줄바꿈", "\n")):
                yield f"{shape} {i}", name[:i] + sep + name[i:]
    if name.isascii():
        yield "대문자", name.upper()
        yield "첫 글자 대문자", name.title()
        for plain, ligature in (("ffi", "\ufb03"), ("ff", "\ufb00"), ("fi", "\ufb01"), ("fl", "\ufb02")):
            if plain in name:
                yield "합자", name.replace(plain, ligature)
        yield "복수형", name[:-1] + "ies" if name.endswith("y") and name[-2] not in "aeiou" else name + ("es" if name.endswith(("s", "sh", "ch", "x")) else "s")
        yield "밑줄로 이은 앞말", f"organic_{name}"


# 다른 뜻이 되어 빼는 모양: 없다. 빼야 하면 (코드, 이름, 모양)과 이유를 여기 적는다.
MEANING_CHANGED: set[tuple[str, str, str]] = set()


def test_1_every_dictionary_name_survives_every_shape():
    missed, checked = [], 0
    for code, name in dict.fromkeys(_dictionary()):
        for shape, text in _shapes(name):
            checked += 1
            if (code, name, shape) not in MEANING_CHANGED and level(code, f"Sugar, {text}, salt") != CONTAINS:
                missed.append((code, name, shape, text))
    assert not missed, (len(missed), missed[:40])
    assert checked > 10000


# --- 2. 부정 표현 ------------------------------------------------------------
@pytest.mark.parametrize("code,text", [
    *[("peanut", t) for t in ("This product is not peanut-free.", "Made in a facility that is not peanut-free.", "Cannot guarantee peanut-free.",
                              "Not free from peanuts.", "We can’t guarantee this is peanut-free.", "This is not\npeanut-free",
                              "Peanut-free is not guaranteed", "Nut free facility? No", "We do not claim peanut-free", "Peanut-free, no", "Contains no peanut-free ingredients", "Peanut-free No Milk-free No")],
    *[("milk", t) for t in ("Not free of milk.", "Is not dairy-free.", "Milk-free: False", "Milk-free? No", "Dairy-free (No)", "Dairy free\nNo",
                            "Milk free: No Peanut free: Yes", "Non-vegan butter", "Isn't dairy-free")],
    ("tree_nut", "Not a nut-free product."), ("wheat", "Not gluten-free."),
])
def test_2_warnings_are_not_claims(code, text):
    assert level(code, f"Oats, sugar. {text}") != NOT_DETECTED


@pytest.mark.parametrize("code,text", [
    ("milk", "Water, no soy, milk, and wheat."), ("wheat", "Water, no soy, milk, and wheat."),
    ("milk", "Oats, sugar, free from soy, milk, and eggs."), ("egg", "Oats, sugar, no milk, eggs, and wheat."),
    ("egg", "Oats, sugar, egg free-roaming hens"), ("milk", "Oats, sugar, grass-fed milk free grazing cows"),
    ("milk", "Oats, non-dairy whipped topping, sugar"),
])
def test_2_only_clear_claims_are_erased(code, text):
    assert level(code, text) != NOT_DETECTED


@pytest.mark.parametrize("text", ["Vegan cheese", "Dairy-free butter", "Vegan cheese pizza", "Vegan butter, vegan cheese", "Gluten-free bread",
                                  "Chocolate chip cookies", "Bread", "Frozen pepperoni pizza", "BBQ sauce", "새우깡 스낵", "Peanut butter cookies, crackers"])
def test_2_a_product_name_is_not_an_ingredient_list(text):
    v = verdict(["milk", "cashew", "soy"], text)
    assert v.ingredient_status != "complete" and NOT_DETECTED not in v.levels.values()
    assert level("egg", "Peanut Crunch", name="Peanut Crunch") == level("egg", "Peanut Crunch Bar", name="Peanut Crunch Bar 12 ct") == UNKNOWN
    # 상품명을 그대로 옮긴 글은 예외 없이 성분표가 아니다(security 재검사 4번)
    assert level("milk", "Rolled Oats", name="Organic Rolled Oats 32 oz") == UNKNOWN
    for food in ("Almonds", "Honey", "Green Tea", "Extra virgin olive oil", "Sesame oil"):  # 원료가 하나인 식품은 성분표다
        assert level("milk", food) == NOT_DETECTED, food


# --- 3. 유니코드 --------------------------------------------------------------
@pytest.mark.parametrize("code,name", [
    ("milk", "ＭＩＬＫ"), ("peanut", "ｐｅａｎｕｔ"), ("fish", "\ufb01sh"), ("wheat", "\ufb02our"), ("shellfish", "shell\ufb01sh"),
    ("fish", "\ufb02ounder"), ("milk", "cre\u0300me frai\u0302che"), ("milk", "mi\u200blk"), ("wheat", "whe\ufeffat"), ("almond", "al\u00admond"),
    ("wheat", "all\u2011purpose flour"), ("tree_nut", "tree\u2010nuts"), ("fish", "cod\u200bsugar"), ("soy", "tofu\u2122"),
    ("milk", "\U0001d426\U0001d422\U0001d425\U0001d424"), ("milk", "mi\x00lk"), ("peanut", "\u1104\u1161\u11bc\u110f\u1169\u11bc")])
def test_3_unicode_forms(code, name):
    assert level(code, f"Sugar, {name}, salt") == CONTAINS


@pytest.mark.parametrize("name", ["m\u0456lk", "\u0440eanut", "\u039cilk", "m\u0131lk", "\u202eklim\u202c"])
def test_3_mixed_scripts_are_unknown(name):
    assert set(verdict(["milk", "peanut", "egg"], f"Sugar, {name}, salt").levels.values()) == {UNKNOWN}


@pytest.mark.parametrize("text", ["Sugar, β-carotene, α-tocopherol, vitamin D (10 µg)", "Sugar, vitamin C, water", "Rice, jalapeño purée, açaí", "Sugar® syrup™, salt"])
def test_3_ordinary_symbols_are_readable(text):
    assert level("milk", text) == NOT_DETECTED


# --- 5. 혼입 문구의 범위 --------------------------------------------------------
@pytest.mark.parametrize("code,text", [
    ("milk", "Oats (may contain peanuts), milk, sugar"), ("wheat", "Natural flavor (may contain sulfites), wheat flour, sugar"),
    ("milk", "Oats (may contain (peanuts)), milk, wheat"), ("wheat", "Oats (may contain (peanuts)), milk, wheat"),
    ("milk", "May contain peanuts and also contains milk, sugar"), ("milk", "Peanuts may be present, milk, sugar"),
    ("milk", "Processed in a facility that handles soy - milk, wheat flour"), ("wheat", "Processed in a facility that handles soy - milk, wheat flour"),
    ("milk", "Oats [may contain peanuts], (may contain soy) milk"), ("milk", "May contain nuts but contains milk")])
def test_5_contains_is_not_weakened(code, text):
    assert level(code, text) == CONTAINS


def test_5_the_statement_itself_stays_may_contain():
    assert level("peanut", "Oats (may contain peanuts), milk, sugar") == MAY_CONTAIN
    assert level("peanut", "Peanuts may be present, milk, sugar") == MAY_CONTAIN
    assert level("milk", "Oats, sugar", cross_contact_raw="Contains milk. May contain nuts.") == CONTAINS


@pytest.mark.parametrize("code", ["squid", "octopus", "shrimp", "crab", "shellfish"])
def test_5_shellfish_anywhere_covers_every_shellfish_code(code):
    assert level(code, "Oats, salt", cross_contact_raw="May contain shellfish") in (MAY_CONTAIN, UNKNOWN)
    assert level(code, "Salt, pepper", name="Shellfish Seasoning") in (CONTAINS, UNKNOWN)


# --- 6. 성분표 전체인지 ---------------------------------------------------------
@pytest.mark.parametrize("text", [
    ("salt, " * 700)[:3999] + " ", ("salt, " * 700)[:3990] + " " * 10, "Oats, chocolate [sugar, cocoa", "sugar, cocoa), salt", "Oats, sugar. Contains:", "Oats, sugar. May contain ",
    "Oats, sugar. Contains: . Salt", "See back of bag for ingredients", "See carton for full ingredient list", "Ingredients listed on wrapper", "12345", "Oats, sug-",
    "Oats, sugar, etc.", "Oats, sugar. Ingredients may vary.", "설탕, 소금 등", "Oats, sugar, and other ingredients", "Oats, sugar [more]", "TBA", "Assorted", "Ask your server for ingredients", "Contains: milk", "May contain milk",
    "May contain soy,\ntree nuts and milk", "Made in a facility that also processes\nmilk, eggs and wheat."])
def test_6_incomplete_text_is_unknown(text):
    assert level("peanut", text) == UNKNOWN


@pytest.mark.parametrize("fields", [
    {"allergens_declared": ["milk", "soybean", "wheat"]}, {"allergen_notice_raw": "Contains: Milk, Soy, Wheat"}, {"name": "Almond Granola"}, {"ingredients_raw": "Cashews, salt", "allergens_declared": ["tree_nut", "almond"]},
    {"ingredients": ["salt"] * 100}])
def test_6_sources_that_disagree_are_unknown(fields):
    assert level("peanut", **{"text": fields.pop("ingredients_raw", "Oats, cane sugar, sea salt"), **fields}) == UNKNOWN


def test_6_a_contains_statement_inside_the_text_must_match_the_list():
    assert level("peanut", "Oats, sugar, salt. Contains: Milk.") == UNKNOWN
    assert level("peanut", "Oats, whey, soy lecithin, almonds, cod. Contains: Milk, Soy, Tree Nuts, Fish.") == NOT_DETECTED
    assert level("peanut", "Sugar, salt. Contains 2% or less of: whey, soy lecithin") == NOT_DETECTED
    assert level("peanut", "Flour (contains wheat), almonds, whey") == NOT_DETECTED
    assert level("peanut", "Almonds, cashews", allergen_notice_raw="Contains: Tree Nuts", allergens_declared=["tree_nut"], name="Mixed Nuts") == CONTAINS
    assert level("milk", "Almonds, cashews", allergen_notice_raw="Contains: Tree Nuts", allergens_declared=["tree_nut"], name="Mixed Nuts") == NOT_DETECTED


@pytest.mark.parametrize("text", [
    "Ingredientes: agua, leche, harina de trigo, huevo, cacahuate", "Agua, azucar, sal", "Ingrédients: farine de blé, lait, œufs, arachides, sésame",
    "Farine, sucre, sel", "原材料名：小麦粉、砂糖、卵、乳成分、落花生", "Zutaten: Wasser, Zucker, Salz", "Ingredienti: acqua, zucchero", "Woda, cukier, sól",
    "Gula, garam, tepung", "Avoine, sel de mer", "Owies, sol morska", "Kaura, vesi, suola", "Zab, cukr", "Arroz, nueces, sal, vitamina C", "вода, сахар", "Đường, muối", "Water, sugar / Eau, sucre"])
def test_6_unsupported_languages_are_unknown(text):
    assert "not_detected" not in verdict(["milk", "peanut", "kiwi"], text).levels.values()


# --- 7. 별칭 -----------------------------------------------------------------
ALIASES = {
    "milk": ["half-and-half", "lactulose", "tagatose", "skyr", "burrata", "manchego", "fontina", "grana padano", "crema", "labneh", "chevre", "fromage", "pudding"],
    "egg": ["dried yolk", "salted yolks", "vitellin", "ovovitellin", "apovitellin", "ovomucin", "livetin", "avidin", "ovoglobulin", "ovotransferrin"],
    "wheat": ["gliadin", "cracker meal", "high-protein flour", "instant flour", "stone-ground flour", "organic flour", "00 flour", "orzo", "sooji", "pasta"],
    "soy": ["kinako", "bean curd", "glycine max", "glycine soja", "soja"], "peanut": ["mandelona", "nutmeat", "earthnut", "arachide", "beer nuts"],
    "tree_nut": ["pignon", "pinyon", "cobnut", "nutmeats", "chinquapin", "ginkgo nut"], "hazelnut": ["cobnut"], "pine_nut": ["pignon", "pinyon"],
    "sesame": ["tahina", "tehina", "benniseed", "sesamol", "sesamolina", "sesamum indicum", "sim sim", "gomashio", "ajonjoli"],
    "fish": ["pollack", "pangasius", "roe", "nuoc mam", "nam pla", "lutefisk", "kippers", "gravlax", "sockeye", "black drum", "blue ling", "smoked char", "porgies",
             "scrod"],
    "shellfish": ["langouste", "ecrevisse", "tomalley", "crevette", "crustacea", "calamar", "bivalves", "cephalopods", "octopi", "littleneck"],
    "squid": ["calamar", "cephalopods"], "octopus": ["octopi"],
}


@pytest.mark.parametrize("code,name", [(c, n) for c, names in ALIASES.items() for n in names])
def test_7_aliases(code, name):
    assert level(code, f"Sugar, {name}, salt") == CONTAINS


def test_7_statements_without_a_colon():
    assert level("wheat", "Sugar, salt. Contains flour") == level("fish", "Sugar, salt. Contains char") == CONTAINS


def test_7_ingredients_that_only_sometimes_come_from_an_allergen_are_unknown():
    for name in ("glucosamine", "chitosan", "surimi", "seafood seasoning"):
        assert level("shellfish", f"Sugar, {name}, salt") == UNKNOWN


@pytest.mark.parametrize("code,text", [
    *[("wheat", f"{g} flour") for g in ("rice", "coconut", "almond", "brown rice", "corn", "oat", "tapioca", "sweet potato", "chickpea", "buckwheat", "mustard")],
    ("wheat", "coconut-flour"), ("wheat", "cauliflower"), ("wheat", "rice pasta (rice, corn, water)"), ("fish", "drum-dried potato, char-grilled onion, chicken drums"),
    ("fish", "shell-fish"), ("tree_nut", "butter-nut squash"), ("milk", "butter-nut squash"), ("milk", "coconut-milk"),
    ("shellfish", "king-oyster mushroom"), ("milk", "butter-fish"), ("peanut", "coco-nut"), ("egg", "egg-plant")])
def test_7_no_new_false_alarms(code, text):
    assert level(code, f"Sugar, {text}, salt") == NOT_DETECTED


@pytest.mark.parametrize("code,text", [("wheat", "gluten-free flour"), ("wheat", "rice pasta"), ("wheat", "rice pasta (rice, water)"), ("fish", "char siu"), ("tree_nut", "dough-nut mix")])
def test_7_names_that_leave_a_question_are_unknown_not_contains(code, text):
    assert level(code, f"Sugar, {text}, salt") == UNKNOWN  # 속 성분이 없거나 모르는 말이다. 예전에는 '감지 안 됨'을 기대했다


# --- 8. 속도 -----------------------------------------------------------------
SLOW = ["ingredients" + " " * 3987 + "x", "see " * 999 + "x", "a," * 1990 + "oats", "iphone " * 570, "no milk, " * 440, "may contain (" * 330, "(may contain x) " * 240,
        "contains no milk or " * 199, "made in " * 499, "cod-" * 999, "milk-free " * 399, "oat milk " * 440, "a\n" * 1999, "vegan butter " * 300, "- " * 1999,
        "not " * 999, "본 제품은 " * 660, "상세" * 1999, "cod\n" * 999, "é" + "ab" * 1999, "혼입," * 1300, "1" * 3999, "본 제품은-" * 660, ",".join(f"cod{i}" for i in range(560)), " ".join(f"oat milk{i}" for i in range(330))]


@pytest.mark.parametrize("text", SLOW)
def test_8_worst_inputs_stay_fast(text):
    p = CollectedProduct("t", "x", "Item", ingredients_raw=text[:4000])
    al.clear_caches()
    start = time.perf_counter()
    assess(p, UserProfile("u", allergens=list(al.ALLERGENS)))
    product_type(text)
    assert time.perf_counter() - start < 0.5  # 목표 0.05초. 느린 CI 를 위해 여유를 둔다(고치기 전에는 최대 1.9초)


# --- 4, 9, 10, 12. recommend() -------------------------------------------------
LABELS = [{}, {"allergens_declared": ["milk"]}, {"allergen_notice_raw": "Contains: Milk"}, {"cross_contact_raw": "May contain milk"},
          {"ingredients_text": "Sugar, milk"}, {"ingredients_text": "Sugar, salt"}, {"ingredients": ["salt"]}]
ALLOWED = {"complete": {"complete", "partial", "not_found", "error"}, "partial": {"partial", "not_found", "error"},
           "not_found": {"not_found", "error"}, "error": {"error"}, "not_applicable": {"partial", "not_found", "error", "not_applicable"}}


@pytest.mark.parametrize("status", ALLOWED)
@pytest.mark.parametrize("domain", ["food", "product", "unknown"])
def test_4_status_is_never_less_careful_than_the_callers(status, domain):
    for label in LABELS:
        for evidence in ("reported", None):
            viewed = recommend("Snack Box", domain, ingredient_status=status, evidence_status=evidence, allergies=["milk", "peanut"], **label)["viewed"]
            found = {r["evidence"] for r in viewed["results"]}
            assert viewed["ingredient_status"] in ALLOWED[status], label
            if viewed["ingredient_status"] == "not_applicable":
                assert domain == "product" and not label
            if "not_detected" in found:
                assert domain == "food" and viewed["ingredient_status"] == "complete"


def test_4_non_food_exception_needs_nothing_to_check():
    laptops = [row(1, "Dell XPS Laptop", domain="product")]
    for status, label, items in (("not_applicable", {}, 1), ("error", {}, 0), ("not_applicable", {"allergens_declared": ["soybean"]}, 0)):
        r = recommend("HP Laptop 15", "product", ingredient_status=status, allergies=["milk"], candidates=laptops, **label)
        assert len(r["items"]) == items, (status, label)


def test_4_a_product_with_a_label_is_never_complete_or_not_applicable():
    laptops = [row(1, "Dell XPS Laptop", "Plastic, sugar", domain="product"), row(2, "Acer Laptop", domain="product", allergen_notice_raw="Contains: Wheat")]
    r = recommend("HP Laptop 15", "product", ingredient_status="not_applicable", allergies=["milk"], candidates=laptops)
    assert [i["allergy"]["ingredient_status"] for i in r["items"]] == ["partial", "not_found"]
    assert all("did not check" not in i["reason"] and "detected" not in i["reason"] for i in r["items"])


def test_9_basis_has_no_control_characters():
    r = recommend("Cookies", "food", "Oats, <img src=x onerror=alert(1)>milk\x00\x1b[31m\u202e", allergies=["milk"])
    (basis,) = r["viewed"]["results"][0]["basis"]
    assert "milk" in basis["text"] and basis["text"].isprintable()
    r = recommend("Milk\u202e\x07 Cookies", "food", allergies=["milk"])
    assert r["viewed"]["results"][0]["basis"] == [{"source": "title", "text": "Milk Cookies"}]


@pytest.mark.parametrize("bad", [{"price": "FREE"}, {"source": "Bad Source"}, {"condition": "broken"}, {"ingredients_raw": 5}, {"name": None}, {"domain": None}])
def test_10_a_malformed_candidate_is_skipped_alone(bad):
    good = row(1, "Oat Cookies", "Oats, sugar")
    r = recommend("Cookies", "food", "Oats, milk", allergies=["milk"], candidates=[row(2, "Rice Cookies", "Rice, sugar") | bad, good, {"name": "x"}, None])
    assert [i["product_id"] for i in r["items"]] == ["p_1"] and r["viewed"]["results"][0]["evidence"] == "contains"


@pytest.mark.parametrize("name", ["Snack\tCookies", "Oat\nCookies", "Oat Cookies " * 42])
def test_10_a_name_the_backend_refuses_is_not_complete(name):
    r = recommend("Cookies", "food", allergies=["milk"], candidates=[row(1, name, "Oats, sugar")])
    assert r["items"] == [] and r["excluded"]["unknown_ingredients"] == 1


def test_12_ocr_confusions_and_food_pouches():
    for word in ("rnilk", "mi1k", "vvheat", "s0y", "m!lk", "M I L K"):
        assert set(verdict(["milk", "wheat", "soy"], f"Oats, {word}, sugar").levels.values()) == {UNKNOWN}
    pouch = [row(1, "오트밀크 파우치", "Oats, water")]
    assert recommend("아몬드 우유 파우치", "unknown", allergies=["kiwi"], candidates=pouch)["items"]
    laptop = [row(1, "노트북 파우치", domain="product")]
    assert recommend("노트북 파우치", "unknown", candidates=laptop)["items"]


# --- 2026-12-28 사용자 결정 ------------------------------------------------------
NOT_MAJOR = [c for c in al.ALLERGENS if c not in al.MAJOR]


def test_undisclosed_ingredients_hide_only_allergens_outside_the_fda_nine():
    """'spices'·'natural flavor'·'artificial color' 는 속 성분을 적지 않아도 되지만 FDA 9종은 적어야 한다(allergens.py 의 [343i]).
    tree_nut 도 이 말만으로는 확인 불가로 바꾸지 않는다(2026-12-28 사용자 결정, 02_결정.md)."""
    assert {"coconut", "mustard", "celery", "squid", "octopus", "shellfish"} <= set(NOT_MAJOR)
    assert {"milk", "egg", "peanut", "soy", "wheat", "sesame", "fish", "tree_nut", "shrimp", "crab", "salmon", "almond"} <= al.MAJOR
    for word in ("spices", "Spice", "natural flavor", "Natural Flavors", "artificial flavouring", "natural vanilla flavor", "color added", "artificial colors"):
        v = verdict(list(al.ALLERGENS), f"Oats, sugar, {word}")
        assert {c for c, x in v.levels.items() if x == UNKNOWN} == set(NOT_MAJOR), word
        assert all(v.levels[c] == NOT_DETECTED for c in al.MAJOR), word
    assert level("mustard", "Mustard seed, spices") == CONTAINS and level("coconut", "Oats, spices. May contain coconut") == MAY_CONTAIN
    for text in ("Oats, allspice, salt", "Oats, sugar. No artificial flavors, colors, or preservatives.", "Oats, caramel color", "Oats, flavor enhancer (monosodium glutamate)"):
        assert level("mustard", text) == NOT_DETECTED, text


def test_alternatives_with_undisclosed_ingredients_count_as_unknown():
    r = recommend("Cookies", "food", allergies=["mustard"], candidates=[row(1, "Oat Cookies", "Oats, spices"), row(2, "Rice Cookies", "Rice, sugar")])
    assert [i["product_id"] for i in r["items"]] == ["p_2"] and r["excluded"] == {"allergen": 0, "unknown_ingredients": 1}
