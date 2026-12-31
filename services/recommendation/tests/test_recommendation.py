import json
from pathlib import Path

import pytest

from services.recommendation import cli
from services.recommendation.adapters.local import InMemoryVectorIndex, JsonCatalog, JsonProfiles
from services.recommendation.allergens import ALLERGENS, assess, detect, normalize_code, split_ingredients
from services.recommendation.contracts import CollectedProduct, ContractError, UserProfile
from services.recommendation.embedders import HashEmbedder, torch_threads
from services.recommendation.pipeline import Recommender
from services.recommendation.rankers import RuleRanker
from services.recommendation.tests.contract_suite import check_catalog, check_profiles, check_vector_index

SAMPLES = Path(__file__).resolve().parents[1] / "samples"


def load_samples():
    return [CollectedProduct.from_dict(json.loads(l)) for l in
            (SAMPLES / "products.sample.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]


# --- 어댑터 계약 ---------------------------------------------------------
def test_local_catalog_contract(tmp_path):
    check_catalog(lambda: JsonCatalog(tmp_path))


def test_local_profiles_contract(tmp_path):
    check_profiles(lambda: JsonProfiles(tmp_path))


def test_local_vector_contract(tmp_path):
    check_vector_index(lambda: InMemoryVectorIndex(tmp_path, "t"))


# --- 데이터 계약 ---------------------------------------------------------
def test_contract_rejects_bad_rows():
    with pytest.raises(ContractError) as e:
        CollectedProduct.from_dict({"source": "Bad Source", "name": "", "price": 1000, "oops": 1})
    msg = " ".join(e.value.errors)
    assert "source_listing_id" in msg and "price" in msg and "oops" in msg


def test_samples_are_valid():
    assert len(load_samples()) == 10


def test_split_flattens_parentheses():
    assert split_ingredients("밀가루(밀), 유청분말(우유) 3%, 쇼트닝[대두유]") == [
        "밀가루", "밀", "유청분말", "우유", "쇼트닝", "대두유"]


# --- 알레르기 규칙 ----------------------------------------------------------
@pytest.fixture
def by_id():
    return {p.source_listing_id: p for p in load_samples()}


def test_milk_detected_from_ingredients_and_notice(by_id):
    milk = UserProfile("u", allergens=["milk"])
    assert not assess(by_id["cookie-001"], milk).safe
    assert not assess(by_id["yogurt-010"], milk).safe  # '원유' + 표시
    assert not assess(by_id["protein-bar-004"], milk).safe  # 분리유청단백
    assert assess(by_id["juice-007"], milk).safe


def test_declared_codes_are_judged_as_codes_not_text():
    """#59: 신고 코드는 글자가 아니라 코드로 판정해야 한다. 밑줄로 이은 이름은 글자로도 잡는다(security 1번. 예전에는 못 잡았다)."""
    assert "pine_nut" in detect(split_ingredients("pine_nut"))
    # 미국 성분표의 'Contains: Shellfish' 는 실제 표시 문구라 글자로도 잡는다(예전에는 빈 결과를 기대했다).
    assert "shellfish" in detect(split_ingredients("shellfish"))
    for code in ALLERGENS:
        assert normalize_code(code) == code
    assert [normalize_code(x) for x in ("soybean", "Soybean", "pine nut", "pine-nut", "조개류", "잣", "unknown")] ==         ["soy", "soy", "pine_nut", "pine_nut", "shellfish", "pine_nut", None]
    base = dict(source="demo", source_listing_id="decl", name="해물 과자")
    shell = CollectedProduct.from_dict(base | {"allergens_declared": ["shellfish", "pine_nut", "soybean"]})
    for allergen in ("shellfish", "pine_nut", "soy"):
        v = assess(shell, UserProfile("u", allergens=[allergen]))
        assert not v.safe and v.detected == [allergen] and "신고 코드" in v.reasons[0]
    # 2026-12-28 승인: '감지 안 됨'은 성분표 전체가 있을 때만. 신고 코드만 있으면 확인 불가다(예전에는 safe 를 기대했다).
    v = assess(shell, UserProfile("u", allergens=["milk"]))
    assert not v.safe and v.levels == {"milk": "unknown"}


def test_declared_codes_apply_even_when_notice_text_exists():
    p = CollectedProduct.from_dict(dict(source="demo", source_listing_id="n", name="과자",
                                        allergen_notice_raw="밀 함유", allergens_declared=["shellfish"]))
    assert not assess(p, UserProfile("u", allergens=["shellfish"])).safe
    # 코드 체계 밖의 신고 값은 버리지 않고 글자로 한 번 더 확인한다.
    q = CollectedProduct.from_dict(dict(source="demo", source_listing_id="q", name="과자", allergens_declared=["새우 함유"]))
    assert not assess(q, UserProfile("u", allergens=["shrimp"])).safe
    with pytest.raises(ContractError):
        CollectedProduct.from_dict(dict(source="demo", source_listing_id="x", name="과자", allergens_declared="milk"))


def test_cross_contact_respected(by_id):
    strict = UserProfile("u", allergens=["peanut"], exclude_cross_contact=True)
    loose = UserProfile("u", allergens=["peanut"], exclude_cross_contact=False)
    v = assess(by_id["rice-cracker-002"], strict)
    assert not v.safe and "혼입" in v.reasons[0]
    assert assess(by_id["rice-cracker-002"], loose).safe


def test_unknown_ingredients_excluded_only_for_allergic_users(by_id):
    assert not assess(by_id["mystery-008"], UserProfile("u", allergens=["egg"])).safe
    assert assess(by_id["mystery-008"], UserProfile("u")).safe


def test_avoid_ingredient(by_id):
    v = assess(by_id["seaweed-006"], UserProfile("u", avoid_ingredients=["현미유"]))
    assert not v.safe


# --- 파이프라인 -----------------------------------------------------------
class EvilRanker:
    """랭커가 후보 밖(알레르기 상품)을 고르거나 중복을 내는 경우를 흉내냄."""
    name = "evil"

    def rank(self, profile, query, items, top_k):
        return [("demo:cookie-001", "버터 맛있음"), (items[0][0].product_id, "ok"), (items[0][0].product_id, "dup")]


class BrokenRanker:
    name = "broken"

    def rank(self, *a):
        raise TimeoutError("api down")


def make_rec(tmp_path, ranker):
    emb = HashEmbedder()
    rec = Recommender(JsonCatalog(tmp_path), InMemoryVectorIndex(tmp_path, emb.name), emb, ranker)
    rec.catalog.upsert(load_samples())
    assert rec.reindex() == 10
    return rec


def test_recommend_never_returns_allergens(tmp_path):
    rec = make_rec(tmp_path, RuleRanker())
    prof = UserProfile("u", allergens=["milk", "wheat", "egg"])
    r = rec.recommend(prof, "버터 쿠키 과자", top_k=10)
    ids = {p.product_id for p in r.picks}
    assert "demo:cookie-001" not in ids and "demo:yogurt-010" not in ids
    assert "demo:cookie-001" in {v.product_id for v in r.excluded}
    assert r.picks and r.ranker == "rule"


def test_ranker_cannot_bypass_safety(tmp_path):
    rec = make_rec(tmp_path, EvilRanker())
    r = rec.recommend(UserProfile("u", allergens=["milk"]), "쿠키", top_k=5)
    assert "demo:cookie-001" not in {p.product_id for p in r.picks}
    assert len(r.picks) == 1
    assert any("후보 밖" in n for n in r.notes)


def test_ranker_failure_falls_back(tmp_path):
    rec = make_rec(tmp_path, BrokenRanker())
    r = rec.recommend(UserProfile("u"), "주스", top_k=3)
    assert r.ranker == "rule-fallback" and len(r.picks) == 3


def test_empty_query_returns_nothing_and_min_score_drops_weak_matches(tmp_path):
    # 검색어가 없으면 아무 상품이나 기본처럼 보여주지 않는다(예전에는 '추천'으로 검색)
    rec = make_rec(tmp_path, RuleRanker())
    r = rec.recommend(UserProfile("u"), "   ", top_k=5)
    assert r.picks == [] and any("검색어" in n for n in r.notes)
    # 관련도 기준점: 아주 높게 잡으면 후보가 모두 빠진다(엉뚱한 상품을 억지로 채우지 않음)
    assert rec.recommend(UserProfile("u"), "주스", top_k=3, min_score=0.999).picks == []
    assert len(rec.recommend(UserProfile("u"), "주스", top_k=3, min_score=0.0).picks) == 3
    # 상대 기준: 가장 비슷한 후보와 점수 차이가 크면 뺀다(여백이 아주 작으면 최고 점수 후보만 남음)
    tight = rec.recommend(UserProfile("u"), "주스", top_k=10, score_margin=1e-9)
    assert 1 <= len(tight.picks) <= 2 and any("관련도" in n for n in tight.notes)


def test_name_match_supplement_and_keywords(tmp_path):
    from services.recommendation.pipeline import name_keywords
    assert name_keywords("갈비탕") == ["갈비탕"]
    assert name_keywords("오늘 배송 무료 이벤트 진행중 쿠폰 받기") == []          # 광고 문구로 상품을 찾지 않는다
    assert name_keywords("★★★★★ 리뷰 1,234개 재구매율 높아요") == ["234개"] or "리뷰" not in name_keywords("리뷰 높아요")
    assert "22cm" not in name_keywords("스테인리스 냄비 22cm")
    rec = make_rec(tmp_path, RuleRanker())
    target = sorted(rec.catalog.all_ids())[-1]
    rec.catalog.name_matches = lambda words, limit: [target]                    # 이름이 일치하는 상품(벡터 점수는 낮음)
    r = rec.recommend(UserProfile("u"), "주스", top_k=10, min_score=0.999)
    assert target in {p.product_id for p in r.picks} and any("이름 일치" in n for n in r.notes)


# --- CLI 전체 흐름 ----------------------------------------------------------
def test_cli_end_to_end(tmp_path, capsys):
    d = str(tmp_path / "data")
    base = ["--data", d, "--ranker", "rule"]
    assert cli.main(base + ["validate", str(SAMPLES / "products.sample.jsonl")]) == 0
    assert cli.main(base + ["ingest", str(SAMPLES / "products.sample.jsonl")]) == 0
    assert cli.main(base + ["profile", str(SAMPLES / "profiles.sample.json")]) == 0
    capsys.readouterr()
    assert cli.main(base + ["recommend", "--user", "u-peanut-soy", "--query", "과자"]) == 0
    out = json.loads(capsys.readouterr().out)
    picked = {p["product_id"] for p in out["picks"]}
    assert not picked & {"demo:peanut-snack-005", "demo:soy-milk-009", "demo:rice-cracker-002",
                         "demo:protein-bar-004", "demo:mystery-008"}


# --- 코드 랭커 ------------------------------------------------------
def _food(lid, name, cat, price, ings):
    return CollectedProduct.from_dict({"source": "t", "source_listing_id": lid, "name": name, "category": cat,
                                       "price": str(price), "currency": "KRW", "ingredients_raw": ings})


def test_code_ranker_intents():
    from services.recommendation.code_ranker import CodeRanker

    rank = lambda q, items, pref="": [pid for pid, _ in CodeRanker().rank(UserProfile("u", preferences=pref), q, items, 3)]
    soba = _food("soba", "메밀 소바면 100%", "면류", 4800, "메밀가루 100%")
    udon = _food("udon", "우동면", "면류", 2000, "밀가루(밀) 70%, 정제소금")
    juice = _food("juice", "사과주스", "음료", 1500, "사과 100%")
    # '밀가루 없는': 메밀가루는 밀가루가 아님(오탐 없음), 밀가루 든 면은 뒤로, 관련 없는 음료보다 면이 먼저
    assert rank("밀가루 없는 면", [(udon, 0.9), (juice, 0.8), (soba, 0.1)])[0] == "t:soba"
    # '제일 싼': 관련 후보 안에서 최저가, 같은 이름은 가장 싼 판매처 하나만
    a = _food("a", "귀리 오트밀크 1L", "음료", 4200, "귀리 10%")
    a2 = _food("a2", "귀리 오트밀크 1L", "음료", 3900, "귀리 10%")
    b = _food("b", "귀리 오트밀크 바리스타", "음료", 4500, "귀리 12%, 설탕")
    got = CodeRanker().rank(UserProfile("u"), "오트밀크 제일 싼 거", [(b, 0.9), (a, 0.8), (a2, 0.7)], 3)
    assert [pid for pid, _ in got] == ["t:a2", "t:b"] and "최저가" in got[0][1]
    # '많은': 이름·원재료의 수치로 비교하고 이유에 그 수치만 씀
    hi = _food("hi", "닭가슴살 소시지 단백질 18g", "간식", 2000, "닭가슴살 80%")
    lo = _food("lo", "병아리콩 스낵 단백질 7g", "간식", 2200, "병아리콩 80%")
    got = CodeRanker().rank(UserProfile("u"), "단백질 많은 간식", [(lo, 0.9), (hi, 0.5)], 2)
    assert got[0][0] == "t:hi" and "단백질 18g" in got[0][1]
    # '안 짠': 소금 든 것은 뒤로, 저염 표기는 예외
    salty = _food("s", "멸치 볶음", "반찬", 4500, "멸치, 간장(대두, 밀), 정제소금 3%")
    low = _food("l", "저염 김자반", "반찬", 3500, "김, 참기름, 정제소금 1%")
    assert rank("밥반찬", [(salty, 0.9), (low, 0.5)], pref="짜지 않게")[0] == "t:l"
    # 꾸밈말('무선')만 맞는 다른 품목(청소기)은 품목 말('마우스', 영문 mouse 포함)이 맞는 후보보다 뒤로
    vac = _food("v", "무선 스틱 청소기", "가전", 333900, "")
    mouse = _food("m", "Logitech MX Master 3S Wireless Mouse", "주변기기", 99000, "")
    got = CodeRanker().rank(UserProfile("u"), "무선 마우스", [(vac, 0.9), (mouse, 0.4)], 2)
    assert [pid for pid, _ in got] == ["t:m", "t:v"] and got[0][1].startswith("'마우스' 일치")
    # 모델 검색('맥북')에 다른 노트북은 '노트북' 별칭으로 맞은 걸로 치지 않고 대체품으로 뒤에
    mac = _food("mac", "Apple MacBook Air 13-inch M4", "", 999, "")
    gram = _food("gram", "엘지 노트북 그램 15.6", "", 2099000, "")
    # 넓은 별칭('갈비탕'→'탕')으로만 맞으면 '일치'가 아니라 '관련'
    gom = _food("gom", "한우 곰탕 600g", "", 9000, "")
    galbi = _food("galbi", "사미헌 갈비탕", "", 12000, "")
    got = dict(CodeRanker().rank(UserProfile("u"), "갈비탕", [(gom, 0.9), (galbi, 0.5)], 2))
    assert got["t:galbi"].startswith("'갈비탕' 일치") and got["t:gom"].startswith("'갈비탕' 관련")
    got = CodeRanker().rank(UserProfile("u"), "맥북", [(gram, 0.9), (mac, 0.5)], 2)
    assert [pid for pid, _ in got] == ["t:mac", "t:gram"]
    assert got[0][1].startswith("'맥북' 일치") and got[1][1].startswith("같은 종류의 비슷한 상품")


def test_term_in_matches_english_only_at_word_start():
    from services.recommendation.pipeline import term_in
    assert not term_in("apple", "the thigh-napples")          # 단어 중간은 아님
    assert term_in("apple", "apple airpods pro 2") and term_in("apple", "airpods by apple")
    assert term_in("rtx", "msi mag codex rtx5060") and term_in("macbook", "macbooks pro")  # 뒤는 열려 있음
    assert term_in("반찬", "밥반찬 세트")                        # 한글은 포함 비교
    assert not term_in("tuf", "puma tuff terra sd") and term_in("tuf", "asus tuf a14")  # 뒤에 영문자 붙으면 다른 말
    # '~용'은 그 브랜드 제품이 아님
    assert not term_in("apple", "anker maggo power bank for apple watch")
    assert not term_in("macbook", "usb-c hub compatible with macbook pro")
    assert not term_in("맥북", "맥북용 파우치 13인치") and not term_in("아이폰", "아이폰 호환 충전기")
    assert term_in("맥북", "맥북 용량 512gb") and term_in("apple", "apple airpods pro 2 for apple watch")  # 다른 곳에 일치가 있으면 일치


def test_word_aliases_brand_vs_item():
    from services.recommendation.pipeline import word_aliases
    # 브랜드·모델은 품목 말 별칭을 안 씀, 품목 말은 별칭(브랜드 포함) 그대로
    assert "마우스" not in word_aliases("로지텍") and "logitech" in word_aliases("로지텍")
    assert "운동화" not in word_aliases("나이키") and "노트북" not in word_aliases("맥북")
    assert "갈비탕" in word_aliases("해장국") and "nike" in word_aliases("운동화") and "mouse" in word_aliases("마우스")


def test_live_fallback_keywords(monkeypatch):
    from services.recommendation.live_fallback import extract_search_keywords
    assert extract_search_keywords("무가당 땅콩버터")[0] == "무가당 땅콩버터"
    assert extract_search_keywords("무가당") == []  # 수식어만으로는 검색하지 않음


def test_allergen_false_friends_not_flagged():
    """'Buckwheat flour'는 밀, 'cocoa butter'는 우유가 아님. 괄호로 따로 적힌 알레르기는 그대로 잡음."""
    soba = CollectedProduct.from_dict({"source": "t", "source_listing_id": "soba", "name": "메밀면",
                                       "ingredients_raw": "Buckwheat flour 100%"})
    choco = CollectedProduct.from_dict({"source": "t", "source_listing_id": "choco", "name": "다크",
                                        "ingredients_raw": "Cocoa mass, cocoa butter, sugar"})
    milky = CollectedProduct.from_dict({"source": "t", "source_listing_id": "milky", "name": "쿠키",
                                        "ingredients_raw": "밀가루(밀), 버터(우유)"})
    assert assess(soba, UserProfile.from_dict({"user_id": "u", "allergens": ["wheat"]})).safe
    assert not assess(soba, UserProfile.from_dict({"user_id": "u", "allergens": ["buckwheat"]})).safe
    assert assess(choco, UserProfile.from_dict({"user_id": "u", "allergens": ["milk"]})).safe
    assert not assess(milky, UserProfile.from_dict({"user_id": "u", "allergens": ["milk"]})).safe


def test_torch_threads_default_avoids_oversubscription():
    """#67: all cores made MiniLM 8x slower (14 threads 34/s vs 4 threads 268/s)."""
    assert torch_threads(cpu_count=14, env="") == 4
    assert torch_threads(cpu_count=4, env="") == 2
    assert torch_threads(cpu_count=1, env="") == 1
    assert torch_threads(cpu_count=14, env="8") == 8
    with pytest.raises(ValueError):
        torch_threads(cpu_count=14, env="0")


def test_condition_unknown_is_accepted_and_not_treated_as_used():
    p = CollectedProduct.from_dict(dict(source="demo", source_listing_id="u", name="상태 미표시 상품", condition="unknown"))
    assert p.condition == "unknown" and not p.is_used
    with pytest.raises(ContractError):
        CollectedProduct.from_dict(dict(source="demo", source_listing_id="r", name="리퍼", condition="refurbished"))
