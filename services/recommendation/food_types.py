"""식품 품목 분류: 보고 있는 식품과 같은 품목(또는 대체품)만 추천하기 위한 규칙.

벡터 유사도만으로는 한국어 식품명끼리 무관한 상품도 0.5~0.6이 나온다('매일두유'~'한우 채끝' 0.57).
알레르기 검사로 진짜 비슷한 상품이 빠지면 점수만 넘은 엉뚱한 상품이 남았다. 그래서 품목을 비교한다.

- 서로 대체할 수 있는 것은 한 품목에 묶는다(우유·두유·아몬드·귀리 음료 = 마시는 우유류).
  알레르기 검사가 알레르기 성분이 든 것만 빼므로, 대두 알레르기면 두유 대신 아몬드·귀리 음료·우유가 남는다.
- 위에서부터 먼저 맞는 품목을 쓴다(갈비탕은 '갈비'가 아니라 국·탕, 김치찌개는 '김치'가 아니라 국·탕).
- 공백을 지우고 비교한다('피넛 버터 바' -> '피넛버터바').
"""
from __future__ import annotations

import re

from .medicine import is_pill_like, names_nutrient

# (품목, 이 품목으로 볼 말, 대체품까지 찾을 때 쓸 이름 검색어). 순서가 우선순위다.
_TYPES: list[tuple[str, str, tuple[str, ...]]] = [
    ("영양식", r"영양식|당뇨식|환자식|뉴케어|그린비아|더케어|케어메이트|하이뮨|프로틴음료|단백질음료|단백질쉐이크|프로틴쉐이크",
     ("영양식", "뉴케어", "그린비아", "단백질 음료")),
    ("건강기능식품", r"영양제|비타민|유산균|프로바이오틱스|콜라겐|오메가3|루테인|홍삼|밀크씨슬|마그네슘|아연정",
     ("영양제", "비타민", "콜라겐", "유산균")),
    ("국·탕·찌개", r"찌개|전골|(?<![사설])탕(?![수후])|해장국|국밥|미역국|된장국|육개장|스튜|수프",
     ("찌개", "탕", "국", "전골")),
    # 간편식은 하나로 묶으면 새우튀김에 파스타·떡볶이가 추천돼 종류별로 나눈다.
    ("튀김·까스", r"튀김|까스|가스(?!레인지)|깐풍기|깐쇼|탕수육|너겟|텐더|가라아게|크로켓|고로케",
     ("튀김", "까스", "돈까스", "치킨까스")),
    ("밥·도시락", r"볶음밥|덮밥|주먹밥|김밥|도시락|비빔밥|리조또|즉석밥|햇반", ("볶음밥", "도시락", "덮밥")),
    ("만두", r"만두|교자|딤섬", ("만두",)),
    ("떡·떡볶이", r"떡볶이|떡국떡|가래떡", ("떡볶이",)),
    ("피자·버거", r"피자|햄버거|핫도그|버거|샌드위치", ("피자", "핫도그")),
    ("밀키트", r"밀키트", ("밀키트",)),
    ("면", r"라면|우동|국수|쌀국수|파스타|스파게티|냉면|소바|짜장면|칼국수|당면|쫄면",
     ("라면", "국수", "우동", "쌀국수", "파스타")),
    ("간식바", r"프로틴바|단백질바|에너지바|시리얼바|그래놀라바|버터바|프로틴스틱|단백질스틱",
     ("프로틴바", "단백질바", "에너지바")),
    ("스프레드·잼", r"땅콩버터|피넛버터|아몬드버터|캐슈버터|잼|스프레드|누텔라|버터크림",
     ("땅콩버터", "아몬드버터", "잼", "스프레드")),
    ("과자·간식", r"과자|크래커|크리스프|쿠키|스낵|비스킷|비스켓|칩스?|쌀과자|웨하스|프레첼|젤리|사탕|캔디|초콜릿|초코(?!우유|라떼)|강정|약과|호두과자|팝콘",
     ("과자", "크래커", "쿠키", "쌀과자")),
    ("빵·베이커리", r"식빵|베이글|크루아상|크로와상|머핀|케이크|카스텔라|슈톨렌|모닝빵|바게트|빵",
     ("빵", "식빵", "쌀빵")),
    ("마시는 우유류", r"두유|베지밀|우유|아몬드브리즈|아몬드음료|아몬드밀크|오트밀크|귀리음료|오트음료|쌀음료|라이스밀크|코코넛밀크|락토프리",
     ("두유", "우유", "아몬드 음료", "아몬드브리즈", "귀리 음료", "오트밀크")),
    ("요거트·치즈", r"요거트|요구르트|요플레|치즈|크림치즈|버터(?!바)",
     ("요거트", "치즈")),
    ("음료", r"주스|쥬스|커피|녹차|홍차|보리차|탄산수|탄산음료|콜라|사이다|생수|이온음료|에이드|음료",
     ("주스", "음료", "차")),
    ("두부·콩가공", r"두부|유부|비지|콩국물",
     ("두부",)),
    ("김치·반찬", r"김치|깍두기|장아찌|젓갈|반찬|나물|무침|조림",
     ("김치", "반찬")),
    ("장·소스", r"간장|된장|고추장|쌈장|소스|케첩|마요네즈|드레싱|식초|참기름|들기름|올리브유|식용유|오일",
     ("소스", "간장", "된장")),
    ("수산물", r"새우|오징어|고등어|연어|참치|명태|대구|갈치|조기|전복|굴|홍합|낙지|문어|게살|어묵|생선",
     ("생선", "새우", "연어")),
    ("정육", r"한우|소고기|쇠고기|돼지고기|삼겹살|목살|항정살|등심|안심|채끝|차돌|우삼겹|갈비|불고기|닭고기|닭가슴살|닭다리|오리(?!지널)|양고기|스테이크|정육|햄(?!버거)|소시지|베이컨",
     ("한우", "돼지고기", "닭가슴살")),
    ("쌀·곡물", r"쌀|햅쌀|현미|찹쌀|잡곡|경기미|오트밀|귀리|보리|흑미|시리얼|그래놀라|퀴노아",
     ("쌀", "잡곡", "오트밀")),
    ("과일·채소", r"사과|귤|감귤|딸기|포도|바나나|망고|키위|토마토|감자|고구마|양파|당근|버섯|샐러드|채소|과일",
     ("과일", "채소", "샐러드")),
    ("꿀·시럽", r"(?<!꿀)꿀(?!픽|호떡|떡|팁)|벌꿀|조청|메이플시럽|아가베|올리고당|물엿",
     ("꿀", "벌꿀", "조청", "시럽")),
]
_COMPILED = [(name, re.compile(pattern, re.I), search) for name, pattern, search in _TYPES]

