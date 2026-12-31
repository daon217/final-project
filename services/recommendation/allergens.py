"""알레르기 판정 (규칙 기반). 랭커는 여기를 통과한 상품만 봅니다.

알레르기마다 4단계로 판정한다: 함유(contains) > 혼입 가능(may_contain) > 확인 불가(unknown) > 감지 안 됨(not_detected).
판정은 '놓치지 않기'가 우선이라, 애매하면 더 나쁜 단계로 기웁니다. '감지 안 됨'은 안전하다는 보장이 아니다.
"""
from __future__ import annotations

import html
import re
import unicodedata
from functools import lru_cache

from .contracts import CollectedProduct, SafetyVerdict, UserProfile
from .label_gate import SOFT, SOFT_WORD, join_soft, review

CONTAINS, MAY_CONTAIN, UNKNOWN, NOT_DETECTED = "contains", "may_contain", "unknown", "not_detected"

# 코드 -> (표시 이름, 동의어/파생 성분). 한글은 2글자 이상이면 부분 문자열로, 1글자는 성분 단어 전체가 같을 때만 매칭.
# 영문은 낱말의 앞이나 뒤에 붙으면 매칭('wheatflour', 'skimmilk'). 검색어에서 뺄 말(focus_query)로도 쓴다. 나머지 영문은 _WORDS.
ALLERGENS: dict[str, tuple[str, list[str]]] = {
    "egg": ("알류", ["알류", "계란", "달걀", "난백", "난황", "전란", "메추리알", "오리알", "egg"]),
    "milk": ("우유", ["우유", "원유", "유청", "유당", "분유", "탈지분유", "전지분유", "버터", "치즈", "크림", "카제인",
                      "연유", "요거트", "요구르트", "밀크", "유크림", "유단백", "milk", "whey", "casein", "lactose",
                      "dairy", "butter", "cheese", "cream", "yogurt", "yoghurt"]),
    "buckwheat": ("메밀", ["메밀", "buckwheat"]),
    "peanut": ("땅콩", ["땅콩", "피넛", "낙화생", "peanut"]),
    "soy": ("대두", ["대두", "콩", "두유", "두부", "간장", "된장", "레시틴(대두)", "대두레시틴", "soy", "soybean"]),
    "wheat": ("밀", ["밀", "밀가루", "소맥", "소맥분", "글루텐", "밀전분", "통밀", "wheat", "gluten"]),
    "mackerel": ("고등어", ["고등어", "mackerel"]),
    "crab": ("게", ["게", "게살", "꽃게", "대게", "크랩", "갑각류", "crab"]),
    "shrimp": ("새우", ["새우", "건새우", "새우젓", "쉬림프", "갑각류", "shrimp", "prawn"]),
    "pork": ("돼지고기", ["돼지고기", "돈육", "돼지", "포크", "라드", "젤라틴(돼지)", "pork"]),
    "peach": ("복숭아", ["복숭아", "황도", "백도", "peach"]),
    "tomato": ("토마토", ["토마토", "케첩", "케찹", "tomato"]),
    "sulfite": ("아황산류", ["아황산", "메타중아황산", "이산화황", "sulfite", "sulphite"]),
    "walnut": ("호두", ["호두", "walnut"]),
    "chicken": ("닭고기", ["닭고기", "계육", "닭", "치킨", "chicken"]),
    "beef": ("쇠고기", ["쇠고기", "소고기", "우육", "beef"]),
    "squid": ("오징어", ["오징어", "연체류", "squid", "calamari"]),
    # 갑각류와 조개류·연체류를 모두 뜻한다(2026-12-28 사용자 결정). 따로 코드가 있는 새우·게·오징어·문어는 _INCLUDES 로 묶는다.
    "shellfish": ("조개류", ["조개", "굴", "굴소스", "전복", "홍합", "바지락", "가리비", "모시조개", "소라", "골뱅이", "관자",
                             "바닷가재", "랍스터", "로브스터", "가재", "크릴", "갑각류", "연체류",
                             "oyster", "clam", "mussel", "abalone", "scallop", "lobster", "shellfish"]),
    "pine_nut": ("잣", ["잣", "pine nut"]),
    # 표시 대상 19종 밖이지만 자주 보고되는 식품 알레르기(확장·모바일 선택 항목과 같은 코드).
    "almond": ("아몬드", ["아몬드", "almond"]),
    "cashew": ("캐슈넛", ["캐슈", "cashew"]),
    "pistachio": ("피스타치오", ["피스타치오", "pistachio"]),
    "hazelnut": ("헤이즐넛", ["헤이즐넛", "개암", "hazelnut"]),
    "macadamia": ("마카다미아", ["마카다미아", "macadamia"]),
    "sesame": ("참깨", ["참깨", "깨", "참기름", "깨소금", "세서미", "sesame"]),
    "kiwi": ("키위", ["키위", "참다래", "kiwi"]),
    "banana": ("바나나", ["바나나", "banana"]),
    "apple": ("사과", ["사과", "apple"]),
    "mango": ("망고", ["망고", "mango"]),
    "salmon": ("연어", ["연어", "salmon"]),
    "tuna": ("참치", ["참치", "다랑어", "tuna"]),
    "octopus": ("문어·낙지", ["문어", "낙지", "주꾸미", "쭈꾸미", "연체류", "octopus"]),
    "lamb": ("양고기", ["양고기", "lamb", "mutton"]),
    "celery": ("셀러리", ["셀러리", "샐러리", "celery"]),
    "mustard": ("겨자", ["겨자", "머스타드", "머스터드", "mustard"]),
    "corn": ("옥수수", ["옥수수", "콘시럽", "corn"]),
    # 묶음 코드. 개별 코드가 없는 생선·견과만 여기 적고, 있는 것은 _INCLUDES 로 묶는다.
    "fish": ("생선", ["생선", "어육", "어묵", "멸치", "명태", "황태", "anchov", "tilapia", "haddock", "pollock", "sardine"]),
    "tree_nut": ("견과류", ["견과", "피칸", "브라질너트", "pecan"]),
    # FDA 는 2025-01 부터 코코넛을 견과 목록에서 뺐다([QA5] C.7, [FAQ]). tree_nut 에 넣지 않고 따로 고르게 한다.
    "coconut": ("코코넛", ["코코넛", "코프라", "coconut", "copra"]),
}

# 사용자가 고른 코드 -> 함께 걸리는 코드.
_INCLUDES = {
    "shellfish": ("shrimp", "crab", "squid", "octopus"),
    "fish": ("mackerel", "salmon", "tuna"),
    "tree_nut": ("walnut", "almond", "cashew", "pistachio", "hazelnut", "macadamia", "pine_nut"),
}

# 클라이언트(확장·모바일·회원 프로필)와 백엔드 allergens_declared 는 'soybean' 을 쓴다. 내부 코드는 'soy'.
# 수집기는 아황산류를 예전 계약대로 'sulfites'로 보낼 수 있다.
CODE_ALIASES: dict[str, str] = {"soybean": "soy", "pinenut": "pine_nut", "treenuts": "tree_nut", "treenut": "tree_nut", "sulfites": "sulfite", "sulphite": "sulfite", "sulphites": "sulfite"}
_CODE_KEY = re.compile(r"[\s\-]+")


def normalize_code(value: object) -> str | None:
    """구조화된 알레르기 코드(또는 표시 이름)를 내부 코드로. 모르는 값이면 None.

    allergens_declared 는 '코드 목록'이므로 글자 매칭(detect)에 넣지 않고 여기서 직접 판정한다.
    (detect 의 동의어에는 'shellfish'·'pine_nut' 같은 코드 철자가 없어 놓친다 — #59)
    """
    if not isinstance(value, str):
        return None
    key = _CODE_KEY.sub("_", value.strip().lower())
    key = CODE_ALIASES.get(key.replace("_", ""), CODE_ALIASES.get(key, key))
    if key in ALLERGENS:
        return key
    for code, (label, _) in ALLERGENS.items():
        if value.strip() == label:
            return code
    return None


# '콩'은 대두 외에 강낭콩·완두콩 등도 있지만, 표시상 혼동 위험이 커서 대두로 간주(안전 쪽).
_SPLIT = re.compile(r"[,，、/·\n;]+")
# 성분 조각 앞의 표 머리말과 뒤의 '함유' 같은 말(#65): '원재료명: 게'·'밀 함유'가 한 글자 알레르기 '게'·'밀'과 안 맞던 문제.
_HEADER = re.compile(r"^\s*(?:원재료\s*명?(?:\s*및\s*함량)?|원료\s*명|성분|알레르기(?:\s*유발\s*물질)?(?:\s*정보|\s*표시)?|"
                     r"ingredients?|allergens?|contains)\s*[:：]\s*", re.I)
