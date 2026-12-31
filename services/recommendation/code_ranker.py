"""검색어 의도와 후보 사실로 고르고 이유를 쓰는 규칙 랭커. 입력은 이미 품목·알레르기·판매 검사를 통과한 후보뿐.

신호(모두 일반 표현 단위, 질의별 맞춤 없음):
- 관련도: 검색어·선호 단어가 이름·분류에 있는지 (+ '마실 것'→음료 같은 용도 말). 관련 후보가 항상 먼저.
- 제외: 'X 없는/빼고/안 되는', '무가당', '안 짠/저염' → 이름·원재료에 X 가 있으면 뒤로
- 수치: 'X 함량 높은/많은/있는' → 이름·원재료의 X 옆 % 또는 g 를 후보 중 최댓값과 비교
- 가격: '싼/저렴/최저가/가성비' → 관련 후보 안에서 싼 순
이유는 실제로 맞은 신호만으로 만든다 (후보에 없는 사실을 지어내지 않음).
"""
from __future__ import annotations

import re
import unicodedata

from .allergens import _FALSE_FRIENDS, split_ingredients

_PAREN_TEXT = re.compile(r"\([^)]*\)|\[[^\]]*\]")
_WS = re.compile(r"\s+")


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).lower()
    return _WS.sub("", _PAREN_TEXT.sub("", s))


def _price_value(p) -> float:
    try:
        return float(p.price) if p.price is not None else float("inf")
    except ValueError:
        return float("inf")


_WORD = re.compile(r"[0-9A-Za-z가-힣]{2,}")
_CHEAP = re.compile(r"싼|싸게|저렴|최저가|가성비")
_SALTY_LOW = re.compile(r"안\s*짠|짜지\s*않|저염|무염|싱거|싱겁|덜\s*짠")
_SUGAR_LOW = re.compile(r"무가당|무설탕|저당|언스위트|당\s*(?:이|가)?\s*(?:적은|낮은|없는)|설탕\s*(?:이|가)?\s*(?:없는|적은|빼)")
# 'X 없는 / X 빼고 / X 안 되는 / X 안 들어간 / X 프리'
_AVOID = re.compile(r"([가-힣A-Za-z]{1,10})\s*(?:이|가|은|는)?\s*(?:없는|없이|빼고|빠진|안\s*되는|안\s*들어간|못\s*먹는|프리)")
# 'X 함량 (제일/가장) 높은 / X 많은 / X 풍부한 / X 있는'
_MORE = re.compile(r"([가-힣A-Za-z]{1,10})\s*(?:함량|함유량)?\s*(?:이|가)?\s*(?:제일\s*|가장\s*|더\s*)?(?:높은|많은|풍부한|듬뿍|있는|들어간)")

# 제외·비교 대상 말 -> (실제로 찾을 말, allergens._FALSE_FRIENDS 코드: '메밀가루' 안의 '밀가루' 같은 오탐 제거)
_GROUPS = {
    "유제품": (("우유", "원유", "버터", "치즈", "유청", "분유", "크림", "요거트"), "milk"),
    "우유": (("우유", "원유", "분유", "유청"), "milk"),
    "밀가루": (("밀가루", "통밀", "(밀)"), "wheat"),
    "밀": (("밀가루", "통밀", "(밀)"), "wheat"),
    "글루텐": (("밀가루", "통밀", "(밀)", "보리"), "wheat"),
    "설탕": (("설탕", "물엿", "시럽", "원당"), None),
    "당": (("설탕", "물엿", "시럽", "원당"), None),
}
_SALT = ("정제소금", "천일염", "소금", "간장")
_FREE_NAME = ("무첨가", "무가당", "무설탕", "언스위트", "무염", "저염", "프리")
_PURPOSE = (  # 용도 말 -> 분류
    (re.compile(r"마실|마시|음료"), ("음료",)),
    (re.compile(r"애기|아기|유아|이유식"), ("유아간식",)),
    (re.compile(r"아침"), ("시리얼",)),
    (re.compile(r"면\s*요리|국수|면$|면\s"), ("면류",)),
    (re.compile(r"반찬"), ("반찬",)),
    (re.compile(r"간식|주전부리"), ("간식", "과자", "유아간식", "견과")),
)
_STOP = {"추천", "제일", "가장", "함량", "많은", "높은", "있는", "없는", "먹을", "먹고", "싶은데", "하려는데", "걸로",
         "싼", "저렴한", "적은", "낮은", "대신", "위한", "좋은", "같은", "하는"}