# 영어 상품명: (품목, 이 품목으로 볼 낱말, 후보를 이름으로 더 찾을 검색어). 품목 이름은 위 표와 같다.
# 영어는 마지막 명사가 품목이라 순서가 아니라 '가장 뒤에서 끝나는 말'을 고른다('Peanut Butter Cookies'는 과자).
_ENGLISH: list[tuple[str, str, tuple[str, ...]]] = [
    ("영양식", r"protein (?:shake|drink|powder)|meal replacement|nutrition(?:al)? (?:shake|drink)", ("protein shake", "protein powder")),
    ("건강기능식품", r"(?:multi)?vitamin(?: \w+)?(?: gumm(?:y|ie))?|supplement|probiotic|collagen(?: \w+)?|omega[ -]?3|melatonin|magnesium",
     ("vitamin", "probiotic", "collagen")),
    ("국·탕·찌개", r"soup|stew|broth|chowder|bisque|chili|bone broth|ramen soup", ("soup", "stew", "broth")),
    ("튀김·까스", r"nugget|tempura|chicken tender|corn dog|fish stick|mozzarella stick|onion ring|french frie|spring roll|egg roll",
     ("nuggets", "tempura", "tenders")),
    ("밥·도시락", r"fried rice|rice bowl|burrito bowl|risotto|sushi|frozen (?:meal|dinner|entree)", ("fried rice", "rice bowl", "risotto")),
    ("만두", r"dumpling|gyoza|potsticker|wonton|dim sum|pierogi", ("dumplings", "gyoza", "potstickers")),
    ("피자·버거", r"pizza|(?:ham|cheese)?burger(?: pattie| patty| bun)?|hot dog|sandwich|burrito|taco", ("pizza", "burger", "burrito")),
    ("면", r"mac(?:aroni)? (?:&|and|n) cheese|spaghetti|pasta|noodle|ramen|udon|soba|macaroni|penne|fettuccine|linguine|lasagna|"
           r"ravioli|rigatoni|fusilli|vermicelli|orzo", ("pasta", "noodles", "spaghetti", "ramen", "macaroni")),
    ("간식바", r"(?:protein|granola|energy|snack|cereal|nutrition|fruit|breakfast) bar", ("protein bar", "granola bar", "energy bar")),
    ("스프레드·잼", r"(?:peanut|almond|cashew|nut|seed|sunflower(?: seed)?|cookie|apple) butter(?: spread)?|jam|jelly|marmalade|"
                  r"fruit preserve|preserve|spread|nutella|hummus|tahini", ("peanut butter", "almond butter", "jam", "spread")),
    ("과자·간식", r"cookie|cracker|chip|crisp|snack|pretzel|popcorn|cand(?:y|ie)|chocolate|gumm(?:y|ie)|biscuit|wafer|rice cake|"
                r"brownie|trail mix|jerky|marshmallow|lollipop|puff|peanut butter cup|chocolate bar|"
                r"tortilla chip", ("cookies", "crackers", "chips", "pretzels", "chocolate", "snack")),
    ("아이스크림", r"ice cream(?: bar| sandwich)?|gelato|sorbet|sherbet|popsicle|frozen (?:yogurt|dessert)",
     ("ice cream", "gelato", "sorbet", "frozen dessert")),
    ("빵·베이커리", r"bread|bagel|muffin|cake|cupcake|croissant|donut|doughnut|bun|tortilla|pancake(?: mix)?|waffle|baguette|"
                  r"pastr(?:y|ie)|dinner roll|pita|scone|pie", ("bread", "bagels", "muffins", "cake", "tortillas")),
    ("마시는 우유류", r"milk|buttermilk|(?:soy|oat|almond|coconut)milk|creamer|half (?:&|and) half|milk (?:drink|beverage)|"
                    r"(?:soy|oat|almond|rice) (?:drink|beverage)", ("oat milk", "soy milk", "almond milk", "milk", "creamer")),
    ("요거트·치즈", r"yogh?urt|kefir|cheese(?: slice| stick| block)?|cheddar|mozzarella|parmesan|butter|margarine|sour cream|"
                  r"cream cheese|whipping cream|heavy cream|ghee", ("yogurt", "cheese", "butter")),
    ("음료", r"juice|coffee|tea|soda|cola|water|lemonade|drink|beverage|kombucha|espresso|smoothie|seltzer", ("juice", "coffee", "tea", "drink", "water")),
    ("두부·콩가공", r"tofu|tempeh|edamame", ("tofu", "tempeh")),
    ("김치·반찬", r"kimchi|pickle|sauerkraut", ("kimchi", "pickles")),
    ("장·소스", r"sauce|ketchup|mayo(?:nnaise)?|mustard|dressing|vinegar|(?:olive|vegetable|canola|avocado|sesame|coconut|"
               r"sunflower|cooking) oil|oil|salsa|gravy|marinade|seasoning|syrup sauce", ("sauce", "ketchup", "mayonnaise", "dressing", "oil")),
    ("수산물", r"salmon|tuna|shrimp|prawn|crab(?: cake| leg| meat)?|lobster|cod|tilapia|fish|scallop|clam|oyster|mussel|sardine|"
             r"anchov(?:y|ie)|squid|calamari|seafood|halibut|trout", ("salmon", "tuna", "shrimp", "fish")),
    ("정육", r"beef|pork|chicken|turkey|lamb|steak|bacon|ham|sausage|ribeye|sirloin|meatball|salami|pepperoni|brisket|deli meat",
     ("beef", "chicken", "pork", "sausage", "bacon")),
    ("쌀·곡물", r"rice|oat|oatmeal|cereal|granola|quinoa|barley|muesli|grits|couscous|flour|lentil", ("rice", "oatmeal", "cereal", "granola")),
    ("과일·채소", r"apple|banana|orange|grape|strawberr(?:y|ie)|blueberr(?:y|ie)|mango|avocado|tomato|potato|onion|carrot|broccoli|"
                r"spinach|lettuce|mushroom|salad|vegetable|fruit|berr(?:y|ie)|pineapple|peach|eggplant|squash", ("fruit", "vegetables", "salad")),
    ("달걀", r"eggs|egg whites", ("eggs",)),
    ("견과", r"nuts|almonds|cashews|walnuts|pecans|pistachios|hazelnuts|macadamias|peanuts|(?:sunflower|pumpkin|chia) seeds",
     ("almonds", "cashews", "walnuts", "pistachios", "peanuts", "nuts", "seeds")),
    ("꿀·시럽", r"honey|maple syrup|syrup|agave|molasses", ("honey", "maple syrup")),
]
_ENGLISH_COMPILED = [(kind, re.compile(rf"(?<![a-z])(?:{p})(?:e?s)?(?![a-z])", re.I)) for kind, p, _ in _ENGLISH]
# 이 뒤는 품목이 아니라 맛·용량·재료 설명이다('Canned Tuna in Water', 'Cereal with Honey')
_ENGLISH_TAIL = re.compile(r"(?<!\s)\s*(?:[,|(\[]|\s[-–—]\s|\s(?:with|in|for|made|from|w/)\s).*", re.I | re.S)