_SUFFIX = re.compile(r"(?<!\s)\s*(?:함유|포함|들어\s*있음|사용)\s*$")


def _clean_token(token: str) -> str:
    return _SUFFIX.sub("", _HEADER.sub("", token)).strip(" .:-")
_PAREN = re.compile(r"[()\[\]{}]")
_CROSS_HINT = re.compile(r"(같은|동일한?)\s*(제조)?\s*(시설|공장|라인)|혼입(?:\s*가능)?|(?:본|이)\s*제품은|cross[- ]?contact|may contain", re.I)


def split_ingredients(raw: str | None) -> list[str]:
    """'밀가루, 설탕, 유청분말(우유), 쇼트닝(대두유)' -> 괄호 안 포함 평탄화한 성분 목록."""
    if not raw:
        return []
    text = _PAREN.sub(",", re.sub(r"[^\S\n]+", " ", raw))
    items = []
    for part in _SPLIT.split(text):
        if part := _clean_part(part):
            items.append(part)
    return items


@lru_cache(maxsize=16384)
def _clean_part(part: str) -> str:
    return _clean_token(re.sub(r"(?<!\d)\d+(\.\d+)?\s*%", "", part))


# 알레르기 단어를 품고 있지만 그 알레르기와 무관한 성분 (5차 실험에서 발견한 오탐).
# 예: '메밀가루' 안의 '밀가루', '코코아버터' 안의 '버터'. 원재료 표시에 '(우유)' 처럼 따로 적혀 있으면 그건 그대로 잡힘.
_FALSE_FRIENDS: dict[str, tuple[str, ...]] = {
    "milk": ("코코아버터", "카카오버터", "땅콩버터", "피넛버터", "아몬드버터", "시어버터", "쉐어버터",
             "코코넛밀크", "코코넛크림", "아몬드밀크", "오트밀크", "귀리밀크", "라이스밀크", "cocoabutter",
             "coconutmilk"),
    "wheat": ("메밀",),
    "apple": ("파인애플", "pineapple"),
    "mango": ("망고스틴",),
}

# --- 글자 정리: 판정 전에 여기서 한 번만 한다 ------------------------------------------------
_INVISIBLE = "[\u0000-\u0008\u000e-\u001f\u007f-\u0084\u0086-\u009f\u00ad\u034f\u061c\u115f\u1160\u180b-\u180e\u200b-\u200f\u202a-\u202e\u2060-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0\ufff9-\ufffb]"
_INSIDE_WORD = re.compile(rf"(?<=[^\W\d_]){_INVISIBLE}+(?=[^\W\d_])")
_OUTSIDE_WORD = re.compile(_INVISIBLE)
_IN_WORD_SUPER = re.compile(r"(?<=[a-z])[\u2071\u207f\u02b0-\u02b8\u1d43-\u1d5b](?=[a-z])", re.I)  # 'm\u2071lk'
_LATIN_WORD = re.compile(r"[a-z][a-z\u0300-\u036f]*", re.I)
_LATIN = re.compile("[a-z]", re.I)
_ACCENT = re.compile("[\u0300-\u036f]")
_BULLETS = {ord(c): "\ue001" for c in "·•‣‧∙⋅・ㆍ･"}
_CHARS = {ord(c): "\n" for c in "\r\v\f\x85\u2028\u2029"} | {0xe001: "?"} | {
    ord(c): "-" for c in "‐‑‒–—―−⁃⸺⸻﹘﹣－"} | {ord(c): "'" for c in "’‘ʼ＇`´"} | {ord("_"): " ", ord("\t"): " ", ord(SOFT): "-"}
_TAG_BREAK = re.compile(r"</?(?:br|p|div|li|ul|ol|tr|td|th|table)(?:\s[^<>]{0,200})?/?>", re.I)
_TAG_INLINE = re.compile(r"</?(?:b|i|u|em|strong|span|sup|sub|font|a)(?:\s[^<>]{0,200})?>", re.I)
# 영어 성분표에 그대로 쓰는 외래어. 이 밖에 악센트가 붙은 낱말이 있으면 영어가 아닌 언어로 본다.
_LOANWORDS = set("creme fraiche pinon pinons pignolia jalapeno jalapenos habanero habaneros acai puree pureed purees saute sauteed cafe gruyere "
                 "brulee pate mate rose entree souffle consomme flambe comte pina provencal chevre nicoise frappe maitre halloumi "
                 "bechamel anejo cotija poblano creole nestle haagen dazs".split())
# 구두점 사이에 아무 말도 없는 자리: ', ,' '()' ', .' 맨 앞의 ','. 이름이 빠진 것이다. 줄 앞의 글머리표(\ue001)는 자리를 나누지 않는다
_BLANK = re.compile(r"(?:^|[,;:!(\[{|\ue001])[\s*†‡®™©°#\"'-]*(?:[,;:!)\]}|]|\.(?!\d))|\ue001\s*\ue001|\.\s*[,;:]")
_LONG_ENTITY = re.compile(r"&#[0-9]{8,};?")  # html.unescape 가 아주 긴 수에서 예외를 낸다
_UNTRUSTED = re.compile(f"[\u202a-\u202e\u2066-\u2069\ue000-\ue003{SOFT}]")  # 보이는 순서와 저장된 순서가 다를 수 있는 글자, 여기와 medicine.py 에서 표시로 쓰는 글자


@lru_cache(maxsize=2048)
def _clean(text: str) -> tuple[str, bool]:
    """(정리한 글, 글자를 믿을 수 없는지). 대소문자는 근거 문구로 보여 주려고 남긴다.

    줄 끝 붙임표와 낱말 속의 보이지 않는 글자는 원래 있던 붙임표('stone-ground')와 다르다. 아는 낱말이 되면 여기서 잇고,
    안 되면 SOFT 로 남겨 _codes 가 이은 꼴과 띄운 꼴을 모두 본다."""
    text = html.unescape(_LONG_ENTITY.sub("\ufffd", text))
    odd = bool(_UNTRUSTED.search(text) or _IN_WORD_SUPER.search(text))
    text = _TAG_INLINE.sub("", _TAG_BREAK.sub("\n", text)).translate({ord(SOFT): "-"})
    text = _OUTSIDE_WORD.sub("", _INSIDE_WORD.sub("\ue000", text.replace("\r\n", "\n"))).translate(_CHARS).translate(_BULLETS)
    if not text.isascii():
        text = "".join(" " if unicodedata.decomposition(c).startswith("<super>") else c for c in text)  # 'tofu™' -> 'tofuTM' 방지
        text = unicodedata.normalize("NFKD", text)
        odd |= any(_ACCENT.search(word) and _ACCENT.sub("", word).lower() not in _LOANWORDS for word in _LATIN_WORD.findall(text))
        text = unicodedata.normalize("NFC", _ACCENT.sub("", text)).translate(_CHARS | {0xe001: "\ue001"}).translate(_BULLETS)
    odd |= bool(_BLANK.search(text.strip()))
    text = re.sub(r"[^\S\n]+", " ", text.replace("\ue001", ","))
    text = re.sub(r" ?\n[ \n]*", "\n", text).strip()
    text = re.sub(r"(?<=[^\W\d_])(?:-\n|\ue000)(?=[^\W\d_])", SOFT, text)
    return SOFT_WORD.sub(join_soft, text), odd


