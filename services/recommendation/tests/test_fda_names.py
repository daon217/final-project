"""FDA 자료에 적힌 이름과 표시 예시. 출처 이름([QA5] 등)은 allergens.py 의 _FDA_WORDS 위에 있다."""
import pytest

from services.recommendation.allergens import assess, detect
from services.recommendation.contracts import CollectedProduct, UserProfile


def level(code, text, **kw):
    p = CollectedProduct.from_dict({"source": "t", "source_listing_id": "x", "name": "Item", "ingredients_raw": text, **kw})
    return assess(p, UserProfile("u", allergens=[code])).levels[code]


NAMES = {
    # [QA5] 표 1. 견과 이름마다 묶음(tree_nut)과 개별 코드 모두에 걸려야 한다
    "tree_nut": ["Almond", "Black walnut", "Brazil nut", "California walnut", "Cashew", "Filbert", "Hazelnut", "Heartnut",
                 "Japanese walnut", "Macadamia nut", "Bush nut", "Pecan", "Pine nut", "Pinon nut", "Pi\u00f1on nut", "Pistachio",
                 "English walnut", "Persian walnut"],
    "walnut": ["Black walnut", "Heartnut"], "hazelnut": ["Filbert"], "macadamia": ["Bush nut"], "pine_nut": ["Pi\u00f1on nut"],
    # [QA5] C.9
    "wheat": ["common wheat", "durum wheat", "club wheat", "spelt", "semolina", "Einkorn", "emmer", "Khorasan", "triticale",
              "Triticum aestivum", "All-purpose wheat flour"],
    # [QA5] C.1, C.2, D.5, E.4 와 [CFR] 101.4
    "milk": ["goat milk", "whey (goat milk)", "sheep milk", "sodium caseinate", "nonfat dry milk", "bovine colostrum",
             "protein (as sodium caseinate) (milk)", "butterfat", "butteroil", "buttermilk"],
    "egg": ["duck egg", "ovalbumin (duck egg)", "quail eggs", "goose eggs", "egg yolks"],  # C.3, C.4, D.6
    "soy": ["Soybean", "soy", "soya", "soybeans"],  # C.11
    "sesame": ["spices (sesame)"], "peanut": ["natural peanut flavor"],  # B.5, D.6
    # [LAW], [QA5] D.4, [SFL]
    "fish": ["bass", "flounder", "cod", "gelatin (cod, haddock, pollock)", "Bluefish", "Sablefish", "Butterfish", "Milkfish",
             "European Hake", "Blue Whiting", "American Plaice", "Atlantic Sturgeon", "Blue Marlin", "Florida Pompano",
             "Mountain Mullet", "Cobia", "Escolar", "Arctic Char", "English Sole", "John Dory",
             "Contains: Sole", "Sole fillets", "Flathead Sole", "Char", "Ling", "Drum"],
    "shellfish": ["crab", "lobster", "shrimp", "Colorado Langostino", "Goose Barnacle", "Yabbie", "Atlantic Seabob", "Limpet"],
}


@pytest.mark.parametrize("code,name", [(c, n) for c, names in NAMES.items() for n in names])
def test_names_in_fda_documents_are_detected(code, name):
    assert level(code, f"Sugar, {name}, salt") == "contains"


@pytest.mark.parametrize("code,text", [
    ("milk", "Butterfish, salt"), ("tuna", "Bluefish, salt"), ("fish", "Jellyfish, salt"),
    ("fish", "Crayfish, salt"), ("shellfish", "Bluefish, salt"), ("cashew", "Pi\u00f1on nuts, salt"), ("peanut", "Bush nuts, salt"),
    ("fish", "Monterey Jack cheese, chicken drums"),
])
def test_fda_names_do_not_flag_others(code, text):
    assert level(code, text) == "not_detected"


@pytest.mark.parametrize("text", ["Goldfish crackers, water", "Pike Place Roast coffee", "char siu pork, chicken drumsticks"])
def test_product_names_are_not_fish_but_not_a_readable_label_either(text):
    assert level("fish", text) == "unknown"


def test_statements_from_the_guidance():
    # D.6: 성분표만으로도 세 가지가 모두 잡혀야 한다
    text = "Sodium caseinate, whey, egg yolks, natural peanut flavor"
    assert [level(c, text) for c in ("milk", "egg", "peanut", "soy")] == ["contains"] * 3 + ["not_detected"]
    # D.13: 'milk-free' 와 'may contain milk' 가 함께 있으면 더 나쁜 쪽을 따른다. D.14: 함유가 혼입보다 앞선다
    assert level("milk", "Milk-free. Oats, salt. May contain milk.") == "may_contain"
    assert level("milk", "Whey, salt. Contains milk. May contain milk.") == "contains"
    # B.5: 'spices' 만 적혀 있어도 참깨는 Contains 에 적어야 한다
    assert level("sesame", "Rice, spices", allergen_notice_raw="Contains sesame") == "contains"


def test_highly_refined_oil_is_still_flagged():
    """FDA 는 고도 정제유를 주요 알레르기에서 빼지만([LAW] (qq)(2)(A), [QA5] D.9) 계속 함유로 본다(2026-12-28 사용자 결정)."""
    assert level("soy", "Highly refined soybean oil") == level("peanut", "Refined peanut oil") == "contains"


def test_coconut_is_its_own_code():
    for text in ("Coconut milk, water", "Desiccated coconut", "Coconut oil", "Copra"):
        assert level("coconut", text) == "contains"
        assert level("tree_nut", text) == "not_detected"
    assert level("milk", "Coconut milk, water") == "not_detected"
    assert level("coconut", "Oats, cocoa butter, cocoa beans") == "not_detected"
    assert level("coconut", "Coconut-free. Oats, salt") == "not_detected"
    assert level("coconut", "Oats, salt. May contain coconut.") == "may_contain"


def test_nuts_fda_removed_are_still_flagged():
    """2025-01 에 FDA 목록에서 빠졌지만([FAQ]) 계속 잡는다(2026-12-28 사용자 결정)."""
    for name in ("Chestnut", "Beech nut", "Hickory nut", "Pili nut", "Palm nut", "Shea nut", "Lichee nut"):
        assert detect([name], ["tree_nut"]), name
        assert level("tree_nut", f"Sugar, {name}, spices") == "contains", name