# 다른 상품의 맛으로 흔히 쓰는 말. 이 말만으로는 식품 이름이 아니다('Vitamin C 1000 mg Honey Lemon', 'Protein Powder, Chocolate Chip')
_FLAVOR = re.compile(r"\b(?:(?:chocolate|mint|choc) chips?(?: cookie(?: dough)?)?|cookie dough|cookies? (?:&|and|n|'n'?) cr(?:e|\u00e8)[ae]?me?|(?:chocolate |fudge )?brownie(?: batter)?|birthday cake|cinnamon roll|cereal milk|fruity (?:pebbles )?cereal|"
                     r"peanut butter(?: cup)?|vanilla ice cream|oatmeal chocolate chips?|chocolate|cocoa|honey|fruits?(?: punch)?|(?:straw|blue|rasp|black|elder|cran)?berr(?:y|ies)|orange|apple|grape|banana|mango|pineapple|peach|gumm(?:y|ies))\b", re.I)
_MADE_OF_PROTEIN = r"(?:bar|crisp|chip|puff|cereal|granola|pancake|waffle|brownie|bread|bagel|pasta|noodle|oatmeal|yogurt|shake|drink(?! mix)|cookie|muffin|ball|bite|snack|water|coffee|milk|burger|nugget|cracker|pretzel|ice)s?\b"
# 맛 이름이 뒤에 와도 단백질 보충제다('Whey Protein Powder, Chocolate Brownie'). 바로 뒤가 음식이면('Whey Protein Bar') 아니다
_PROTEIN = re.compile(rf"\b(?:protein (?:(?:isolate|concentrate|hydrolysate|blend) )?(?:powder|drink mix|shake mix)|protein (?:isolate|concentrate|hydrolysate|blend)|mass gainer|meal replacement (?:shake )?(?:powder|mix))s?\b(?![ -]{_MADE_OF_PROTEIN})", re.I)
# 'powder' 없는 이름: 'Pea Protein', 'Organic Protein Vanilla 1 lb', '100% Whey'. 'High Protein', '20g Protein', 'Textured Protein' 은 식품의 설명이다
_BARE_PROTEIN = re.compile(r"(?<!high )(?<!textured )(?<!vegetable )(?<!\dg )(?<!\d g )(?<!grams )(?<!of )\b(?:(?:(?:whey|casein|plant(?:[ -]based)?|vegan|pea|hemp|rice|soy|egg white|bone broth|beef|collagen) )?protein|whey|casein)\b(?![ -](?:coffee|latte)\b)", re.I)
# 이름 어디에 있든 가루가 아닌 것. 'Cookies & Cream', 'Cookie Dough', 'Iced Coffee' 는 맛이다
_NOT_POWDER, _VOLUME = re.compile(rf"\b{_MADE_OF_PROTEIN}", re.I), re.compile(r"\b\d+ ?(?:fl\.? ?oz|ml)\b", re.I)
_PROTEIN_FLAVOR = re.compile(r"\b(?:cookies? (?:&|and|n|'n'?) cr\w+|cookie dough|brownie batter|peanut butter(?: cup)?|birthday cake|cinnamon roll|cereal milk|vanilla ice cream|(?:iced )?(?:coffee|latte)|(?:milk )?chocolate(?! chip cookie)|superfoods?|greens)\b", re.I)