# --- 영문 이름: 낱말 전체가 같을 때만 매칭한다(복수형 허용). 쉼표로 나눈다. 빈칸은 없어도, 줄바꿈이나 붙임표여도 같다. ---
# 확인한 자료에 따라 표를 나눈다(2026-12-28 에 원문을 읽고 확인).
# _FDA_WORDS: 아래 미국 공식 자료에 그 이름이 적혀 있는 것.
#   [LAW] 21 U.S.C. 321(qq)·343(w): 주요 알레르기 9종(우유, 달걀, 생선, 갑각류, 견과, 밀, 땅콩, 대두, 참깨)
#         https://www.law.cornell.edu/uscode/text/21/321
#   [QA5] FDA, Questions and Answers Regarding Food Allergens (Edition 5), 2025-01  https://www.fda.gov/media/117410/download
#   [FAQ] FDA, FAQ: Food Allergen Labeling Guidance for Industry, 2026-10-29
#         https://www.fda.gov/food/food-allergensgluten-free-guidance-documents-regulatory-information/frequently-asked-questions-food-allergen-labeling-guidance-industry
#   [CFR] 21 CFR 101.4 성분 이름  https://www.law.cornell.edu/cfr/text/21/101.4
#   [SFL] FDA, The Seafood List, 2026-08-12  https://www.hfpappexternal.fda.gov/scripts/fdcc/index.cfm?set=SeafoodList
#   [343i] 21 U.S.C. 343(i)(2), 21 CFR 101.22(a)(2)·(h)(1)·(k)(2): spices·flavorings·colorings 는 속 성분을 적지 않아도 된다
#         https://www.law.cornell.edu/uscode/text/21/343  https://www.law.cornell.edu/cfr/text/21/101.22
# _FARE_WORDS: FARE 의 알레르기별 'Avoid foods that contain ...' 목록에 적힌 것
#         https://www.foodallergy.org/living-food-allergies/food-allergy-essentials/common-allergens (milk, egg, peanut, tree-nut, soy, wheat, fish, shellfish, sesame)
# _WORDS: 위 자료에서 확인하지 않고 보탠 별칭(일반 지식). 일부는 FARE 에도 있다. FARRP 는 별칭 목록 쪽을 열지 못해 확인하지 못했다.
# ALLERGENS 의 영문 이름 중 9종의 이름과 견과 이름은 [LAW]·[QA5], 나머지는 일반 지식이다.
# FDA 주요 알레르기의 shellfish 는 갑각류뿐이다. 조개류·연체류까지 넣은 것은 2026-12-28 사용자 결정이다.
_FDA_WORDS: dict[str, str] = {
    "egg": "ovalbumin",  # [QA5] C.4. 오리알 등 다른 새의 알도 달걀로 본다(C.3)
    "milk": "caseinate, colostrum",  # [QA5] D.5·E.4, [CFR] (d). 염소·양 등 되새김동물의 젖도 우유로 본다(C.1)
    "wheat": "semolina, durum, spelt, einkorn, emmer, khorasan, triticale, triticum, "  # [QA5] C.9
             "macaroni, spaghetti, vermicelli",  # 21 CFR 139.110. 쌀 등으로 만든 것은 _LOOKALIKES 에서 뺀다
    "walnut": "heart nut",  # 여기부터 pine_nut 까지 [QA5] 표 1
    "hazelnut": "filbert",
    "macadamia": "bush nut",
    "tree_nut": "brazil nut",
    "pine_nut": "pinon",
    # [LAW], 나머지 [SFL]. '-fish' 로 끝나는 이름은 _FISH 가 통째로 잡는다
    "fish": "bass, flounder, cod, anchovy, halibut, trout, herring, snapper, grouper, mahi, mahi mahi, eel, perch, carp, turbot, bonito, swai, "
            "barramundi, hake, whiting, plaice, shad, smelt, sturgeon, shark, marlin, pompano, mullet, pilchard, sprat, basa, cobia, escolar, "
            "wahoo, skate, croaker, pomfret, barracuda, scad, saury, capelin, eulachon, amberjack, hoki, porgy, bream, corvina, trevally, "
            "snook, kingklip, walleye, pike, pickerel, menhaden, burbot, lingcod, rockcod, orange roughy, john dory, conger, yellowtail, sole, "
            "char, ling, drum",
    "tuna": "albacore, skipjack, yellowfin",
    "shrimp": "sea bob",
    "shellfish": "crayfish, crawfish, langostino, barnacle, krill, yabby, "  # 갑각류
                 "cockle, whelk, conch, periwinkle, geoduck, quahog, cuttlefish, snail, limpet",  # 연체류
}
_FARE_WORDS: dict[str, str] = {
    "egg": "yolk, vitellin, apovitellin, ovovitellin, ovomucin, avidin, surimi, simplesse",
    "milk": "lactulose, tagatose, pudding, recaldent, simplesse, lactic acid starter culture",
    "peanut": "mandelona",  # 'nut meat'·'beer nuts'·'artificial nuts' 는 아래 묶음 이름으로 걸린다
    "wheat": "cereal extract, cracker meal, pasta, flour, matza",  # 밀이 아닌 가루는 _LOOKALIKES 에서 뺀다
    "sesame": "tahina, tehina, benniseed, sesamol, sesemolina, sesamum, sim sim, til",
    "tree_nut": "butternut, chinquapin, ginkgo nut, nangai nut",
    "pine_nut": "pignon, pinyon",
    "fish": "scrod",
    "shrimp": "crevette",
    "shellfish": "ecrevisse, langouste, moreton bay bug, tomalley, cherrystone, littleneck, lapas, opihi, turban shell, sea cucumber, sea urchin",
}
_WORDS: dict[str, str] = {
    "egg": "albumen, albumin, ovomucoid, lysozyme, meringue, mayonnaise, mayo, aioli, custard, hollandaise, bearnaise, livetin, ovoglobulin, ovotransferrin, conalbumin",
    "milk": "ghee, kefir, curd, lactalbumin, lactoglobulin, lactoferrin, paneer, custard, half and half, half & half, half n half, "
            "dulce de leche, creme fraiche, gelato, sherbet, white chocolate, white baking chocolate, cheddar, mozzarella, parmesan, parmigiano, ricotta, feta, "
            "gouda, brie, camembert, provolone, gruyere, mascarpone, pecorino, romano, asiago, havarti, colby, monterey jack, pepper jack, "
            "queso, halloumi, gorgonzola, roquefort, stilton, emmental, quark, bechamel, alfredo, hollandaise, "
            "creme, comte, tres leches, emmentaler, bearnaise, skyr, burrata, manchego, fontina, grana padano, crema, labneh, chevre, fromage, cotija, muenster, edam, neufchatel, taleggio, jarlsberg, raclette",
    "buckwheat": "soba, kasha",
    "peanut": "ground nut, monkey nut, goober, arachis, earth nut, arachide, cacahuate",
    "soy": "tofu, edamame, tempeh, miso, natto, tamari, shoyu, okara, yuba, textured vegetable protein, tvp, kinako, bean curd, glycine max, soja",
    "wheat": "farro, farina, kamut, bulgur, bulghur, couscous, seitan, freekeh, graham, matzo, matzoh, matzah, panko, bread crumb, "
             "atta, maida, gliadin, orzo, sooji, suji",
    "pork": "porcine, ham, bacon, lard, prosciutto, pancetta, pepperoni",
    "tomato": "ketchup, catsup, marinara, passata",
    "sulfite": "sulfur dioxide, sulphur dioxide, e220, e221, e222, e223, e224, e225, e226, e227, e228, e 220, e 221, e 222, e 223, e 224, e 225, e 226, e 227, e 228",
    "beef": "veal, bovine",
    "apple": "cider",
    "shellfish": "crawdad, langoustine, crustacean, crustacea, mollusk, mollusc, escargot, bivalve, cephalopod, calamar, octopi",
    "shrimp": "scampi",
    "squid": "calamar",
    "octopus": "octopi",
    "pine_nut": "pignoli, pignolia",
    "almond": "marzipan, frangipane, amaretto",
    "hazelnut": "gianduja, gianduia, praline, nutella, cobnut",
    "sesame": "tahini, halva, halvah, gomasio, gomashio, hummus, benne, benne seed, gingelly, ajonjoli, sesamolina",
    "fish": "katsuobushi, dashi, surimi, imitation crab, caviar, tobiko, masago, ikura, unagi, hamachi, worcestershire, isinglass, branzino, "
            "pollack, pangasius, roe, nuoc mam, nam pla, lutefisk, kipper, gravlax, sockeye",
    # FDA 가 2025-01 에 목록에서 뺀 견과. 계속 잡기로 했다(2026-12-28 사용자 결정). palm nut, shea nut, lichee nut 은 아래 묶음 이름으로 걸린다.
    "tree_nut": "chestnut, beech nut, hickory nut, pili nut",
    "salmon": "lox, gravlax, sockeye",
    "tuna": "ahi",
    "peach": "nectarine",
    "banana": "plantain",
    "corn": "maize, polenta, hominy, masa, grit",
    "celery": "celeriac",
    "mustard": "dijon",
}
_TABLES = (_FDA_WORDS, _FARE_WORDS, _WORDS)
_FISH = r"(?!(?:shell|cray|craw|cuttle|jelly|star|gold|sel)fish)[a-z]+fish"