def _ingredients(p) -> list[str]:
    return split_ingredients(p.ingredients_raw) if p.ingredients_raw else list(p.ingredients or [])


def _has(p, group, ings) -> bool:
    words, code = group
    text = p.name + " " + " ".join(ings)
    for ff in _FALSE_FRIENDS.get(code or "", ()):
        text = text.replace(ff, "")
    return any(w in text for w in words)


def _amount(p, target, ings) -> tuple[float, str] | None:
    """이름 'X 70%', 'X 18g' 또는 원재료 'X 75%' 에서 X 의 양과 단위."""
    for text in [p.name] + ings:
        m = re.search(re.escape(target) + r"[^\d,]{0,8}?(\d+(?:\.\d+)?)\s*(%|g)", text)
        if m:
            return float(m.group(1)), m.group(2)
    return None


_FX = {"KRW": 1, "USD": 1400, "EUR": 1500, "GBP": 1800, "JPY": 9.5, "CNY": 200}  # 크롤러 FX 기본값과 같음


def _krw(p) -> float:
    """'싼' 비교용 원화 환산 (USD 299 와 KRW 1,549,000 을 숫자 그대로 비교하지 않게)."""
    v, rate = _price_value(p), _FX.get((p.currency or "KRW").upper())
    return v * rate if rate and v != float("inf") else float("inf")


def _price_text(p) -> str:
    v, cur = _price_value(p), (p.currency or "KRW").upper()
    if v == float("inf"):
        return ""
    return f"{v:,.0f}원" if cur == "KRW" else f"${v:,.2f}" if cur == "USD" else f"{v:,.2f} {cur}"


def _salty(p, ings) -> bool:
    if any(w in p.name for w in ("저염", "무염", "무첨가")):
        return False
    return any(any(s in i for s in _SALT) for i in ings)