def _english_type(text: str) -> str | None:
    text = re.sub(r"\s+", " ", text)
    if is_pill_like(text):
        return "건강기능식품"
    if is_protein_powder(text):
        return "영양식"
    for part in (_ENGLISH_TAIL.sub("", text), text):
        # 가장 뒤에서 끝나는 말, 같으면 더 긴 말('Peanut Butter'는 버터가 아니라 스프레드)
        hits = [(m.end(), -m.start(), kind) for kind, pattern in _ENGLISH_COMPILED for m in pattern.finditer(part)]
        if hits:
            return max(hits, key=lambda h: h[:2])[2]
    return None


def names_food(name: str | None, flavor: bool = False) -> bool:
    """식품 말이 이름에 있는가. flavor 가 아니면 맛으로 쓰는 말은 세지 않는다."""
    rest = name or "" if flavor else _FLAVOR.sub(" ", name or "")
    return any(pattern.search(rest) for kind, pattern in _ENGLISH_COMPILED if kind not in ("영양식", "건강기능식품"))


# 식품 말이 함께 있어도 먹는 것이 아닌 이름
_BODY_CARE = re.compile(r"\b(?:lotions?|shampoos?|conditioners?|(?:body|face|facial|hand|foot|eye|night) (?:wash|creams?|butter|scrubs?|oil|masks?)|soaps?|cleansers?|moisturi[sz]ers?|serums?|perfumes?|lip (?:balms?|gloss|scrubs?)|lipsticks?|tooth ?pastes?|deodorants?)\b", re.I)