# 이름만 비슷한 영문 성분. 이 표현을 지우고 다시 찾는다(옆에 진짜 성분이 따로 있으면 그건 잡힌다).
_PLANT = (r"(?:oat|soya?|almond|coconut|rice|cashew|hazelnut|macadamia|walnut|pistachio|pea|peanut|nut|quinoa|tiger\s*nut|"
          r"(?:hemp|flax|sunflower|sesame|pumpkin|chia)(?:\s*seed)?)")
_GRAIN = (r"(?:buck\s*wheat|rice|almond|coco\s*nut|corn|maize|oat|potato|tapioca|cassava|manioc|yuca|chick\s*pea|garbanzo|gram|besan|soya?(?:\s*bean)?|"
          r"quinoa|sorghum|jowar|millet|teff|amaranth|arrowroot|pea|lentil|bean|banana|plantain|nut|flax(?:\s*seed)?|linseed|hemp|sunflower|"
          r"pumpkin|lupine?|yam|konjac|taro|barley|rye|masa|sesame|fava|mung|urad|chia|cricket|coffee|cocoa|apple|mushroom|mustard|psyllium|peanut|walnut|hazelnut|chestnut|glass|cellophane|"
          r"acorn|carob|guar|mesquite|legume|lotus\s*root|cashew|pecan|pistachio|macadamia)")
_LOOKALIKES: dict[str, str] = {
    "egg": r"egg\s*plants?",
    # 'almond milk chocolate'·'almond butter cookies'는 진짜 우유·버터일 수 있어 지우지 않는다
    # 'hazelnut cream'·'potato cream soup'에는 진짜 크림이 흔해, 크림은 식물성 제품이 있는 원료만 지운다
    "milk": rf"(?:{_PLANT}\s*(?:milk|butter|creamer|yogh?urt)|(?:coco\s*nut|oat|soya?|almond|cashew)\s*cream)s?(?![a-z])"
            r"(?!\s*(?:choc|cook|cake|pie|toffee|croissant|shortbread|biscuit))|"
            r"(?:cocoa|cacao|shea|mango|kokum|apple|cookie|body)\s*butter|butter\s*(?:nut|fish|fly|cup|ball|head|beans?|lettuce)[a-z]*|"
            r"cream of (?:tartar|coconut)|creamy|cream soda|milk\s*(?:thistle|fish|weed)",
    "wheat": rf"{_GRAIN}\s*(?:starch|bran|protein|seed|kernel|meal|malt)?\s*(?:flour|pasta|macaroni|spaghetti|vermicelli)s?|buck\s*wheat|corn gluten|"
             r"(?:pasta|spaghetti|macaroni)\s*sauces?|spaghetti\s*squash",
    "sesame": r"'\s?til",
    "corn": r"soy(?:a|bean)?\s*grits?|peppercorns?|acorns?|unicorns?|corned|corn(?:er|ish|ichon|flower)[a-z]*",
    "apple": r"pine\s*apples?|applewood|applegate|snapple",
    "mango": r"mangosteens?",
    "crab": r"crab\s*apples?",
    "beef": r"beefsteak tomato(?:es)?",
    "pork": r"(?:turkey|beef|chicken|duck)\s+(?:bacon|ham|pepperoni)",
    "tree_nut": r"water\s*chest\s*nuts?|butter\s*nut\s*(?:squash|pumpkin)",
    "shellfish": r"(?:king\s*)?oyster\s*(?:mushrooms?|crackers?)|scalloped|clam\s*shells?|lobster mushrooms?",
    "fish": r"(?:shell|cray|craw|cuttle|jelly|star|gold)\s*fish|pike place|sharks?\s*(?:bites|gumm)[a-z]*|"
            r"char\s*(?:siu|sui|grill|broil)[a-z]*|drum\s*(?:dried|roasted|chilled|sticks?|wheat|mets?)|(?:chicken|turkey) drums?|ling\s*(?:zhi|berr)[a-z]*",
}

_LOOKALIKES |= {code: _LOOKALIKES["fish"] for code in _INCLUDES["fish"]}  # 묶음 이름 'fish' 로도 걸리는 코드

# 묶음 이름만 적힌 표시('Contains: Tree Nuts'). 어느 것인지 모르므로 그 묶음의 코드를 모두 함유로 본다.
_TREE_NUTS = ("tree_nut", *_INCLUDES["tree_nut"])
# '~ nuts' 이지만 이름이 따로 있어 '견과류 전체' 표시가 아닌 것. 'ground nuts' 는 땅콩일 수도 간 견과일 수도 있어 넣지 않는다
_NAMED_NUTS = "".join(rf"(?<!{n}\s)" for n in (
    "tree", "pine", "pinon", "bush", "macadamia", "cashew", "pistachio", "almond", "brazil", "pecan", "soy", "corn", "tiger", "kola", "cola",
    "betel", "monkey", "hazel", "wal", "pea", "coco", "chest", "beech", "hickory", "pili", "ginkgo", "grape", "heart", "earth",
    "chinquapin", "nangai", "dough", "butter", "cob"))
_GROUPS = (
    (r"tree\s*nut", _TREE_NUTS),
    (_NAMED_NUTS + r"nut(?:\s*meat)?", _TREE_NUTS + ("peanut",)),
    (r"fish", ("fish", *_INCLUDES["fish"])),
    (_FISH, ("fish",)),
    (r"shell\s*fish|crustacean?", ("shrimp", "crab")),
    (r"mollus[ck]|cephalopod", ("squid", "octopus")),
)
# FARE 가 '들어 있을 수 있다(sometimes)'고 한 것(키토산은 보탠 것). 함유라고 할 수 없어 확인 불가로 둔다.
_SOMETIMES: dict[str, str] = {
    "shellfish": "glucosamine, chitosan, surimi, bouillabaisse, fish stock, fish sauce, seafood",
    "fish": "seafood, bouillabaisse, caponata, collagen, docosahexaenoic, dha", "pine_nut": "pesto", "walnut": "pesto",
    "tree_nut": "pesto, shea, lychee, lichee, ginkgo, apricot kernel, peach kernel, plum kernel, cherry kernel, apricot seed, peach seed, plum seed, cherry seed",
    "soy": "vegetable protein, textured vegetable, bean paste, bean flour, bean sprout, fermented bean, fermented black bean",
    "corn": "beer, ale, vodka, whiskey, whisky",  # 9종 밖은 원료를 밝힐 의무가 없다. 첨가물·당류는 known_words.ORIGINS 에 있다
    "wheat": "vegetable protein, bean paste, fermented bean, fermented black bean, miso, beer, ale",
}
# FDA 주요 알레르기 9종([LAW]). 이름을 적을 의무가 있어, 속 성분을 밝히지 않는 말(_UNDISCLOSED)이 있어도 판정을 바꾸지 않는다.
MAJOR = {"egg", "milk", "peanut", "soy", "wheat", "sesame", "shrimp", "crab", "fish", *_INCLUDES["fish"], *_TREE_NUTS}


def _names(table: dict[str, str], code: str) -> list[str]:
    return [n.strip() for n in table.get(code, "").split(",") if n.strip()]


def _word(pattern: str) -> str:
    # \b 는 한글도 낱말로 봐서 '우유milk' 를 놓친다
    return rf"(?<![a-z])(?:{pattern})(?:e?s)?(?![a-z])"


def _any_of(names: list[str]) -> str:
    # 'chest nut'·'cray fish' 처럼 nut·fish 앞을 띄운 것도 같은 이름이다
    names = [re.sub(r"(?<=[a-z])(?=(?:nut|fish)$)", " ", n) for n in names]
    return "|".join((n[:-1] + "(?:y|ie)" if n.endswith("y") else n).replace(" ", r"\s*") for n in names)


def _english_pattern(code: str) -> str:
    own = _any_of([s for s in ALLERGENS[code][1] if s.isascii()])
    parts = [rf"(?<![a-z])(?:{own})", rf"(?:{own})(?:e?s)?(?![a-z])"]
    if words := [n for table in _TABLES for n in _names(table, code)]:
        parts.append(_word(_any_of(words)))
    return "|".join(parts + [_word(g) for g, codes in _GROUPS if code in codes])