class CodeRanker:
    name = "code"

    def rank(self, profile, query, items, top_k):
        # 한영 별칭('그래픽카드'↔'geforce')과 단어 비교. 구체적인 말은 넓은 품목 별칭을 안 씀. 순환 import 피하려고 여기서
        from .pipeline import GENERIC_ITEMS as _GENERIC_ITEMS, term_in, word_aliases as _aliases
        text = f"{query or ''} {profile.preferences or ''}"
        words = [w for w in _WORD.findall(text) if w not in _STOP]
        cats = {c for pat, cs in _PURPOSE if pat.search(text) for c in cs}
        avoid = {m.group(1): _GROUPS.get(m.group(1), ((m.group(1),), None)) for m in _AVOID.finditer(text)}
        if _SUGAR_LOW.search(text):
            avoid.setdefault("설탕", _GROUPS["설탕"])
        salt_low = bool(_SALTY_LOW.search(text))
        more = [m.group(1) for m in _MORE.finditer(text) if m.group(1) not in _STOP and m.group(1) not in avoid]
        words = [w for w in words if w not in avoid]  # '설탕 없는'의 '설탕'은 일치 말이 아님
        # 품목 말: 검색어(선호 제외)가 두 단어 이상이면 마지막 단어가 품목, 앞은 꾸밈말('무선 마우스', '게이밍 노트북').
        # 꾸밈말만 맞는 후보(무선 청소기)는 관련 후보로 치지 않는다.
        qwords = [w for w in _WORD.findall(query or "") if w not in _STOP and w not in avoid]
        head = qwords[-1] if len(qwords) >= 2 else None
        cheap = bool(_CHEAP.search(text))

        # 이름이 같은 후보(판매처만 다름)는 가장 싼 것 하나만
        best: dict[str, tuple] = {}
        for p, s in items:
            k = _norm(p.name)
            if k not in best or _krw(p) < _krw(best[k][0]):
                best[k] = (p, s)
        cands = list(best.values())
        if not cands:
            return []
        lo, hi = min(s for _, s in cands), max(s for _, s in cands)
        ings_of = {p.product_id: _ingredients(p) for p, _ in cands}
        amounts = {t: {p.product_id: _amount(p, t, ings_of[p.product_id]) for p, _ in cands} for t in more}

        rows = []
        for p, s in cands:
            ings = ings_of[p.product_id]
            hay = f"{p.name} {p.category or ''}".lower()
            why, score = [], (s - lo) / (hi - lo) if hi > lo else 0.5
            # 검색어 말 또는 그 한영 별칭이 이름·분류에 있으면 일치. '밥반찬' 처럼 분류 이름을 품은 말도 일치
            hits = [w for w in words if any(term_in(a, hay) for a in (w.lower(), *_aliases(w)))
                    or (p.category and len(p.category) >= 2 and p.category in w)]
            cat_ok = bool(p.category and p.category in cats)
            score += 0.5 * bool(hits) + 0.5 * cat_ok
            if hits:
                w = head if head in hits else hits[0]
                # 말 자체·번역 별칭(마우스↔mouse, 애플↔apple)·브랜드 별칭으로 맞으면 '일치',
                # 넓은 한글 품목 별칭(갈비탕→탕, 운동화→스니커즈)으로만 맞으면 '관련'
                direct = term_in(w.lower(), hay) or any(term_in(a, hay) for a in _aliases(w)
                                                        if a not in _GENERIC_ITEMS or a.isascii())
                why.append(f"'{w}' {'일치' if direct else '관련'}")
            bad = [w for w, grp in avoid.items() if _has(p, grp, ings) and not any(f in p.name for f in _FREE_NAME)]
            if salt_low and _salty(p, ings):  # '안 짠/저염'도 'X 없는'과 같은 제외 조건
                bad.append("짠맛")
            score -= 1.0 * bool(bad)
            relevant = ((head in hits if head else bool(hits)) or cat_ok) and not bad
            if avoid and not bad and relevant:
                why.append(f"{'·'.join(avoid)} 없음")
            if salt_low and not bad and relevant:
                why.append("저염" if any(w in p.name for w in ("저염", "무염")) else "짠 원재료 없음")
            mag = 0.0  # '많은/높은' 대상의 양 (후보 중 최댓값 대비)
            for t in more:
                found = amounts[t][p.product_id]
                vmax = max((a[0] for a in amounts[t].values() if a), default=0)
                if found and vmax:
                    mag += found[0] / vmax
                    why.append(f"{t} {found[0]:g}{found[1]}")
                elif t not in p.name:
                    score -= 0.3
            rows.append((relevant, score, p, why, mag, len(hits)))

        # 검색어가 순서를 직접 말하면('싼', '많은/높은') 관련 후보 안에서는 그 순서가 유사도보다 먼저
        # 검색어 말이 더 많이 맞는 후보가 먼저('무선 마우스'에서 '무선'만 맞는 청소기는 뒤로)
        def key(x):
            relevant, score, p, _, mag, n_hits = x
            if not relevant:
                return (1, 0, 0, 0, -score)
            return (0, -n_hits, -mag, _krw(p) if cheap else 0, -score)
        ordered = sorted(rows, key=key)
        if cheap and ordered and ordered[0][0]:
            ordered[0][3].append("후보 중 최저가")
        out = []
        for relevant, _, p, why, _, _ in ordered[:top_k]:
            price = _price_text(p)
            # 검색어와 직접 맞지 않는 후보는 대체품이라고 밝힌다(품목·안전 검사는 이미 통과한 후보)
            reason = " · ".join(dict.fromkeys(why)) if relevant and why else "같은 종류의 비슷한 상품"
            out.append((p.product_id, f"{reason}{' · ' + price if price else ''}"))
        return out