def is_edible(name: str | None) -> bool:
    """식품 말이 있는 이름인가. 'Milk & Honey Body Lotion' 은 아니다."""
    return (names_food(name) or food_type(name) is not None) and not _BODY_CARE.search(name or "")


def is_protein_powder(name: str | None) -> bool:
    name = re.sub(r"\s+", " ", name or "")
    if _PROTEIN.search(name):
        return True
    head = _ENGLISH_TAIL.sub("", name)  # 'Pea Protein, Great for Shakes' 의 뒤는 맛과 설명이다
    head = head if _BARE_PROTEIN.search(head) else name
    found = _BARE_PROTEIN.search(head)
    if not found and re.search(r"\bpowder\b", name, re.I) and not names_food(name, flavor=True):  # 'Unflavored Powder 25g Protein'. 'Peanut Butter Powder 8g Protein' 은 식품이다
        found = re.search(r"\bprotein\b", name, re.I)
    if not found or _VOLUME.search(name):
        return False
    rest = head[:found.start()] + " , " + _PROTEIN_FLAVOR.sub(" ", head[found.end():])
    return not (_NOT_POWDER.search(rest) or names_food(rest))


def is_unnamed_supplement(name: str | None) -> bool:
    """제형이 없어도 보충제로 볼 이름인가: 'Vitamin C 1000 mg', 'Joint Support'. 식품 말이 있으면 아니다('Vitamin D Whole Milk')."""
    name = name or ""
    nutrient, benefit, only = names_nutrient(name)
    if not (nutrient or benefit or only) or re.search(r"\b(?:bars?|puddings?|gum)\b", name, re.I):
        return False
    if not (nutrient or benefit) and is_protein_powder(name):  # 상표만으로는 보충제 표를 요구하지 않는다. 단백질의 원료는 full_label() 이 본다
        return False
    name = re.sub(r"\bin\b.*", "", name, flags=re.I)  # 'Vitamin D3 in Olive Oil' 의 기름은 담은 것이다
    if only or benefit or re.search(r"\d ?(?:mg|mcg|iu|billion)\b|flavou?r|powder|liquid|chews?\b", name, re.I):
        return not names_food(name)  # 'Vitamin C 1000 mg Honey Lemon' 의 꿀은 맛이다
    return not names_food(name, flavor=True)