_ENGLISH = {code: re.compile(_english_pattern(code)) for code in ALLERGENS}
# 낱말마다 39번 찾지 않도록 몇 개씩 묶어 먼저 찾고, 걸린 묶음만 코드별로 본다
_BUNDLES = [(re.compile("|".join(_ENGLISH[code].pattern for code in codes)), codes) for codes in (tuple(ALLERGENS)[i::6] for i in range(6))]
_LOOKALIKE = {code: re.compile(rf"(?<![a-z])(?:{p})(?![a-z])") for code, p in _LOOKALIKES.items()}
_KOREAN = {code: ([s for s in names if len(s) == 1], [s for s in names if len(s) > 1 and not s.isascii()]) for code, (_, names) in ALLERGENS.items()}
_ANY_KOREAN = re.compile("|".join(re.escape(s) for one, many in _KOREAN.values() for s in one + many))
_SOMETIMES_RE = {code: re.compile(_word(_any_of(_names(_SOMETIMES, code)))) for code in _SOMETIMES}


@lru_cache(maxsize=16384)
def _codes(token: str) -> frozenset[str]:
    """정리한 성분 하나에서 찾은 알레르기 코드 전부. 부정 표현은 부르는 쪽이 먼저 지운다."""
    low = token.lower()
    found = set()
    bare = re.sub(rf"[\s{SOFT}-]", "", low)
    if not bare.isascii() and _ANY_KOREAN.search(bare):
        words = {bare, *low.split()}  # 한 글자 이름은 낱말 전체가 같을 때만('국산 밀')
        for code, (one, many) in _KOREAN.items():
            text = bare
            for friend in _FALSE_FRIENDS.get(code, ()):
                text = text.replace(friend, "")
            if any(s in text for s in many) or not words.isdisjoint(one):
                found.add(code)
    # 붙임표는 이름의 일부('half-and-half')일 수도, 잘린 자리('al-mond')일 수도 있다
    views = {low}
    if SOFT in low:
        views = {low.replace(SOFT, ""), low.replace(SOFT, " ")}
    if "-" in low:
        views = {view for v in views for view in (v.replace("-", " "), re.sub(r" ?- ?", "", v))}
    if " -" in low:  # 'white -chocolate' 는 한 이름이고 'almond -milk' 는 두 항목일 수 있다. 둘 다 본다
        views.update(part for v in (low.replace(SOFT, ""), low.replace(SOFT, " ")) for part in v.replace(" -", "\n").replace("-", " ").split("\n"))
    for view in views:
        if not _LATIN.search(view):
            continue
        for code in (code for bundle, codes in _BUNDLES if bundle.search(view) for code in codes if code not in found):
            if _ENGLISH[code].search(view) and (code not in _LOOKALIKE or _ENGLISH[code].search(_LOOKALIKE[code].sub(" , ", view))):
                found.add(code)
    return frozenset(found)


def clear_caches() -> None:
    """속도를 잴 때 쓴다."""
    _clean_part.cache_clear()
    _clean.cache_clear()
    review.cache_clear()
    _codes.cache_clear()


# --- 부정 표현: 정해 둔 문장과 전체가 똑같을 때만 지운다. 그 밖의 부정·의문 표현에 든 알레르기는 확인 불가다. ---
_NAME = (r"(?:milk|dairy|lactose|casein|whey|butter|cheese|eggs?|peanuts?|(?:tree[ -]?)?nuts?|soya?(?:[ -]?beans?)?|wheat|gluten|fish|"
         r"(?:crustacean )?shell[ -]?fish|crustaceans?|mollus[ck]s?|shrimps?|crabs?|sesame|sul(?:f|ph)ites?|corn|almonds?|cashews?|"
         r"walnuts?|pistachios?|hazelnuts?|macadamias?|pine[ -]?nuts?|buckwheat|pork|beef|chicken|tomato(?:es)?|mustard|celery|coconuts?)")
_DAIRY = r"(?:half ?(?:and|&|n) ?half|milk|butter|cream|cheese|yogh?urt|cheddar|mozzarella|parmesan)"
_EGG = r"(?:mayo(?:nnaise)?|eggs?)"
_ANIMAL = rf"(?:{_DAIRY}|{_EGG}|beef|chicken|pork|bacon|ham|pepperoni|fish|tuna|salmon|shrimp|crab)"
_ADDED = (r"(?:(?:artificial|added|synthetic) )*(?:(?:colou?r|flavou?r)(?:s|ings?)?|preservatives?|sweeteners?|sugars?|msg|gmos?|hormones|antibiotics)")


def _list_of(item: str) -> str:
    return rf"{item}(?:(?:, {item})*,? (?:and|or|nor|&) {item})?"


_CLAIM = re.compile(
    rf"(?:certified )?{_NAME}[ -]free(?:(?:,|,? (?:and|&))? {_NAME}[ -]free)*|"
    rf"(?:(?:this product |it )?(?:contains no|does not contain|doesn't contain|is free (?:from|of))|free (?:from|of)|made without|without|no)(?: any| added)? {_list_of(_NAME)}|"
    rf"made in an? {_NAME}[ -]free facility|(?:contains |made with )?no {_list_of(_ADDED)}", re.I)
# 'gluten-free flour' 의 가루는 밀이라고 할 수 없다. 식물성 대체품('vegan butter')은 진짜 우유라고 할 수 없다
_REPLACED = (r"(?:(?:gluten|wheat)[ -]free(?: (?:all[ -]purpose|baking|self[ -]rising|multi[ -]purpose))? (?:flours?|pasta|bread ?crumbs?|panko)|"
             # 'dairy-free' 는 유제품만, 'egg-free' 는 달걀만 부정한다. 'Dairy-Free Mayonnaise' 의 달걀은 들어 있다
             + "|".join(rf"{word}(?: (?:heavy|light|whipped|whipping|sour|shredded|sliced))* ?{food}(?: {food})*" for word, food in (
                 (r"(?:vegan|plant[ -]?based)", _ANIMAL), (r"(?:(?:dairy|milk)[ -]free|non[ -]?dairy)", _DAIRY), (r"(?:egg[ -]free|eggless)", _EGG))) + ")")
_SUBSTITUTED = re.compile(rf"(?<![a-z]){_REPLACED}(?![a-z])", re.I)
_DENIED = re.compile((
    rf"(?<![a-z])(?:{_REPLACED}|"
    rf"(?:non[ -]?)?{_NAME}(?:[ -]?free(?![ -]+(?:range|run|roam|graz|from|of))|less)|non[ -]?{_NAME}|"
    # 바로 뒤의 이름만 부정한다. 'No Sugar Added Milk Chocolate' 의 우유는 들어 있다
    rf"(?:no|not|never|without|zero|free (?:from|of)|[a-z]+n't)(?:[ -](?:any|added|real|actual|artificial|animal))*[ -]{_NAME}(?: (?:or|nor) {_NAME})*)(?![a-z])").replace("[ -]", f"[ {SOFT}-]"), re.I)
_CLAUSE = re.compile(r"([;!|\n]|\.(?=\s|$))")


def _denials(text: str) -> tuple[str, str, frozenset[str]]:
    """(부정 문장을 지운 글, 거기서 부정 표현에 든 이름까지 지운 글, 그렇게 지운 이름의 코드)."""
    parts = _CLAUSE.split(text)
    for i in range(0, len(parts), 2):
        if _CLAIM.fullmatch(parts[i].replace(SOFT, "-").strip()):
            parts[i] = ""
            if parts[i + 1:i + 2] == ["."]:
                parts[i + 1] = ""
    body = "".join(parts)
    denied: set[str] = set()

    def drop(match: re.Match) -> str:
        denied.update(_codes(match.group()))
        return " "

    return body, _DENIED.sub(drop, body), frozenset(denied)


# 상품명의 '~-free' 는 있다는 근거도 없다는 근거도 아니다. 판정은 성분표가 한다(2026-12-28 지시).
# 상품명 맨 앞, 구두점 뒤, 다른 인증 문구 뒤에 있을 때만 인정한다. '99% Dairy-Free' 처럼 다른 말이 붙으면 뜻을 알 수 없다.
_TITLE_FREE = re.compile(rf"(?<![a-z-])({_NAME})[ -]free(?![a-z-]|\s*[:=?/(\[{{<])", re.I)
_TITLE_LEAD = re.compile(r"(?:^|[,;|()\[\]!.&+]|- )\s*(?:(?:certified|organic|vegan|vegetarian|kosher|non-?gmo|all|natural|and|&|[a-z]+[ -]free),? )*$", re.I)
# 나머지 상품명에 부정어·조동사·의심하는 말이나 물음표가 있어도 뜻이 분명하지 않다
_TITLE_DOUBT = re.compile(r"\?|(?<![a-z])(?:no|not|non|nor|none|never|neither|without|cannot|[a-z]+n't|can|could|may|might|must|shall|should|will|would|"
                          r"almost|nearly|partially|previously|formerly|unverified|false|tbd|maybe|unlikely)(?![a-z])", re.I)
