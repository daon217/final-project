"""성분표를 끝까지 읽었는지 판정하는 관문. '감지 안 됨'은 이 관문을 통과한 글에서만 낸다.

위험한 말을 찾아 막지 않는다. 글을 성분 하나씩으로 나누고, 모든 토막이 '수식어들 + 아는 성분 이름 하나'(known_words.py)일 때만 통과시킨다.
외국어, 완제품 이름, 잘린 낱말, 오타, 의문·부정하는 말, 목록에 없는 조합('seed butter')은 따로 적지 않아도 통과하지 못한다.
여기서는 알레르기를 찾지 않는다. 결과는 '감지 안 됨'을 '확인 불가'로 낮추는 데만 쓴다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache

from . import known_words as kw

SOFT = "¬"  # 줄 끝 붙임표나 낱말 속의 보이지 않는 글자가 있던 자리. 이어 읽을 수도, 띄어 읽을 수도 있다.


def _words(text: str) -> list[str]:
    return text.replace("*", "").split()


def _table(groups: dict[str, str]) -> dict[tuple[str, ...], str]:
    return {tuple(name.split("_")): group for group, names in groups.items() for name in _words(names)}


_MADE = {"MADE": "FOOD", "MADE_SPICE": "SPICE"}
_NAMES = {name: _MADE.get(group, group) for name, group in _table(kw.NAMES).items()} | {(*first.split("_"), head): group for group, heads in kw.COMBOS.items() for head, firsts in heads.items() for first in _words(firsts)}
_NAMES |= {(word,): "GENERIC" for word in _words(kw.GENERIC)}
_COMPOUNDS = _table(kw.COMPOUND)
_KINDS = {word: kind for kind, words in (
    ("name", " ".join(" ".join(name) for name in (*_NAMES, *_COMPOUNDS))), ("statement", kw.STATEMENT), ("substitute", kw.SUBSTITUTE), ("form", kw.FORM),
    ("use", kw.USE), ("quality", kw.QUALITY), ("label", kw.LABEL), ("undisclosed", kw.UNDISCLOSED), ("link", kw.LINK)) for word in _words(words)}
_OILS = {name[:-1] for name, group in _NAMES.items() if name[-1] == "oil" and group == "FOOD"} - {(), ("vegetable",)}  # 기름의 원료 이름
_ASIDE, _GRAIN, _COLOR_SOURCES, _PARTIAL, _FILLER, _REAL_ADDITIVE, _NOT_ANIMAL, _WATER_EXTRACT, _LIQUID, _DRIED, _ENZYME = (set(_words(words)) for words in (
    kw.ASIDE, kw.GRAIN, kw.COLOR_SOURCES, kw.PARTIAL, kw.FILLER, kw.REAL_ADDITIVE, kw.NOT_ANIMAL, kw.WATER_EXTRACT, kw.LIQUID, kw.DRIED, kw.ENZYME))
_ADDS = {word: frozenset(codes.split()) for codes, words in kw.ADDS.items() for word in _words(words)}
_SAME_HEAD = set(_words(kw.SAME_HEAD))
_SAME = {tuple(name.split("_")): line.split()[0] for line in kw.SAME.strip().splitlines() for name in line.split()}
_LONGEST = max(map(len, _NAMES))
_MAX_DEPTH = 8  # 실제 성분표의 괄호는 서너 겹이다

_ORIGINS = {name: frozenset(codes.split()) for codes, names in kw.ORIGINS.items() for name in _words(names)}
_SOURCES = set(_words(kw.NAMES["FOOD"] + kw.NAMES["SPICE"]))  # 이름에 있으면 원료가 드러난 것
_ANIMALS = {"beef", "pork", "lamb", "chicken", "octopus", "squid", "shellfish"}
_PARTS = set(_words(kw.PARTS))
_CLOTTED = _ORIGINS["-cheese"]  # 응고 효소에서 올 수 있는 것
_CLOTTING = {("enzyme",), ("cheese", "enzyme"), ("rennet",), ("rennin",)}


def _origins(name: tuple[str, ...], group: str) -> frozenset[str]:
    """이 이름의 원료일 수 있는데 이름에 드러나지 않은 9종 밖 코드(known_words.ORIGINS)."""
    whole = "_".join(name)
    if whole in _ORIGINS:
        return _ORIGINS[whole]
    if group == "GENERIC":  # 'vegetable' 은 괄호가 없으면 review 가 9종 밖 전부를 확인 불가로 둔다
        return frozenset()
    if not _SOURCES.isdisjoint(name) if group in ("ADDITIVE", "SUGAR") else _SOURCES | _PARTS >= set(name):
        return frozenset()
    ends = ("-" + "_".join(name[i:]) for i in range(len(name)))
    return next((_ORIGINS[end] for end in ends if end in _ORIGINS), frozenset(kw.UNCONFIRMED.split()))


_HIDDEN = {name: _origins(name, group) for name, group in _NAMES.items()}

# 두 낱말 이상이 한 뜻인 것을 먼저 하나로 바꾼다. ' of ' 는 뒤에 성분이 이어져야 한다는 뜻이다
# 코드가 지어낸 표시어는 대문자로 쓴다. 글은 소문자로 바꾸고 읽어, 성분표에 그대로 적혀 있어도 표시어가 되지 않는다
# 뜻 있는 말을 빈 글자로 지우지 않는다. 꾸미는 말은 REFINED 로 바꿔, 뒤에 이름이 없으면 막히게 한다
REFINED = "refined"
_PERCENT = (r"(?:(?:contains? |containing |with )(?:less than |up to )?\d{1,3}(?:\.\d{1,3})? ?%(?: or less)?|(?:less than |up to )\d{1,3}(?:\.\d{1,3})? ?%|\d{1,3}(?:\.\d{1,3})? ?%(?: or less|(?= of )))"
            r"(?: of)?(?: (?:each|one or more|any))?(?: of)?(?: the following)?(?: ingredients)?(?=$| ?[:(]| [a-z])")
_AFTER = (r"(?:added |used )?(?:to )?(?:help )?(?:preserve|protect|retain|promote|maintain|enhance)s? (?:FRESH)(?: (?:and|&) (?:FRESH))?(?: retention)?|(?:added )?for freshness|"
          r"(?:added )?to prevent caking|raised without (?:added )?(?:antibiotics|hormones)|without animal enzymes or rennet|processed with alkali|(?:added )?as an? dough conditioner|"
          r"(?:not )?from concentrate|with rib meat").replace("FRESH", "colou?r|flavou?r|freshness|quality|firmness|texture")
_PHRASES = [(re.compile(rf"(?<![a-z])(?:{pattern})(?![a-z])"), name) for pattern, name in (
    (rf"(?<=[(\[{{])\s*(?:{_PERCENT})".replace(" ", r"\s"), " with "),  # 괄호가 '2% or less of' 로 시작하면 일부만 적은 것이다
    (rf"{_PERCENT}|(?:contains? )?one or more of(?: the following)?|contains? the following".replace(" ", r"\s"), " of "),
    (r"and ?/ ?or", "or"), (r"unsweetened (?:baking )?chocolates?|chocolate liquors?", "cocoa"),
    (r"caramel[ -](?:\(colou?r\)|colou?r(?:ed|ing)?)", "CARAMELCOLOR"),
    (r"(?:fd ?& ?c )?(?:red|yellow|blue|green)(?: lake)?,?(?: no\.?)? ?#?\d{1,2}(?: lake)?(?: (?:and|&) \d{1,2})?", "FDCCOLOR"),  # 21 CFR 74
    (r"baking soda", "sodium bicarbonate"), (r"cream of tartar", "potassium bitartrate"), (r"fleur de sel", "salt"), (r"confectioner'?s'? glaze", "shellac"),
    (r"half ?(?:and|&|n) ?half", "cream"), (r"u\.? ?s\.? ?d\.? ?a\.?", "usda"), (r"cane juice", "sugar"), 
    (rf"(?<![a-z0-9%)\]] )(?:{_AFTER})", REFINED), (_AFTER, ""),  # 이름 바로 뒤에 있으면 그 이름을 꾸미는 말이다
    (r"adds? (?:an? )?(?:negligible|trivial|(?:dietarily )?insignificant) amounts? of (?:(?:trans|saturated) fat|fat|sugar|cholesterol)", ""),  # 그 자체로 끝난 문장
    (r"(?:(?:used|added) )?(?:as|for) (?:an? )?(preservative|colou?r|emulsifier|thickener|stabilizer)s?", r"\1"),
    (r"live (?:and|&) active", "active"), (r"natural(?:ly)? (?:and|&|or|/) artificial(?:ly)?|artificial(?:ly)? (?:and|&|or|/) natural(?:ly)?", "artificial"), (r"colou?rs?,? (?:and|&) flavou?rs?", "flavor"),
    (r"(?:mono-? ?(?:and|&|/|or) ?)?di-?glycerides?(?: of fatty acids?)?|mono-?glycerides?", "monoglyceride"), (r"esters? of (?:mono-? ?and )?(?:di-?)?(?:monoglyceride|fatty acids?)", "fatty acid ester"),
    (r"(?:di-?acetyl )tartaric (?:acid )?(?:fatty acid )?esters?", "datem"), (r"vitamins? (?:and|&) minerals?", "nutrients"),
    (r"vitamin a \(palmitate\)|(?:an? )?b[ -]vitamins?", "vitamin"),
    (r"vitamins? (?:[a-k]\d{0,2}(?:SEP[a-k]\d{0,2}(?![a-z-]))*(?![^\W_])|\([a-k]\d{0,2}(?:SEP[a-k]\d{0,2}(?![a-z-]))*\))".replace("SEP", r"(?: ?, ?(?:and |& )?| and | ?& ?| ?/ ?)"), "vitamin"), (r"rebaudioside [a-m]|reb [a-m]|rebiana", "stevia"),
    (r"(?:black|white|red|green|pink) (beans?)(?! (?:paste|flour|sprout|sauce|curd))", r"pinto \1"),
    (r"(?:anti-?caking|raising|leavening|firming|thickening|gelling) agents?|acidity (?:regulator|corrector)s?|flavou?r enhancers?|dough conditioners?|yeast nutrients?|(?:mold|enzyme) inhibitors?", "enhancer"),
    (r"(?:high|mid|low)[ -]oleic|low erucic acid|(?:long|medium|short)[ -]grain|expeller[ -]pressed|cold[ -]pressed|(?:low|part|reduced)[ -](?:moisture|skim|sodium)|gluten[ -]free|"
     r"high fructose(?= corn syrup)|mechanically separated|(?:cage|sugar|fat)[ -]free|free[ -]range|grass[ -]fed|wild[ -]caught|farm[ -]raised|rbgh[ -]free|fair[ -]trade|all[ -]purpose", REFINED), (r"non[ -]?gmo|gmo[ -]free", "nongmo"), (r"creamy (peanut|almond|cashew)", r"\1"),
    (r"(?:reduced|low|full)[ -]fat", "nonfat"), (r"(?:hickory|applewood|mesquite)[ -]smoked", "smoked"), (r"(?:sun|freeze|air|spray|drum|oven|vine|fire|char|stone|steel|slow|kettle|dry)[ -](dried|roasted|grilled|ripened|cooked|ground|cut)", r"\1"),
    (r"whole[ -]?(?:grain|kernel)|full[ -]cream", "whole"), (r"enzyme[ -]modified", "modified"), (r"macaroni products?", "macaroni"), (r"black[ -]?eyed peas?", "pea"), (r"non[ -]animal", "microbial"),
    (r"stabilized(?: and emulsified)? (?:by|with)", "with"), (r"(tomato(?:es)?|pineapple) in (?:its )?juice", r"\1"), (r"(?:red|green|yellow) (?:and|&) (red|green|yellow)(?= (?:bell )?pepper)", r"\1"),
    (r"stearoyl-2-lactylate", "stearoyl lactylate"), (r"glycer(?:ol|yl) esters? of (?:wood )?rosin", "ester gum"), (r"plant[ -]?based", "vegan"), (r"(?:dairy|milk|egg)[ -]free|eggless|non[ -]?dairy", "FREECLAIM"),
    (r"[lsb]\. ?((?:acidophilus|bulgaricus|casei|lactis|thermophilus|rhamnosus|plantarum))", r"\1"),
    (r"(non|semi|pre|de|un|re)[ -]?(gmo|fat|hydrogenated|sweet|cooked|germed|germinated|fatted|hydrated|bleached|caffeinated|bromated)", r"\1\2"),
    (r"(?:l|d|dl|n)-([a-z]{4,})", r"\1"))]  # 'l-cysteine'
_TOKEN = re.compile(
    r"(?P<number>\d+(?:[.,]\d+)*(?: ?(?:%|(?:mcg|mg|kg|g|oz|ml|iu|lbs?|ppm)(?![^\W_])))?(?![^\W_]))|"
    rf"(?P<word>[^\W_]+(?:['{SOFT}][^\W_]+)*'?)|(?P<mark>[,;:.!()\[\]{{}}\n|])|(?P<link>[/&+\u2044])|(?P<skip>[\s\-*%†‡®™©°#\"'•]|<(?= ?\d))|(?P<other>.)", re.S)
_WITH_DIGIT = re.compile(r"[abcdek]\d{1,2}|q10")  # 비타민 B12, D3
_FOOTNOTE = re.compile(r"\.? ?\* ?(?:dried|organic|dehydrated)(?![a-z])")  # 'Chives*, Spice. *Dried'
_GREEK = re.compile(r"(?<![^\W\d_])[\u0370-\u03ff](?![^\W\d_])")  # β-carotene
_CLAIMS = {"vegan", "FREECLAIM", "vegetarian", "nongmo", "kosher", "certified kosher", "certified organic", "usda organic"}  # 성분 뒤에 따로 적힌 문장
_CLOSED = {")": "(", "]": "[", "}": "{"}
_OPEN = tuple(_CLOSED.values())


@lru_cache(maxsize=16384)
def _known(word: str) -> tuple[str, str] | None:
    """아는 영어 낱말의 (홑수 꼴, 종류). 모르면 None."""
    for form in (word, word[:-1] if word.endswith("s") else "", word[:-2] if word.endswith("es") else "", word[:-3] + "y" if word.endswith("ies") else ""):
        if form in _KINDS:
            return form, _KINDS[form]
    return None


def join_soft(match: re.Match) -> str:
    """'fl¬our' -> 'flour'. 이어서 아는 낱말이 되지 않으면 그대로 둔다('all¬purpose')."""
    word = match.group().replace(SOFT, "")
    return word if _known(word.lower()) else match.group()


SOFT_WORD = re.compile(rf"(?<![^\W\d_])[^\W\d_]+(?:{SOFT}[^\W\d_]+)+")
_HYPHENED = re.compile(r"(?<![^\W_])([a-z]+)-([a-z]+)(?![^\W_])")


def _join_hyphen(match: re.Match) -> str:
    """'coco-nut' -> 'coconut', 'egg-plant' -> 'eggplant'. 붙이면 아는 낱말이고 띄어서는 아는 조합이 아닐 때만 붙인다."""
    word = match[1] + match[2]
    return word if _known(word) and (match[1], match[2]) not in _NAMES else match.group()


@dataclass(eq=False)
class _Part:
    """성분 하나로 볼 말 한 토막."""
    words: list[tuple[str, str]] = field(default_factory=list)
    before: str = ""             # 앞뒤의 구두점. 'and'·'/' 로 나뉜 자리는 '&'
    after: str = ""
    parent: _Part | None = None  # 이 토막이 든 괄호의 주인
    children: list[_Part] = field(default_factory=list)  # 바로 뒤 괄호에 적힌 것
    linked: bool = False         # 괄호 안에 'with', 'made' 같은 말이 있다: 속 성분을 모두 적은 것이 아니다
    name: tuple[str, ...] = ()
    group: str = ""              # 이름의 종류
    compound: str = ""           # 괄호에 있어야 하는 것(known_words.COMPOUND)
    real: set[tuple[str, str]] = field(default_factory=set)  # 괄호에 적힌 실제 원료(FILLER 를 뺀 것)의 (첫 낱말, _source)
    kinds: set[str] = field(default_factory=set)  # 그 원료들의 종류. COMPOUND 의 이름과 같다
    oils: bool | None = None     # 괄호에 원료 기름만 적었다. None 은 실제 원료가 없다는 뜻

    def lists(self, need: str) -> bool:
        """괄호가 속 성분 전체의 목록이라고 볼 수 있는지: 주된 원료가 있고 실제 원료가 둘 이상이다."""
        # 첫 낱말로 세어도('corn, corn syrup'), 같은 원료의 다른 이름을 묶어 세어도('sugar, cane sugar') 둘 이상이어야 한다
        return not self.linked and need in self.kinds and all(len({key[i] for key in self.real}) > 1 for i in (0, 1))

    @property
    def nameless(self) -> bool:
        """무엇으로 짠 기름인지 이름에 없다."""
        return bool(self.name) and self.name[-1] in ("oil", "shortening", "fat") and self.name[:-1] in ((), ("vegetable",), ("vegetable", "oil"))


@dataclass(frozen=True)
class Review:
    unknown: tuple[str, ...]  # 모르는 낱말과 기호
    gaps: tuple[str, ...]     # 무엇인지 모르는 토막, 잘린 자리, 속 성분이 빠진 자리
    undisclosed: bool         # 속 성분을 밝히지 않는 말이 있다
    by_default: frozenset[str]  # 이름에 드러나지 않은 원료일 수 있는 알레르기 코드('starch' 는 옥수수, 'pepsin' 은 돼지)
    nameless_oil: bool        # 무엇으로 짠 기름인지 적지 않았다('vegetable oil', 'shortening')
    ingredients: int          # 이름을 아는 토막의 수

    @property
    def complete(self) -> bool:
        return not self.unknown and not self.gaps


def _parts(text: str, statement: bool, unknown: list[str], gaps: list[str]) -> list[_Part]:
    parts: list[_Part] = []
    part = _Part()
    stack: list[tuple[str, _Part | None]] = []  # (여는 괄호, 괄호의 주인)
    last: _Part | None = None  # 바로 앞 토막. 구두점을 지나면 없다
    mark, link = "", ""

    def partial() -> None:
        for _, owner in stack:
            if owner:
                owner.linked = True

    def close(after: str) -> None:
        nonlocal part, last
        if part.words:
            part.before, part.after = mark, after
            part.parent = stack[-1][1] if stack else None
            if part.parent:
                part.parent.children.append(part)
            parts.append(part)
            last, part = part, _Part()

    def split() -> None:
        nonlocal mark
        if part.words or mark not in _OPEN:
            close("&")
            mark = "&"

    for m in _TOKEN.finditer(text + "\n"):
        value = m.group()
        if m["number"]:
            part.words.append((value, "number"))
        elif m["word"]:
            base = re.sub(r"'s?$", "", value)  # "sheep's"
            if SOFT in base:  # 두 낱말 사이의 줄 끝 붙임표. 둘 다 알아야 한다
                found = [_known(piece) for piece in base.split(SOFT)]
            else:
                found = [("vitamin", "name") if _WITH_DIGIT.fullmatch(base) else _known(base)]
            if None in found or not statement and ("statement" in (f[1] for f in found)):
                unknown.append(value)
                part.words.append((value, "unknown"))
            elif found[-1][1] in ("link", "statement"):
                link = value if found[-1][1] == "link" else ""
                if value in _PARTIAL:
                    partial()
                split()
                continue
            else:
                part.words += found
                if found[-1][0] in _PARTIAL:  # 'made', 'used'
                    partial()
                if found[-1][1] == "undisclosed" and base.endswith("ed"):  # 'butter flavored oil' 은 butter oil 이 아니다
                    split()
        elif m["link"]:
            link = value
            split()
            continue
        elif m["other"]:
            unknown.append(value)
        elif m["mark"]:
            if value == "\n" and mark in (",", "\n") and not part.words and not link:
                continue
            if value == "." and mark == "." and not part.words:
                gaps.append("..")
            if not part.words and (link and value not in (*_OPEN, ":") or mark == ":" and value not in (*_OPEN, "\n")):  # 'sugar and,', 'Contains: .'
                gaps.append(f"{link or mark} …")
            adjacent = bool(part.words) or mark in _CLOSED
            close(value)
            if value in _OPEN:
                if len(stack) == _MAX_DEPTH:
                    gaps.append("too deep")
                    return parts
                stack.append((value, last if adjacent else None))
                last = None
            elif value in _CLOSED:
                if not stack or stack[-1][0] != _CLOSED[value]:
                    gaps.append(value)
                else:
                    last = stack.pop()[1]
            else:
                last = None
            mark = value
        else:
            continue
        link = ""
    if stack:
        gaps.append(stack[-1][0])
    if re.search(rf"[,(&:+/\-{SOFT}]\s*$", text):
        gaps.append(text.rstrip()[-1])
    return parts


def _identify(part: _Part) -> bool:
    """토막이 '수식어들 + 아는 이름 하나'면 그 이름을 적고 True."""
    rest = [word for word, kind in part.words if kind not in ("quality", "number", "label", "undisclosed", "substitute")]
    while len(rest) > 1 and _KINDS.get(rest[0]) == "use":  # 'emulsifier soy lecithin'
        rest = rest[1:]
    if tuple(rest) in _COMPOUNDS:
        part.compound = _COMPOUNDS[tuple(rest)]
        return True
    for size in range(min(len(rest), _LONGEST), 0, -1):
        if (name := tuple(rest[:size])) not in _NAMES:
            continue
        tail = rest[size:]
        while tail and _KINDS.get(tail[0]) == "form":
            tail = tail[1:]
        if not tail or tuple(tail) in _COMPOUNDS:
            part.name, part.group, part.compound = name, _NAMES[name], _COMPOUNDS.get(tuple(tail), "") if tail else ""
            return True
    return False


def _source(name: tuple[str, ...]) -> str:
    """같은 원료의 다른 이름을 하나로: 'cane sugar'·'sucrose' -> 'sugar'. 'coconut, coconut oil' 도 원료 하나다."""
    if name[-1] in _SAME_HEAD:
        return name[-1]
    while len(name) > 1 and name[0] in _PARTS and name[-1] in _SOURCES and name not in _SAME:  # 'arborio rice' -> 'rice'
        name = name[1:]
    return next((_SAME[name[:size]] for size in range(len(name), 0, -1) if name[:size] in _SAME), name[0])


def _hidden(part: _Part, words: set[str]) -> set[str]:
    """이 토막의 이름과 꾸미는 말에 드러나지 않은 원료일 수 있는 9종 밖 코드."""
    name, last = part.name, part.name[-1:]
    hidden = set(_HIDDEN.get(name, ()))
    # 괄호에 무엇을 적어도 숨은 원료의 경고는 남는다. 치즈·유청의 응고 효소가 동물 것이 아니라고 적힌 때만 다르다
    if part.group == "FOOD" and hidden == _CLOTTED and not part.linked and any(child.name in _CLOTTING and ("microbial", "quality") in child.words for child in part.children):
        hidden.clear()
    if part.group == "ADDITIVE" and not _ENZYME.isdisjoint(last) and words & _NOT_ANIMAL:
        hidden.clear()
    if last == ("vinegar",) and words & {"distilled", "white"}:  # 'distilled vinegar' 는 곡물 알코올로 만든다
        hidden.discard("apple")
    hidden.update(*(_ADDS[word] for word in words & _ADDS.keys()))
    if "sour" in words and last == ("cream",) or "cultured" in words and last in (("milk",), ("cream",), ("buttermilk",)):
        hidden |= _ORIGINS["yogurt"]
    if "extract" in words and _WATER_EXTRACT.isdisjoint(name):
        hidden.add("corn")
    if words & _DRIED and (not _LIQUID.isdisjoint((*last, *words & {"juice"})) or len(name) > 1 and last in (("milk",), ("cream",)) and name[0] in _SOURCES):
        hidden.add("corn")
    if last == ("sugar",) and words & {"powdered", "pulverized"}:  # confectioner's sugar 의 다른 이름이다. 전분이 든다
        hidden.add("corn")
    if name in (("chili",), ("chile",), ("chilli",)) and "powder" in words:  # 미국의 chili powder 는 대개 섞은 향신료다
        hidden |= {"corn", "mustard", "celery"}
    return hidden - _ANIMALS if "vegan" in words else hidden


def _weigh(part: _Part) -> None:
    """괄호에 적힌 실제 원료를 센다. 안쪽 괄호를 먼저 세어 두어야 한다."""
    for child in part.children:
        words = {word for word, _ in child.words}
        if "undisclosed" in (kind for _, kind in child.words):
            continue
        if child.compound:  # 'coating (chocolate (sugar, cocoa))'
            if child.lists(child.compound):
                part.real |= child.real
                part.kinds |= child.kinds
            continue
        if not child.name or child.name[-1] in _FILLER or child.group == "ADDITIVE" and child.name[-1] not in _REAL_ADDITIVE:
            continue
        part.real.add((child.name[0], _source(child.name)))
        part.kinds.add(child.group)
        if not _GRAIN.isdisjoint(child.name) and words.isdisjoint(("protein", "fiber", "fibre", "extract", "starch")):
            part.kinds.add("GRAIN")
        if not {"cocoa", "cacao"}.isdisjoint(child.name):
            part.kinds.add("COCOA")
        named = child.name in _OILS or child.name[:-1] in _OILS and child.name[-1] in ("oil", "olein", "stearin")
        part.oils = part.oils is not False and (named or child.nameless and bool(child.oils) and not child.linked)


@lru_cache(maxsize=2048)
def review(text: str, statement: bool = False) -> Review:
    """정리한 글(소문자가 아니어도 된다)을 읽는다. statement=True 는 혼입 문구다."""
    text = re.sub(" +", " ", _GREEK.sub(" ", text.lower().replace("\u03bcg", "mcg")))
    text = _FOOTNOTE.sub("", text)
    for pattern, name in _PHRASES:
        text = pattern.sub(name, text)
    text = _HYPHENED.sub(_join_hyphen, text)
    unknown: list[str] = []
    gaps: list[str] = []
    parts = _parts(text, statement, unknown, gaps)
    known = {id(part) for part in parts if _identify(part)}
    for part in reversed(parts):  # 괄호의 주인이 속보다 앞에 있다
        _weigh(part)
    undisclosed, nameless_oil, ingredients = False, False, 0
    by_default: set[str] = set()
    for part in parts:
        shown = " ".join(word for word, _ in part.words)
        kinds = {kind for _, kind in part.words}
        if "unknown" in kinds:
            continue
        hides = {word for word, kind in part.words if kind == "undisclosed"}
        owner = part.parent
        aside = owner is not None and bool(owner.name or owner.compound)
        if id(part) not in known:
            rest = {word for word, kind in part.words if kind not in ("number", "label")}
            header = part.after in (":", *_OPEN)
            if hides and kinds <= {"undisclosed", "quality", "number", "label", "form"}:
                pass
            elif kinds <= {"label"} and (header or statement) or not rest and aside:
                continue
            elif "use" in kinds and kinds <= {"use", "quality", "label"} and (header or aside):
                continue
            elif rest and aside and rest <= _ASIDE or shown in _CLAIMS and part.before in ("", ".", "\n") and part.after in (".", "\n"):
                continue
            else:
                gaps.append(f"{shown} ?")
                continue
        ingredients += 1
        # 여러 원료로 만든 것과 식물성 대체품은 속 성분이 있어야 한다
        if part.compound and not part.lists(part.compound) or "substitute" in kinds and (part.group == "FOOD" or not {"gelatin", "collagen"}.isdisjoint(part.name)) and not part.lists("FOOD"):
            gaps.append(f"{shown} ()")
        if hides:
            named = part.name or (owner.name if aside else ())
            colors = all(word.startswith("colo") for word in hides)
            undisclosed |= _COLOR_SOURCES.isdisjoint(named) if colors else not (part.lists("SPICE") or part.lists("FOOD")) or any("flavo" in word for word in hides)
        if part.group == "GENERIC":
            undisclosed |= not part.lists("FOOD")
        # 'sugar (powdered)' 처럼 괄호에 홀로 적은 품질 표시도 이름을 꾸민다
        words = {word for piece in (part, *(child for child in part.children if id(child) not in known)) for word, _ in piece.words}
        by_default |= _hidden(part, words)
        # 야자 씨(palm kernel)는 견과로 볼 수 있다. 열매 살에서 짠 palm oil 과 기름의 원료로 적은 palm 은 아니다
        if part.name[:1] == ("palm",) and ("kernel" in words or part.name == ("palm",) and not (owner and owner.nameless)):
            by_default.add("tree_nut")
        if part.nameless:
            nameless_oil |= part.linked or not part.oils
    return Review(tuple(unknown), tuple(gaps), undisclosed, frozenset(by_default), nameless_oil, ingredients)