def is_headed_by(pattern: re.Pattern[str], name: str | None) -> bool:
    """영어 상품명의 마지막 식품 말이 pattern 인가. 'Oat Milk' 는 우유류이고 'Oat Milk Chocolate' 은 아니다."""
    text = _ENGLISH_TAIL.sub("", re.sub(r"\s+", " ", name or "").strip())
    last = max((m.end() for _, kind in _ENGLISH_COMPILED for m in kind.finditer(text)), default=0)
    return any(m.end() >= last for m in pattern.finditer(text))


def food_type(name: str | None, category: str | None = None) -> str | None:
    """상품명으로 품목을 정하고, 모르면 분류 경로로 정한다(분류가 '도시락'인 파스타는 면). 모르면 None."""
    for text in (name, category):
        flat = re.sub(r"\s+", "", text or "")
        for kind, pattern, _ in _COMPILED:
            if pattern.search(flat):
                return kind
        if kind := _english_type(text or ""):
            return kind
    return None


def type_search_terms(kind: str) -> tuple[str, ...]:
    """같은 품목(대체품 포함) 후보를 이름으로 더 찾을 때 쓰는 검색어."""
    return tuple(term for name, _, search in _TYPES + _ENGLISH if name == kind for term in search)


# 품목을 모를 때 '같은 상품군'으로 볼 공통 단어에서 빼는 말(용량·포장·판매 문구).
_GENERIC = re.compile(r"^(?:\d.*|[a-z]{1,2}|개입|묶음|박스|세트|선물|증정|무료배송|국내산|대용량|"
                      r"organic|natural|fresh|original|classic|premium|pack|count|the|and|with|for|free|raw|whole|dried|frozen|canned|"
                      r"large|small|mini|value|size|bag|box|ounces?|pounds?|style|flavou?r(?:ed)?)$", re.I)


def same_kind(query_kind: str | None, name: str, category: str | None, query_words: list[str]) -> bool:
    """후보가 보고 있는 식품과 같은 품목인가. 품목을 모르면 핵심 단어가 상품명에 들어 있어야 같은 품목으로 본다."""
    if query_kind is not None:
        return food_type(name, category) == query_kind
    flat = re.sub(r"\s+", "", name or "").lower()
    return any(w.lower() in flat for w in query_words if len(w) >= 2 and not _GENERIC.match(w))