_TITLE_NOTE = re.compile(r"free(?:\s*[*†‡§¶#^~\u00b9\u00b2\u00b3\u2070-\u2079]|\d)", re.I)  # 각주가 붙은 말은 뜻을 알 수 없다. 'Dairy-Free¹'
_WHEAT_NAME = re.compile(r"(?<![a-z])(?:wheat|durum|spelt|einkorn|emmer|khorasan|kamut|triticale|farro|semolina|farina|sooji|suji|maida|bulgh?ur|seitan|freekeh)(?![a-z])", re.I)
_NOT_ABSENT = {"lactose", "gluten"}  # 유당이 없어도 우유이고, 글루텐이 없는 밀 전분도 있다


def _title(name: str, noted: bool) -> tuple[frozenset[str], frozenset[str], frozenset[str], frozenset[str]]:
    """정리한 상품명 -> (이름이 나온 코드, 확인할 수 없는 코드, 없다고 내세운 코드, 성분표에 있으면 어긋나는 코드).
    noted: '~-free' 에 각주가 붙어 있다."""
    def codes(names) -> frozenset[str]:
        return frozenset().union(*map(_codes, names))

    claims = [(m[1].lower(), bool(_TITLE_LEAD.search(name[:m.start()]))) for m in _TITLE_FREE.finditer(name)]
    claimed = codes(claim for claim, _ in claims)
    _, plain, denied = _denials(_SUBSTITUTED.sub(" , ", name))
    found = _codes(plain)
    replaced = codes(m.group() for m in _SUBSTITUTED.finditer(name))  # 'Dairy-Free Cheese' 의 우유
    unclear = (denied - claimed) | replaced
    unclear |= claimed if noted or _TITLE_DOUBT.search(_TITLE_FREE.sub(" , ", name)) else codes(claim for claim, clear in claims if not clear)
    # 'Gluten-Free Penne Pasta' 의 면은 밀이라고 할 수 없다. 'Gluten-Free Wheat Starch' 는 밀이다
    if any(claim == "gluten" for claim, _ in claims) and "wheat" in found and not _WHEAT_NAME.search(_LOOKALIKE["wheat"].sub(" , ", plain.lower())):
        found, unclear = found - {"wheat"}, unclear | {"wheat"}
    # 'Nut-Free Almond Cookies': 상품명끼리 어긋난다. 있다고도 없다고도 할 수 없다
    freed = codes(claim for claim, _ in claims if claim not in _NOT_ABSENT)
    # 'Vegan Butter' 인데 성분표에 우유가 있으면 어긋난다. 밀 전분을 쓴 글루텐프리 제품은 어긋난 것이 아니다
    return found, unclear | found & freed, freed, freed | replaced - {"wheat"}


# --- 혼입 문구: 쉼표로 나누기 전에 문장 단위로 찾는다('May contain milk, eggs'의 eggs 도 혼입). ---
_PLACE = r"(?:facilit(?:y|ies)|equipment|machinery|machines?|(?:production\s+)?lines?|plant|factory|bakery|kitchen|premises)"
_MADE = r"(?:made|produced|manufactured|processed|packed|packaged|prepared|handled|baked|roasted|bottled)"
_CONTAINS = r"contains(?![a-z])"
_SENTENCE = re.compile(
    rf"[;!\n]|\.(?=\s|$)| - |,? (?:and|but|&) (?:also )?(?={_CONTAINS})|, ?also (?={_CONTAINS})|"
    rf"(?<![a-z])allerg(?:y|en) (?:information|info|statement|warning) ?:? ?(?={_CONTAINS})|"
    rf"(?<![a-z])(?<!that )(?<!which )(?<!also )(?<!facility )(?<!equipment )(?={_CONTAINS})|(?<![a-z])(?=ingredients? ?:)", re.I)
_MAY_FROM = re.compile(  # 이 표현부터 문장 끝(괄호 안이면 닫는 괄호)까지가 혼입
    rf"(?:may|might|could|can) (?:also )?contain|traces? of|{_MADE} (?:in|on|at) [^,.;\n|]{{0,60}}?{_PLACE}|"
    rf"(?:shared|same|common) {_PLACE}|{_PLACE} (?:that|which|where|also|with|processing|handling)(?![a-z])|"
    r"cross[ -]?conta(?:ct|minat)|not suitable for|(?P<korean>(?:본|이) ?제[품푼]은)", re.I)
_KOREAN_PLACE = re.compile(r"시설|공장|라인|혼입|사용한 ?제[품푼]")  # '이 제품은' 은 뒤에 이 말이 있을 때만 혼입 문구다
_MAY_ITEM = re.compile(  # 이 표현이 든 조각만 혼입('Peanuts may be present', '땅콩 혼입 가능')
    rf"may (?:also )?be present|(?:is|are) (?:also )?{_MADE} (?:in|on) |"
    r"(?:같은|동일한?) ?(?:제조)? ?(?:시설|공장|라인)|제조 ?(?:시설|공장)|혼입|사용한 ?제[품푼]", re.I)
_STATED = re.compile(r" ?contains(?!.{0,12}(?:less|\d|%|one or more))", re.I)  # 'Contains: Milk'. 'Contains 2% or less of ...' 는 성분표다


def _tokens(text: str) -> list[str]:
    return [t for t in dict.fromkeys(split_ingredients(text.replace("|", ","))) if re.search(r"[^\W\d_]", t)]


_BRACKET, _ITEM_END = re.compile(r"[()\[\]{}]"), re.compile(r"[,|)\]]")


def _scope_end(text: str, start: int) -> int:
    """start 를 둘러싼 괄호가 닫히는 자리. 괄호 안이 아니면 글 끝."""
    depth = 0
    for m in _BRACKET.finditer(text, start):
        depth += 1 if m.group() in "([{" else -1
        if depth < 0:
            return m.start()
    return len(text)


def _may_spans(text: str) -> list[tuple[int, int]]:
    """문장에서 혼입 문구가 차지하는 (시작, 끝)들."""
    spans = []
    last_place = max((m.start() for m in _KOREAN_PLACE.finditer(text)), default=-1)
    for m in _MAY_FROM.finditer(text):
        if m["korean"] and m.end() > last_place:
            continue
        if not spans or m.start() >= spans[-1][1]:
            spans.append((m.start(), _scope_end(text, m.start())))
    for m in _MAY_ITEM.finditer(text):
        end = _ITEM_END.search(text, m.end())
        spans.append((max(text.rfind(c, 0, m.start()) for c in ",|([") + 1, end.start() if end else len(text)))
    merged: list[tuple[int, int]] = []
    for start, end in sorted(spans):
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        elif end > start:
            merged.append((start, end))
    return merged


def _statements(text: str) -> tuple[list[str], list[str], list[str], str, str]:
    """글을 (성분표의 성분, 'Contains ...' 표시의 성분, 혼입 문구, 관문이 읽을 성분표 글, 관문이 읽을 표시 글)로 나눈다."""
    text = re.sub(r": ?\n", ": ", text)
    listed, stated, may = [], [], []
    label, notice = [], []
    before, pos = "", 0
    for cut in (*_SENTENCE.finditer(text), None):
        sentence = text[pos:cut.start() if cut else len(text)]
        pos = cut.end() if cut else pos
        is_stated = bool(_STATED.match(sentence)) and not before.rstrip().endswith(("(", "[", "{"))
        into, kept = (stated, notice) if is_stated else (listed, label)
        before = sentence or before
        at, size = 0, len(kept)
        for start, end in (*_may_spans(sentence), (len(sentence), len(sentence))):
            head = sentence[at:start]
            into += _tokens(head)
            if end > start:
                may.append(sentence[start:end].replace("|", ", ").strip())
                lead = re.split(r"[,|()\[\]]", head)[-1]  # 'This product is | made in a facility ...'
                if lead.strip() and not _codes(lead) and not review(lead, True).unknown:
                    head = head[:len(head) - len(lead)]
                head = head.rstrip(" ,|")
            kept.append(head)
            at = end
        # 괄호를 막 연 자리에는 넣지 않는다: 'oil (contains canola oil)' 이 '(. contains' 가 되면 이음말로 시작한 줄 모른다
        if cut and (added := "".join(kept[size:]).strip()) and not added.endswith(("(", "[", "{")):
            kept.append("\n" if "\n" in cut.group() else "," if cut.group() == " - " else ". ")
    return listed, stated, may, "".join(label), "".join(notice)


