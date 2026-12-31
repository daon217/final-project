"""일반 상품(식품 아님) 품목 분류: 보고 있는 상품과 같은 품목만 추천하기 위한 규칙 (식품은 food_types.py).

노트북 페이지에 키스킨·외장하드 케이스가 후보로 섞여, 랭커가 전부 버리면 '비슷한 상품 없음'이 되고
유사도 순으로 대신 보여주면 액세서리가 나왔다. 그래서 액세서리를 먼저 가려내고 품목을 비교한다.

- 액세서리를 가장 먼저 본다('노트북 키스킨'은 노트북이 아니라 액세서리).
- 상품명에 품목 이름이 없어도 사양으로 정한다('삼성전자 NT200B5C i5 4G SSD128G Win10' -> 노트북·PC).
- 수집된 분류(예: '프라이팬')가 있으면 그것을 먼저 쓴다.
"""
from __future__ import annotations

import re

ACCESSORY = "액세서리"

# (품목, 이 품목으로 볼 말, 같은 품목 후보를 이름으로 더 찾을 검색어). 순서가 우선순위다.
_TYPES: list[tuple[str, str, tuple[str, ...]]] = [
    # '파우치 증정'·'케이스 포함'은 덤이라 본품으로 본다. '리커버'(책)는 커버 아님.
    # 마우스·키보드는 'for MacBook'이 붙어도 그 자체가 품목이다(맥북 검색에 안 섞인다). 마우스 패드·키보드 커버는 아래 액세서리.
    # 둘 다 적힌 세트('Keyboard Mouse Set')는 '키보드·마우스'로 두고 마우스·키보드 어느 검색과도 같은 품목(_FAMILY).
    ("키보드·마우스", r"^(?=.*(?:마우스|mouse|mice)(?!\s?(?:패드|pad)))(?=.*(?:키보드|keyboard)(?!\s?(?:커버|cover|스킨|skin)))",
     ("키보드", "마우스")),
    ("마우스", r"(?:마우스|mouse|mice)(?!\s?(?:패드|pad))", ("마우스", "mouse")),
    ("키보드", r"(?:키보드|keyboard)(?!\s?(?:커버|cover|스킨|skin))", ("키보드", "keyboard")),
    (ACCESSORY, r"(?:키스킨|키캡|케이스|보호필름|필름|파우치|거치대|스탠드|충전기|케이블|어댑터|(?<!리)커버|스킨|젠더|도킹"
               r"|허브|hub|슬리브|sleeve|마우스\s?패드|mouse\s?pad"
               # 영문 액세서리: 'USB-C Hub for MacBook', 'Sleeve for Laptop' 처럼 기기 '용'이라고 적힌 것
               r"|\bfor\s+(?:apple\s+)?(?:macbook|laptop|notebook|ipad|iphone|galaxy))"
               r"(?!\s?(?:증정|포함|제공))", ()),
    # 영문 액세서리. 'with Charger'(덤)와 'Charging Case'(이어폰 구성품)는 본품으로 본다.
    (ACCESSORY, r"(?:iphone|ipad|galaxy|macbook|phone|laptop|tablet|airpods|kindle)\b(?:(?!\bwith\b).){0,80}?(?<!charging )\b(?:case|cover|skin|sleeve)s?\b"
               r"|\b(?:phone|laptop|tablet|monitor|headphone|headset)\s+(?:stand|mount|holder|arm|bag|charger|cable)s?\b"
               r"|\bscreen protectors?\b|(?<!with )(?<!and )\b(?:chargers?|power adapters?|(?:usb-?c|hdmi|lightning|charging) cables?)\b", ()),
    ("스마트폰", r"스마트폰|휴대폰|아이폰|iphone|smartphone|cell phone|galaxy\s?(?:[sza]\d|note)|pixel \d|갤럭시\s?[sz]\d|갤럭시\s?노트|sm-[sfn]\d{3}", ("스마트폰", "갤럭시", "아이폰", "smartphone", "iphone", "galaxy")),
    ("태블릿", r"태블릿|아이패드|ipad|갤럭시\s?탭|galaxy tab|(?:android|kindle|fire|samsung|lenovo)\b.{0,80}\btablet\b|\btablet (?:pc|computer)",
     ("태블릿", "아이패드", "갤럭시탭", "tablet", "ipad")),
    ("모니터", r"모니터|(?<!baby )(?<!pressure )(?<!rate )(?<!glucose )(?<!oxygen )\bmonitors?\b", ("모니터", "monitor")),
    # 음향: 이어폰·헤드폰·스피커를 서로 섞지 않는다. '에어팟 케이스'는 위의 액세서리가 먼저 잡는다.
    ("이어폰", r"이어폰|이어버드|에어팟|airpods|갤럭시\s?버즈|galaxy\s?buds|earbuds?|earphones?|in-ear", ("이어폰", "earbuds", "airpods")),
    ("헤드폰", r"헤드폰|헤드셋|headphones?|headset|over-ear", ("헤드폰", "headphones")),
    ("스피커", r"스피커|사운드바|speakers?|soundbar", ("스피커", "speaker")),
    # 노트북과 데스크탑은 이름에 분명히 적혀 있을 때만 나눈다('게이밍 노트북' 검색에 '게이밍 PC' 본체가 섞이지 않게).
    ("노트북", r"노트북|갤럭시\s?북|lg\s?그램|맥북|macbook|씽크패드|thinkpad"
               # 영문 laptop: 'Mouse for Laptop'·'Sleeve for Laptop'은 위의 마우스·액세서리 규칙이 먼저 잡는다
               r"|laptop|notebook", ("노트북", "갤럭시북", "그램")),
    ("데스크탑·PC", r"데스크[탑톱]|desktop|본체|게이밍\s?pc|미니\s?pc|올인원\s?pc", ("데스크탑", "본체")),
    # 사양 단어(i5·라이젠·Win10)만 있으면 노트북인지 본체인지 모른다 -> 둘 다와 같은 품목으로 본다(_FAMILY).
    ("노트북·PC", r"(?<![a-z0-9])i[3579](?![0-9])|라이젠|ryzen|울트라\s?[579](?![0-9])|win(?:dows)?\s?1[01]",
     ("노트북", "갤럭시북", "그램", "데스크탑")),
    # 그래픽카드는 노트북·PC 규칙 뒤에 본다: 'Ryzen 7 ... RTX 4070' 노트북·'게이밍 PC ... RTX5060' 본체가 그래픽카드로 잡히지 않게
    ("그래픽카드", r"그래픽\s?카드|graphics\s?card|video\s?card|지포스|geforce|라데온|radeon|(?<![a-z])[rg]tx\s?\d{3,4}",
     ("그래픽카드", "지포스", "geforce", "radeon")),
    ("저장장치", r"외장\s?하드|외장\s?ssd|usb\s?메모리|메모리\s?카드|sd\s?카드|(?:external|portable) (?:hard drive|hdd|ssd)|(?:usb )?flash drive|thumb drive|(?:sd|memory) card",
     ("외장하드", "외장SSD", "external hard drive", "portable ssd", "flash drive")),
]
_COMPILED = [(name, re.compile(pattern, re.I), search) for name, pattern, search in _TYPES]