def _wrapped(text: str) -> dict[str, str]:
    """줄바꿈에 걸쳐서만 보이는 {코드: 근거}: 'white\nchocolate', 'textured\nvegetable\nprotein', '땅\n콩'.
    줄마다 따로 찾은 것에 더하기만 한다. 한 줄에 하나씩 적은 'Almond\nMilk'의 우유를 숨기지 않는다."""
    found: dict[str, str] = {}
    for part in re.split(r"[,;:()\[\]{}|/]|\.(?=\s|$)", text) if "\n" in text else ():
        lines = [line.strip() for line in part.split("\n") if line.strip()]
        if len(lines) < 2:
            continue
        joined = [" ".join(lines), *(a + b for a, b in zip(lines, lines[1:]))]
        alone = frozenset().union(*map(_codes, lines))
        if _codes(",".join(joined)) <= alone:  # 이어서 새로 보이는 것이 없다
            continue
        for whole in joined:
            for code in _codes(whole) - alone:
                found.setdefault(code, whole)
    return found


# --- 읽지 못했거나 일부만 읽힌 표시 ---
_NO_INFO = re.compile(
    r"(?:ingredients?|allergens?|성분|원재료명?)? ?:? ?(?:n ?/? ?a|none|null|tb[adc]|unknown|various|assorted|multiple|pending|coming soon|not (?:available|provided|listed|specified)|"
    r"(?:information )?(?:not available|unavailable)|no (?:ingredients? )?information.*|(?:성분 ?)?정보 ?없음|미확인|알 ?수 ?없음) ?\.?", re.I)
# 03_형식.md 의 길이·개수 한도. 수집기가 말없이 자르므로 꽉 찬 값은 뒤가 잘렸을 수 있다.
MAX_INGREDIENTS_RAW, MAX_INGREDIENTS, MAX_NOTICE, MAX_DECLARED = 4000, 100, 1000, 32
_SOURCE_LABEL = {"title": "상품명", "ingredients": "성분", "allergen_notice": "알레르기 표시", "seller_declared": "알레르기 신고 코드",
                 "cross_contact": "혼입 표시"}


def _each(tokens: list[str]) -> list[str]:
    """표시의 'Tree Nuts and Peanuts' 를 이름 하나씩으로. 나누면 뜻을 잃는 것('half and half')은 그대로 둔다."""
    out = []
    for token in tokens:
        names = re.split(r" (?:and|or|&) ", token)
        out += names if _codes(token) <= frozenset().union(*map(_codes, names)) else [token]
    return out


def _unexplained(codes: frozenset[str], listed: set[str]) -> bool:
    """표시·신고·상품명에서 찾은 codes 가 성분표(listed)에 없는지. 'Tree Nuts' 같은 묶음 이름은 그중 하나만 있으면 맞는 것으로 본다."""
    for group in (_TREE_NUTS, ("fish", *_INCLUDES["fish"]), ("shellfish", "shrimp", "crab"), ("shellfish", "squid", "octopus")):
        if codes.issuperset(group):
            members = {*group, *_INCLUDES.get(group[0], ()), *(("peanut",) if group is _TREE_NUTS and "peanut" in codes else ())}
            if not members & listed:
                return True
            codes -= members
    return bool(codes - listed)


def focus_query(query: str, allergens: list[str]) -> tuple[str, list[str]]:
    """검색어(상품명)에서 사용자 알레르기 단어를 빼고 나머지에 집중. '새우튀김' -> '튀김', '땅콩버터' -> '버터'.
    반환: (새 검색어, 뺀 알레르기 이름들). 한 글자만 남으면('새우깡' -> '깡') 뜻이 바뀌므로 그 단어는 그대로 둔다."""
    codes = [c for c in (normalize_code(a) for a in allergens) if c in ALLERGENS]
    out, removed = [], []
    codes = [c for code in codes for c in (code, *_INCLUDES.get(code, ()))]
    in_title = detect([query], codes)
    for word in query.split():
        for code in codes:
            if word.isascii() and code not in in_title:  # 'Oat Milk'의 Milk, 'Eggplant'의 egg
                continue
            label, syn = ALLERGENS[code]
            if any(ff in word.lower() for ff in _FALSE_FRIENDS.get(code, ())):  # 우유 알레르기의 '땅콩버터'
                continue
            s = next((s for s in sorted(syn, key=len, reverse=True) if len(s) > 1 and s.lower() in word.lower()), None)
            if s is None:
                continue
            rest = re.sub(re.escape(s) + ("(?:e?s(?![a-z]))?" if s.isascii() else ""), "", word, flags=re.I)
            if len(re.sub(r"\W", "", rest)) == 1:
                continue
            word = rest if re.sub(r"\W", "", rest) else ""
            removed.append(label)
            if not word:
                break
        if word:
            out.append(word)
    return " ".join(out), removed


def detect(texts: list[str], codes=ALLERGENS) -> dict[str, str]:
    """텍스트 조각들에서 언급된 {알레르기코드: 근거 성분}. 혼입 문구의 언급도 넣는다(부정 표현은 뺀다)."""
    found: dict[str, str] = {}
    for text in texts:
        for code in _codes(_clean_token(_denials(_clean(text)[0])[1])):
            if code in codes:
                found.setdefault(code, text)
    return found


def mentions(code: str, found) -> list[str]:
    """사용자가 고른 code 에 걸리는 코드들 중 found 에 있는 것. shellfish 는 새우·게·오징어·문어도 포함한다."""
    return [c for c in (code, *_INCLUDES.get(code, ())) if c in found]


def _declared(values: list[str]) -> tuple[dict[str, str], list[str]]:
    """정리한 판매처 신고값 -> ({코드: 원문}, 코드가 아닌 값)."""
    codes, other = {}, []
    for value in values:
        code = normalize_code(value)
        if code is None:
            other.append(value)
        else:
            # 묶음만 신고되면 어느 견과·생선인지 모르므로 개별 코드도 함유로 본다. shellfish 는 assess 에서 확인 불가로 둔다.
            for c in (code, *(_INCLUDES[code] if code in ("tree_nut", "fish") else ())):
                codes.setdefault(c, value)
    return codes, other


def page_warnings(name: str, ingredients: list[str], declared: list[str], allergens: list[str], *, food: bool) -> dict[str, str]:
    """보고 있는 상품에서 경고할 {알레르기코드: "declared"(신고 코드) | "text"(글자)}. 혼입 문구도 경고한다.
    식품이 아니라고 분류됐어도 성분표·신고 코드는 확인한다. 상품명은 'Apple MacBook'이 사과로 잡혀 식품일 때만 본다."""
    codes, other = _declared([_clean(value)[0] for value in declared])
    found = set(detect(([name] if food and name else []) + ingredients + other))
    for text in ingredients + other:  # 'not peanut-free' 처럼 모르는 말이 섞인 부정은 믿지 않고 경고한다
        body, _, denied = _denials(_clean(text)[0])
        if denied and review(body).unknown:
            found |= denied
    return {a: "declared" if mentions(a, codes) else "text" for a in allergens if mentions(a, codes) or mentions(a, found)}


MAX_BASIS = 500  # 백엔드가 받는 근거 문구의 최대 길이(03_형식.md 2장)


def _excerpt(text: str, code: str) -> str:
    """긴 근거 문구를 찾은 알레르기 이름이 남도록 자른다."""
    text = text.replace("\n", " ")
    if len(text) <= MAX_BASIS:
        return text.replace(SOFT, "-")
    for start in range(0, len(text), MAX_BASIS // 2):
        part = text[start:start + MAX_BASIS]
        if start:  # 잘린 낱말 조각은 버린다('egg|plant')
            part = re.sub(r"^\S*\s+", "", part)
        if start + MAX_BASIS < len(text):
            part = re.sub(r"\s+\S*$", "", part)
        if any(code in _codes(t) for t in (part, *_tokens(part))):
            return part.replace(SOFT, "-")
    return text[:MAX_BASIS].replace(SOFT, "-")


def ingredient_tokens(p: CollectedProduct) -> list[str]:
    return list(p.ingredients or []) + split_ingredients(p.ingredients_raw)


def assess(product: CollectedProduct, profile: UserProfile, *, food: bool = True) -> SafetyVerdict:
    """levels 는 알레르기마다의 4단계 판정, safe 는 프로필 설정까지 적용해 추천해도 되는지다.

    '감지 안 됨'은 식품이고 성분표 원문의 모든 낱말을 알고 끝까지 읽었을 때만 낸다(label_gate.py, ingredient_status == "complete").
    food=False(일반 상품)면 상품명을 보지 않고('Apple MacBook'), 확인 불가를 이유로 빼지 않는다. 표시에서 찾은 것은 뺀다."""
    wanted, unsupported = [], []
    for value in profile.allergens:
        code = normalize_code(value)
        if code is None:
            unsupported.append(value)
        elif code not in wanted:
            wanted.append(code)
    reasons = [f"미지원 알레르기 코드 '{value}': 판정할 수 없음" for value in unsupported]

    # 나뉜 목록은 '|' 로 잇는다: 혼입 문구는 다음 조각까지 이어지고, 부정 표현은 넘어가지 않는다.
    raw = product.ingredients_raw or ""
    sources = [("ingredients", raw), ("ingredients", "|".join(product.ingredients or [])),
               ("allergen_notice", product.allergen_notice_raw or ""), ("cross_contact", product.cross_contact_raw or "")]
    partial = (len(raw) >= MAX_INGREDIENTS_RAW or len(product.ingredients or []) >= MAX_INGREDIENTS
               or max(len(product.allergen_notice_raw or ""), len(product.cross_contact_raw or "")) >= MAX_NOTICE
               or len(product.allergens_declared or []) >= MAX_DECLARED
               or product.evidence_status not in (None, "reported"))
    name, _ = _clean(product.name)

    contains: dict[str, tuple[str, str]] = {}  # 코드 -> (출처, 근거 문구)
    may: dict[str, tuple[str, str]] = {}
    listed_codes: set[str] = set()       # 성분표에서 찾은 것
    stated: list[frozenset[str]] = []    # 표시·신고·상품명에서 찾은 것
    unsure: set[str] = set()             # 성분표에 있으면 함유일 수도 있는 이름의 코드
    has_ingredients = whole_list = undisclosed = False

    def read(source: str, text: str) -> int:
        """정리한 글 하나를 읽어 위에 모으고, 성분표로 볼 성분의 수를 돌려준다."""
        nonlocal undisclosed, partial
        body, plain, denied = _denials(text)
        texts.append(plain)
        unsure.update(denied)
        listed, stated_here, maybe, label, notice = _statements(plain)
        if plain != body:
            _, _, statements, label, notice = _statements(body)
        else:
            statements = maybe
        wrapped = _wrapped(plain)
        where = may if source == "cross_contact" else contains  # 혼입 칸의 'peanuts, soy' 는 혼입이다
        for token in listed:
            for code in _codes(token):
                where.setdefault(code, (source, plain if where is may else token))
        for code, hit in wrapped.items():
            where.setdefault(code, (source, hit))
        for token in stated_here:
            for code in _codes(token):
                contains.setdefault(code, (source, token))
        for statement in maybe:
            for token in _tokens(_CROSS_HINT.sub(",", statement)):
                for code in _codes(token):
                    may.setdefault(code, (source, statement))
        found = set(wrapped).union(*map(_codes, listed))
        if source == "ingredients":
            listed_codes.update(found)
            stated.extend(map(_codes, _each(stated_here)))
        elif source != "cross_contact":
            stated.extend(map(_codes, _each(listed + stated_here)))
        low = plain.lower().replace(SOFT, "").replace("-", " ")
        unsure.update(code for code, pattern in _SOMETIMES_RE.items() if pattern.search(low))
        reviews = [review(label), review(notice), *(review(statement, True) for statement in statements)]
        undisclosed |= any(r.undisclosed for r in reviews)
        unsure.update(*(r.by_default for r in reviews))
        if any(r.nameless_oil for r in reviews):  # 고도 정제유는 9종도 표시 의무가 없다(21 U.S.C. 321(qq)(2))
            undisclosed = True
            unsure.update(("soy", "peanut", "sesame", *_TREE_NUTS))
        # 이름이 하나도 없는 혼입 문구('Made in a facility that also processes')는 뒤가 잘린 것이다
        partial |= not all(r.complete for r in reviews) or not all(r.ingredients for r in reviews[2:])
        # 다음 줄로 이어진 혼입 문구('May contain peanuts,\ntree nuts')를 성분으로 세지 않는다
        return min(reviews[0].ingredients, review(_statements(body.replace("\n", " "))[3]).ingredients) if "\n" in body else reviews[0].ingredients

    # 판매처가 구조화해 신고한 코드는 표시 원문이 있어도 항상 직접 반영한다 (#59).
    declared, other = _declared([_clean(value)[0] for value in product.allergens_declared or []])
    for code, value in declared.items():
        contains[code] = ("seller_declared", value)
    for code in {normalize_code(_clean(value)[0]) for value in product.allergens_declared or []} - {None}:
        stated.append(frozenset([code, *_INCLUDES.get(code, ())]))
    texts = [name] if food else []
    for source, original in sources:
        text, odd = _clean(original)
        if not text or _NO_INFO.fullmatch(text):
            continue
        partial |= odd
        count = read(source, text)
        # 상품명에 있는 글을 그대로 옮긴 것은 제품 이름이지 성분표가 아니다
        is_list = source == "ingredients" and count > 0 and not (" " in text and text.lower() in name.lower())
        has_ingredients |= is_list
        whole_list |= is_list and original is raw
    # 코드 체계 밖의 값(예: '조개류 함유')은 버리지 않고 글자로 본다. 글자로도 모르는 값은 미지원으로 알리고 확인 불가로 둔다.
    for value in other:
        read("seller_declared", value)
        if not _codes(_clean_token(value)) and not _NO_INFO.fullmatch(value):
            unsupported.append(value)
            partial = True
    if food:
        title, unclear, freed, absent = _title(name, bool(_TITLE_NOTE.search(_TAG_INLINE.sub("", html.unescape(_LONG_ENTITY.sub("", product.name))))))
        unsure.update(unclear)
        partial |= not absent.isdisjoint(listed_codes)
        for code in title - freed:
            contains.setdefault(code, ("title", name))
        stated.append(title)
    # 표시·신고·상품명에는 있는데 성분표에 없으면 서로 다른 근거다(02_결정.md 48번)
    partial |= any(_unexplained(codes, listed_codes) for codes in stated)

    status = "not_found" if not has_ingredients else "partial" if partial or not whole_list or not food else "complete"
    # 'shellfish'라고만 적혀 있으면 새우·게·오징어·문어 중 무엇인지 모른다
    if "shellfish" in declared or any(re.search(r"shell[\s-]*fish|seafood", text, re.I) for text in texts):
        unsure.update(_INCLUDES["shellfish"])
    # 'spices'·'natural flavor' 속의 9종 밖 성분은 적을 의무가 없다(2026-12-28 사용자 결정)
    if undisclosed:
        unsure.update(set(ALLERGENS) - MAJOR)
    levels: dict[str, str] = {}
    basis: dict[str, tuple[str, str]] = {}
    detected: set[str] = set()
    for code in wanted:
        label = f"{ALLERGENS[code][0]}({code})"
        if hits := mentions(code, contains):
            source, text = contains[hits[0]]
            levels[code], basis[code] = CONTAINS, (source, _excerpt(text, hits[0]))
            detected.add(code)
            reasons.append(f"{label}: {_SOURCE_LABEL[source]} '{basis[code][1]}'")
        elif hits := mentions(code, may):
            source, text = may[hits[0]]
            levels[code], basis[code] = MAY_CONTAIN, (source, _excerpt(text, hits[0]))
            if profile.exclude_cross_contact:
                detected.add(code)
                reasons.append(f"{label}: 혼입 가능 표시 '{basis[code][1]}'")
        elif not food or status != "complete" or not unsure.isdisjoint((code, *_INCLUDES.get(code, ()))):
            levels[code] = UNKNOWN
        else:
            levels[code] = NOT_DETECTED

    tokens = ingredient_tokens(product) if profile.avoid_ingredients else []
    for word in profile.avoid_ingredients:
        w = word.strip().lower()
        if w and any(w in t.lower() for t in tokens):
            reasons.append(f"피하는 성분 '{word}'")

    if food and profile.exclude_unknown and (
            UNKNOWN in levels.values() or (profile.avoid_ingredients and status != "complete")):
        # http_service.allergy_exclusions 가 '성분 정보 없음' 접두어로 센다
        why = "성분표 없음" if status == "not_found" else "일부만 읽혔거나 표시가 분명하지 않음"
        reasons.append(f"성분 정보 없음: 알레르기 안전 확인 불가 ({why})")

    return SafetyVerdict(product.product_id, not reasons, reasons, sorted(detected), levels, unsupported, basis, status)