def product_type(name: str | None, category: str | None = None) -> str | None:
    """수집된 분류가 있으면 그것을 품목으로 쓰고('생선 저장 케이스'는 밀폐용기), 없으면 상품명으로 정한다. 모르면 None."""
    cat = (category or "").strip()
    if cat and cat.lower() != "product":
        return cat
    for kind, pattern, _ in _COMPILED:
        if pattern.search(name or ""):
            return kind
    return None


def product_search_terms(kind: str) -> tuple[str, ...]:
    return next((search for name, _, search in _COMPILED if name == kind), ())


# 어느 쪽인지 모르는 품목 -> 그 품목과 함께 볼 수 있는 품목 (사양만 있는 PC, 키보드·마우스 세트)
_FAMILY = {"노트북·PC": {"노트북", "데스크탑·PC"}, "키보드·마우스": {"키보드", "마우스"}}


def product_same_kind(query_kind: str | None, name: str, category: str | None) -> bool:
    """후보가 보고 있는 상품과 같은 품목인가. 품목을 모르면 액세서리만 뺀다.
    어느 쪽인지 모르는 품목(_FAMILY: 사양만 있는 '노트북·PC', '키보드·마우스' 세트)은 양쪽과 같은 품목으로 본다."""
    kind = product_type(name, category)
    if query_kind is not None:
        same = lambda k: (k == query_kind or query_kind in _FAMILY.get(k, ()) or k in _FAMILY.get(query_kind, ()))
        # 수집 분류가 넓으면('디지털/가전') 분류로는 안 맞아도 상품명 품목이 맞으면 같은 품목('무선 게이밍 마우스 G304')
        return same(kind) or (query_kind != ACCESSORY and same(product_type(name)))
    return kind != ACCESSORY
