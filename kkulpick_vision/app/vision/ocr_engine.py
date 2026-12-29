"""
[ocr_engine.py]
PaddleOCR(`lang='korean'`) / Windows Native OCR 싱글톤(Singleton) 엔진과,
1) Phase 1 멀티 쇼핑몰 레이아웃 적응형 상품명 추출 및 다중 신호 카테고리 분류(식품/화장품 vs 일반 상품)
2) Phase 2 표 구조·오타 허용 앵커(Anchor) 키워드 탐색 및 다중 앵커 후보 반환
3) 전처리된 ROI 이미지에서 정규표현식(Regex) + 한국어 OCR 오타 보정 기반 성분표 정제 로직을 담당합니다.
"""

import logging
import re
import threading
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union
import numpy as np

from app.config import settings

logger = logging.getLogger(__name__)


# 한 글자로 표기되는 알레르기 원료(성분표의 '밀', '게' 등). 1글자 노이즈 제거에서 제외한다(#62).
ALLERGEN_SINGLE_CHARS = frozenset({"밀", "게", "잣", "굴", "깨", "콩"})
# '…산'으로 끝나지만 원산지가 아닌 성분(아황산류는 알레르기 표시 대상).
ACID_INGREDIENTS = frozenset(
    {"아황산", "구연산", "젖산", "초산", "사과산", "주석산", "인산", "호박산", "규산", "빙초산", "아스코르빈산", "글루탐산", "폴리감마글루탐산", "히알루론산"}
)

# ==============================================================================
# Phase 1: 전 쇼핑몰 호환 레이아웃 기반 상품명 추출 & 다중 신호 카테고리 분류 규칙 (한·영 통합)
# ==============================================================================
_MAIN_PRICE_RE = re.compile(
    r"(?:\d{1,3}(?:,\d{3})+|\b\d{4,8})\s*원|₩\s*\d{1,3}(?:,\d{3})+|"
    r"(?<![A-Za-z])KRW\s*(?:\d{1,3}(?:[,|.]\d{3})+(?:\.\d{1,2})?|\d{1,3}\s+\d{3}(?!\d)|\d{3,8}(?:\.\d{1,2})?)|"
    r"(?:US\s*)?\$\s*\d{1,4}(?:,\d{3})*(?:[.\s]\d{2})?|"
    r"\bUSD\s*\d{1,4}(?:,\d{3})*(?:\.\d{2})?|"
    r"[€£]\s*\d{1,4}(?:,\d{3})*(?:\.\d{2})?|"
    r"[¥￥]\s*\d{1,3}(?:,\d{3})+",
    re.IGNORECASE,
)
_UNIT_PRICE_PAREN_RE = re.compile(
    r"\([^)]*(?:100\s*g|10\s*g|100\s*ml|10\s*ml|개당|캡슐당|정당|포당|매당|원\s*/|"
    r"/\s*(?:fluid\s*ounces?|fl\.?\s*oz\.?|oz|ounce|count|ct|lb|lbs|kg|g|ml|each|serving)\b|"
    r"per\s*(?:fluid\s*ounces?|fl\.?\s*oz\.?|oz|ounce|count|serving))[^)]*\)",
    re.IGNORECASE,
)
_UNIT_PRICE_TRAILING_RE = re.compile(
    r"(?:\(\s*)?[\$€£¥]?\s*\d+(?:\.\d+)?\s*(?:[^\s/\d]{0,3}|cents?)\s*(?:/|per\s+)\s*"
    r"(?:fluid\s*ounces?|fl\.?\s*oz\.?|lb|lbs|oz|ounce|ea|each|ct|count|100\s*g|100\s*ml|g|kg|ml|serving)\b(?:\s*\))?",
    re.IGNORECASE,
)
_SECONDARY_PRICE_NOISE_RE = re.compile(
    r"배송비|택배비|택배배송|일반배송|반품비|교환비|도서산간|적립|포인트|캐시|머니|쿠폰|코드\s*적용\s*시|"
    r"최대\s*(?:\d|KRW|USD|EUR|GBP|JPY|[₩$€£¥])|할인\s*받기|"
    r"정가\s*[:：]?|첨가\s*[:：]\s*KRW|정상가|소비자가|권장소비자가|약\s*(?:KRW|USD|EUR|GBP|JPY|[₩$€£¥])|approx(?:imately)?\.?|"
    r"기타\s*사용|중고|최저\s*가격|used\s*(?:&|and)\s*new|other\s+sellers|new\s+from|"
    r"수입\s*요금|배송\s*상세|적합한\s*주문|이상\s*(?:구매|주문|$)|KRW\s*[\d,\s]+이상|"
    r"100\s*g|10\s*g|100\s*ml|10\s*ml|1\s*개당|개당|캡슐당|정당|포당|매당|원\s*/|"
    r"shipping|delivery\s*(?:fee|cost)?|import\s*charges|orders?\s*over|list\s*price|typical\s*price|was\s*[:$]|(?:\byou\s*save|yousave|\bsave)\s*(?:[$€£]|\d)|"
    r"extra\s*\d+%\s*off|\$\s*\d+\+|get\s*\$\d+\s*off|gift\s*card|store\s*card|credit\s*card|visa\s*card|(?:on|upon)\s*approval|no\s*annual|apply\s*for|you'?re\s+invited|"
    r"/\s*(?:fluid\s*ounces?|fl\.?\s*oz\.?|oz|ounce|count|ct|lb|lbs|kg|100\s*g|100\s*ml|each|serving)\b|per\s*(?:fluid\s*ounces?|fl\.?\s*oz\.?|oz|ounce|count|serving)",
    re.IGNORECASE,
)
_REVIEW_ANCHOR_RE = re.compile(
    r"상품평|명이상\s*구매|구매했|\d[\d,]*\s*개?\s*(?:리뷰|상품평|후기|구매평)|"
    r"리뷰\s*\(?\s*\d|별점|평점\s*\d|★{1,}\s*[0-5]\.\d|[*★☆]\s*[0-5]\.\d|\*{3,}|★{2,}|\+{3,}|"
    r"\b[345]\.\d\s*[^0-9\n]{0,14}\(\s*(?:최근|\d[\d,]*)|^\s*[345]\.\d\s*\d{1,3}(?:,\d{3})+\s*$|최근\s*\d+개월|"
    r"원산지\s*[:：•·]|"
    r"\d[\d.,]*\s*[kKmM]?\s*(?:global\s*)?(?:rating[s5]?|reviews?)|[345]\.\d\s*out\s*of\s*5|customer\s*reviews?",
    re.IGNORECASE,
)
_BUY_BUTTON_RE = re.compile(
    r"장바구니|바로\s*구매|즉시\s*구매|지금\s*구매|구매하기|선물하기|오늘드림|정기배송\s*신청|주문하기|"
    r"add\s*to\s*(?:cart|bag|basket)|buy\s*now|subscribe\s*&\s*save",
    re.IGNORECASE,
)
_BELOW_HERO_BOUNDARY_RE = re.compile(
    r"report\s+an\s+issue\s+with\s+this\s+product|see\s+all\s+product\s+specifications|"
    r"other\s+sellers\s+on\s+amazon|함께\s*비교하면\s*좋을\s*상품|오늘의\s*판매자\s*특가",
    re.IGNORECASE,
)
_BREADCRUMB_RE = re.compile(r"[가-힣A-Za-z0-9·/]+\s*(?:[>›〉≫▸]|->)\s*[가-힣A-Za-z0-9·/]+")

_NON_TITLE_LINE_RE = re.compile(
    r"^\s*[\d,.\s~+\-×x*()%/]+(?:원|%|개|점|건|명|위|차|일|시간|분|초|p|P|원씩|oz|lb|ml|fl\s*oz|ct|count)?\s*$|"
    r"^\s*\d+(?:\.\d+)?\s*(?:g|kg|ml|l|개|입|팩|봉|병|매|정|포|박스|세트)\s*[x×*]\s*\d+\s*(?:개|입|팩|봉|병|박스)?\s*$|"
    r"https?://|www\.|\.co\.kr|\.com\b|localhost|127\.0\.0\.1|"
    r"100\s*g당|10\s*g당|100\s*ml당|10\s*ml당|1\s*개당|최저\s*단위가|단위가격|"
    r"와우쿠폰|와우회원|쿠폰할인|쿠폰적용가|일반할인가|즉시할인가|최대혜택가|혜택가|판매가|정상가|정가|할인가|카드할인|청구할인|무이자|할부|적립금|캐시\s*적립|최대\s*(?:\d[\d,]*\s*(?:원|%|p|점)|KRW|USD)|"
    r"무료배송|무료\s*배송|무료반품|배송비|택배비|로켓배송|로켓프레시|로켓와우|로켓직구|판매자로켓|판매자배송|샛별배송|낮배송|새벽배송|오늘출발|오늘드림|당일발송|당일출고|빠른배송|방문설치|직접설치|화물택배|착불|"
    r"내일\s*\(?[월화수목금토일]?\)?.*도착|모레.*도착|도착\s*예정|도착\s*보장|출발\s*예정|발송\s*예정|"
    r"장바구니|바로\s*구매|즉시\s*구매|지금\s*구매|구매하기|선물하기|찜하기|공유하기|톡톡문의|문의하기|비교하기|모든\s*옵션|옵션\s*보기|옵션\s*선택|색상\s*선택|사이즈\s*선택|수량\s*선택|필수\s*옵션|추가\s*상품|다른\s*판매자|판매자\s*[:：]|브랜드관|브랜드샵|공식스토어|공식몰|스토어\s*찜|알림받기|"
    r"\d+\s*(?:개|봉|팩|병|박스)\s*사면.*절약|절약\s*금액|구매많음|판매\s*\d+위|배송비\s*포함|쿠팡추천|BEST\s*AWARDS|함께\s*비교하면|오늘의\s*판매자|추천\s*이런건\s*어때요|상품\s*이미지\s*더보기|구매\s*전\s*확인하세요|쿠팡상품번호|수입방식\s*[:：]|섭취방법\s*[:：]|"
    r"상품평|명이상\s*구매|구매했|별점|평점|★{2,}|\*{3,}|[*★☆]\s*[0-5]\.\d|최근\s*\d+개월|원산지\s*[:：•·]|^\s*원산지\b|상세설명\s*참조|상세페이지\s*참조|컨텐츠\s*참조|콘텐츠\s*참조|개당\s*중량|"
    r"로그인|회원가입|고객센터|마이페이지|마이쿠팡|주문조회|카테고리|전체메뉴|검색해보세요|검색어를\s*입력|무엇이든\s*검색|즐겨찾기|북마크|새\s*탭|입점신청|사업자정보|"
    r"커뮤니티\s+쇼핑|베스트\s+신상품|랭킹\s+업데이트|이벤트\s+기획전|품절임박|재입고\s*알림|"
    r"꿀픽|kkulpick|gemini에게|사이드\s*패널|추천\s*상품\s*보기|성분표\s*탐색|"
    r"\d{2,3}(?:\.\d+)?%\s*(?:긍정적?|positive|만족|금전적?|금잠\d*적?)|[\(\[]\s*\d{4,}\s*[\)\]]?$|판매자의\s*다른|seller'?s\s*other|other\s*items|"
    r"official\s+.+\s+store|ebay\s*store|^\s*[-–—]?\s*원래\s*제목\s*표시\s*$|^\s*see\s+original\s+(?:title|listing)\s*$|"
    r"^\s*상태\s*[:：]|new\s+with\s+box|new\s+without\s+box|^\s*수량\s*[:：]|개\s*판매[됨됩]|오늘\s*기개\s*판매|코드\s*적용\s*시|상세\s*정보\s*보기|가격\s*(?:상세|산세)\s*(?:정보|전보)|^\s*[메에]시지\s*$|^\s*US\s*Shoe\s*Size\s*[:：]?|^\s*C이아\s*[:：]|extra\s*\d+%\s*off|모든\s*카테고리|어드밴스드|관심\s*목록|도움말\s*및\s*문의|오늘의\s*특가|^\s*내\s*eBay\b|"
    r"스토어\s*방문(?:하기)?|지속가능성\s*속성|프라임\s*(?:멤버|가입|독점)|이\s*가격은\s*아마존|만\s*제공됩니다|언제든지\s*취소|이미\s*회원이십니까|"
    r"^\s*배송\s+[A-Za-z가-힣0-9]+|^\s*판매\s+[A-Za-z가-힣0-9]+|^\s*반품\s+20\d{2}년|반품\s*가능|^\s*결제\s+거래\s*보안|거래\s*보안|출고처\s*[:：]|목록에\s*추가|이\s*품목\s*정보|전체\s*뷰를\s*보려면|적합한\s*주문|수입\s*요금|배송\s*상세\s*내용|"
    r"^\s*(?:양장본|단행본|문고본|페이퍼백|하드커버|나선형\s*바운드|오디오북|킨들|전자책|paperback|hardcover|spiral[\s-]*bound|kindle\s*edition|audiobook)\s*$|"
    r"새로\s*구매|기타\s*사용|최저\s*가격|모든\s*형식\s*및\s*에디션|재고\s*있음|배송지\s*[:：]|배송\s*/\s*판매자|선물\s*옵션|결제\s*단계에서|자세히\s*보기|신속한\s*배송|주문\s*기한|"
    r"^\s*기준\s*.+저자|형식\s*[:：]?\s*(?:단행본|양장본|문고본|페이퍼백)|^\s*부\s*[:：]|베스트\s*[셀실]러|이\s*제품\s*또는\s*셀러|저자\s*팔로우|[샘생]플\s*읽기|"
    r"고객\s*서비스|오늘의\s*[딜일]|레지스트리|기프트\s*카드|기프트\s*아이디어|최다\s*판매자|계정\s*및\s*목록|쇼핑하기\s*$|^\s*(?:브랜드|브래드|색상|상품\s*무게|작동\s*모드|팩\s*수|객수)\s*$|"
    r"ships?\s+from|sold\s+by|returns?\s+eligible|eligible\s+for\s+return|returnable\s+until|secure\s+transaction|see\s+details|you'?re\s+invited\s+to\s+apply|amazon\s+(?:store|gift|visa)\s+card|(?:on|upon)\s+approval|get\s*\$\d+\s*off|limited\s+time\s+deal|top\s+highlights|features\s*&\s*specs|item\s+details|see\s+all\s+product\s+specifications|report\s+an\s+issue|other\s+sellers\s+on\s+amazon|no\s+import\s+charges|eligible\s+orders\s+over|fastest\s+delivery|order\s+within|click\s+to\s+see\s+full\s+view|click\s+to\s+open\s+expanded\s+view|^\s*shop\s+now\b|"
    r"^\s*best\s*sel[lt]er\s*$|1[O0]K\+\s*bought|bought\s+since\s+yesterday|try\s+a\s+subscription|price\s+when\s+purchased|free\s+\d+[\s•·-]*d[a-z가-힣•]*\s*returns?|how\s+you'?ll\s+get\s+this\s+item|key\s+item\s+features|ask\s*me\s*anything|^\s*specs\s*$|view\s+all\s+item\s+details|(?:\byou\s*save|yousave)\b|shopping\s+assistant|^\s*fresh\s+produce\s*$|"
    r"^\s*(?:식품표시사항|한글표시사항|품질표시사항|영양정보|영양성분|원재료명(?:\s*및\s*함량)?|원재료|전성분|식품의?\s*유형|품목보고번호|포장재질|보관방법|반품\s*및\s*교환|소비기한|유통기한|제조연월일|제조원|판매원|유통전문판매원|고객상담실|소비자상담실|부정[·•\s]?불량식품|알레르기\s*유발\s*물질)\b|"
    r"^\s*(?:visit\s+the\s+.+\s+store|brand\s*:|free\s+(?:delivery|shipping|returns)|in\s+stock|deliver\s+to\b|search\s+amazon|sign\s*in|returns?\s*&\s*orders|add\s+to\s+(?:cart|bag|basket|list)|buy\s+now|frequently\s+bought\s+together|about\s+this\s+item|product\s+description|important\s+information|nutrition\s+facts|supplement\s+facts|(?:active|inactive|other)?\s*ingredients?\s*:?|directions?\s*:?|warnings?\s*:?|\d+k?\+?\s*bought\s+in\s+past\s+month|list\s+price|typical\s+price)\b|"
    r"^(?:coupang|쿠팡|naver|네이버|네이버쇼핑|스마트스토어|브랜드스토어|npay|네이버페이|마켓컬리|컬리|kurly|11번가|11st|g마켓|gmarket|옥션|auction|ssg|신세계몰|이마트몰|무신사|musinsa|올리브영|olive\s*young|오늘의집|29cm|w컨셉|wconcept|에이블리|지그재그|크림|kream|다나와|danawa|에누리|롯데온|lotteon|현대hmall|gs\s*shop|cj온스타일|다이소몰|아이허브|iherb|알리익스프레스|테무|temu|아마존|amazon|walmart|target|sephora|ebay|costco|sponsored|cart|prime|wow|new|best|hot|sale|hit|md추천|단독|특가|무배|오늘특가|타임특가)$",
    re.IGNORECASE,
)

_TITLE_INLINE_SUFFIX_RE = re.compile(
    r"\s*[-–—]?\s*(?:원래\s*제목\s*표시|see\s+original\s+title)\s*$",
    re.IGNORECASE,
)
_TITLE_GARBLE_CHAR_RE = re.compile(r"[\u4e00-\u9fff\u3131-\u3163§¤ØÅ`^」「『』]")
_TITLE_GARBLE_MIX_RE = re.compile(r"[가-힣]\d+[가-힣]")

# 오프라인 실물 포장지 뒷면(식품표시사항·화장품 라벨·영문 라벨)의 명시적 제품명 표기 패턴
_LABEL_NAME_KEY_ONLY_RE = re.compile(
    r"^\s*(?:제\s*품\s*명|품\s*목\s*명|상\s*품\s*명|품\s*명|product\s*name|item\s*name)\s*[:：·•|]?\s*$",
    re.IGNORECASE,
)
_LABEL_NAME_INLINE_RE = re.compile(
    r"^\s*(?:제\s*품\s*명|품\s*목\s*명|상\s*품\s*명|품\s*명|product\s*name|item\s*name)\s*[:：·•|]\s*(.+)$|"
    r"^\s*(?:제\s*품\s*명|품\s*목\s*명|상\s*품\s*명|품\s*명)\s+(.+)$",
    re.IGNORECASE,
)
_LABEL_NEXT_FIELD_CUT_RE = re.compile(
    r"\s+(?:식품의?\s*유형|내용량|총\s*내용량|중량|품목보고번호|원재료명|원재료|전성분|유통기한|소비기한|제조연월일|제조원|판매원|업소명|보관방법|포장재질|원산지|ingredients?|net\s*wt|weight)\b.*$",
    re.IGNORECASE,
)
_LABEL_PLACEHOLDER_VALUE_RE = re.compile(
    r"상세\s*(?:설명|페이지|이미지|정보)?\s*참조|컨텐츠\s*참조|콘텐츠\s*참조|컨텐즈\s*참조|페이지\s*참조|이미지\s*참조|하단\s*참조|"
    r"별도\s*표기|전면\s*표기|후면\s*표기|하단\s*표기|상단\s*표기|측면\s*표기|해당\s*사항\s*없음|해당\s*없음|see\s+(?:package|label|details)",
    re.IGNORECASE,
)

# 명확한 식품 표기 신호 (화면에 이 문구가 있으면 절대 일반 상품으로 조기 종료하지 않음!)
_STRICT_INGREDIENT_DOMAIN_GUARD_RE = re.compile(
    r"원재료명|원재료\s*및\s*함량|식품의?\s*유형|품목보고번호|"
    r"영양정보|영양성분|소비기한|유통기한|냉장보관|냉동보관|해썹|HACCP|알레르기\s*유발|"
    r"nutrition\s*facts|supplement\s*facts|"
    r"allergens?(?:\s*information)?\s*[:：]|contains\s*[:：]\s*(?:milk|soy|wheat|peanut|egg|tree\s*nut|sesame|fish|shellfish)",
    re.IGNORECASE,
)

_COSMETIC_CATEGORY_RE = re.compile(
    r"화장품|뷰티|스킨케어|미용|스킨|토너|로션|에센스|세럼|앰플|크림(?!치즈|소스|스프|수프|파스타|우동|빵|떡|케이크)|"
    r"수분크림|영양크림|아이크림|선크림|썬크림|선블록|선스틱|선쿠션|자외선\s*차단|"
    r"클렌징|클렌저|폼클렌징|폼클렌저|클렌징폼|클렌징오일|클렌징워터|클렌징밤|필링젤|스크럽|"
    r"샴푸|린스|컨디셔너|트리트먼트|헤어에센스|헤어오일|헤어팩|염색약|새치염색|바디워시|바디로션|바디크림|바디오일|바디미스트|"
    r"핸드크림|핸드워시|풋크림|립밤|립스틱|립틴트|틴트|립글로스|파운데이션|쿠션팩트|비비크림|컨실러|프라이머|파우더|"
    r"아이섀도우|섀도우|아이라이너|마스카라|아이브로우|블러셔|하이라이터|쉐딩|마스크팩|시트팩|패드|토너패드|"
    r"향수|퍼퓸|오드퍼퓸|오드뚜왈렛|코롱|데오드란트|네일|매니큐어|제모크림|"
    r"세탁세제|액체세제|캡슐세제|주방세제|식기세척기세제|섬유유연제|표백제|탈취제|방향제|디퓨저|치약|가글|구강청결제|물티슈|비누|입욕제|"
    r"\b(?:skincare|skin\s*care|cosmetics?|beauty|moisturiz(?:er|ing)|cleanser|face\s*wash|facial\s*wash|toner|serum|ampoule|essence|"
    r"sunscreen|sunblock|spf\s*\d+|lotion|body\s*wash|shampoo|conditioner|hair\s*(?:oil|mask|treatment)|"
    r"lip\s*(?:balm|stick|tint|gloss)|foundation|concealer|mascara|eyeliner|blush|perfume|fragrance|deodorant|"
    r"toothpaste|mouthwash|soap|hand\s*cream|eye\s*cream|face\s*cream|night\s*cream|day\s*cream|barrier\s*cream|"
    r"micellar|retinol|niacinamide|hyaluronic|ceramide|detergent|fabric\s*softener)\b",
    re.IGNORECASE,
)

_FOOD_CATEGORY_RE = re.compile(
    r"식품|신선식품|가공식품|건강기능식품|건강식품|로켓프레시|샛별배송|밀키트|반찬|도시락|간편식|"
    r"김치|배추김치|포기김치|총각김치|깍두기|겉절이|열무김치|파김치|백김치|보쌈김치|동치미|장아찌|단무지|쌈무|젓갈|명란|"
    r"라면|컵라면|봉지라면|국수|쌀국수|칼국수|수제비|파스타|스파게티|우동|냉면|쫄면|비빔면|소바|메밀면|당면|짜장|짬뽕|만두|교자|딤섬|떡볶이|떡국|가래떡|순대|볶음밥|비빔밥|덮밥|주먹밥|김밥|유부초밥|오니기리|"
    r"과자|스낵|쿠키|비스킷|크래커|웨하스|포테이토칩|감자칩|고구마칩|초코칩|나쵸|팝콘|초콜릿|초코|젤리|구미|사탕|캔디|카라멜|자일리톨껌|풍선껌|양갱|약과|한과|강정|"
    r"아이스크림|빙수|샤베트|케이크|베이커리|카스텔라|마카롱|휘낭시에|마들렌|도넛|머핀|와플|팬케이크|식빵|모닝빵|베이글|크루아상|크로와상|바게트|호빵|찐빵|호떡|붕어빵|샌드위치|햄버거|피자|핫도그|"
    r"즉석밥|햇반|찌개|김치찌개|된장찌개|부대찌개|청국장|전골|갈비탕|곰탕|사골|설렁탕|삼계탕|감자탕|육개장|해장국|추어탕|국밥|미역국|수프|스프|전복죽|호박죽|단팥죽|야채죽|소고기죽|닭죽|즉석죽|"
    r"돈까스|돈가스|치킨까스|생선까스|탕수육|깐풍기|치킨|너겟|텐더|핫윙|떡갈비|동그랑땡|핫바|어묵바|크로켓|고로케|튀김|"
    r"소스|토마토소스|크림소스|굴소스|칠리소스|양념|양념장|간장|진간장|국간장|된장|고추장|쌈장|청국장가루|케첩|케찹|마요네즈|머스타드|드레싱|식초|발사믹|"
    r"식용유|참기름|들기름|올리브유|올리브오일|카놀라유|포도씨유|해바라기유|아보카도오일|설탕|원당|소금|천일염|맛소금|후추|고춧가루|깨소금|볶음참깨|카레|짜장분말|밀가루|박력분|강력분|중력분|부침가루|튀김가루|빵가루|전분|물엿|올리고당|조청|"
    r"딸기잼|사과잼|블루베리잼|과일잼|카야잼|스프레드|땅콩버터|피넛버터|아몬드버터|헤이즐넛|누텔라|시럽|메이플시럽|벌꿀|아카시아꿀|잡화꿀|"
    r"우유|멸균우유|락토프리|두유|베지밀|오트밀크|귀리음료|아몬드브리즈|아몬드밀크|코코넛밀크|요거트|요구르트|그릭요거트|치즈|모짜렐라|체다치즈|크림치즈|버터|기버터|마가린|분유|생크림|휘핑크림|연유|"
    r"커피|원두|드립백|캡슐커피|믹스커피|아메리카노|콜드브루|라떼|에스프레소(?!머신)|음료|이온음료|주스|쥬스|에이드|스무디|식혜|수정과|콤부차|탄산수|탄산음료|콜라|사이다|생수|미네랄워터|녹차|홍차|보리차|옥수수수염차|헛개차|둥굴레차|캐모마일|페퍼민트|루이보스|히비스커스|유자차|생강차|티백|"
    r"견과|견과류|하루견과|땅콩|아몬드|호두|캐슈넛|피스타치오|마카다미아|피칸|브라질너트|가평잣|볶음잣|해바라기씨|호박씨|건포도|크랜베리|건자두|푸룬|시리얼|그래놀라|뮤즐리|오트밀|프로틴바|단백질바|에너지바|"
    r"소시지|비엔나|후랑크|베이컨|스팸|통조림햄|참치캔|연어캔|골뱅이캔|옥수수캔|어묵|유부|두부|순두부|콩나물|숙주|계란|달걀|구운란|반숙란|메추리알|"
    r"정육|한우|소고기|쇠고기|돼지고기|삼겹살|목살|항정살|갈비|LA갈비|불고기|차돌박이|우삼겹|등심|안심|채끝|양갈비|닭가슴살|닭다리살|닭안심|닭볶음탕|생닭|오리고기|훈제오리|막창|곱창|육포|"
    r"백미|현미|찹쌀|흑미|햅쌀|경기미|잡곡|혼합곡|보리쌀|귀리|메밀|퀴노아|렌틸콩|병아리콩|서리태|검은콩|"
    r"과일|사과|신고배|나주배|황금배|딸기|블루베리|복숭아|자두|포도|샤인머스캣|바나나|감귤|한라봉|천혜향|오렌지|자몽|레몬|키위|망고|수박|멜론|참외|아보카도|토마토|방울토마토|"
    r"채소|야채|샐러드|고구마|감자|양파|대파|쪽파|마늘|다진마늘|생강|고추|파프리카|오이|당근|세척무|무말랭이|배추|양배추|브로콜리|상추|깻잎|시금치|부추|버섯|새송이|팽이버섯|표고버섯|"
    r"수산물|해산물|생선|오징어|진미채|쥐포|새우|칵테일새우|멸치|고등어|삼치|연어|훈제연어|갈치|조기|굴비|명태|황태|북어|코다리|대구|문어|낙지|쭈꾸미|주꾸미|전복|생굴|통영굴|홍합|바지락|조개|꽃게|간장게장|양념게장|조미김|도시락김|곱창김|재래김|파래김|구운김|김자반|미역|다시마|육수|코인육수|다시팩|"
    r"영양제|비타민|멀티비타민|유산균|프로바이오틱스|락토핏|오메가3|루테인|밀크씨슬|홍삼|정관장|녹용|침향|흑염소|콜라겐|히알루론산정|마그네슘|칼슘|철분|아연|엽산|아르기닌|프로폴리스|효소|단백질쉐이크|프로틴|양배추즙|사과즙|배즙|배도라지|레몬즙|"
    r"\b(?:grocery|gourmet\s*food|peanut\s*butter|almond\s*butter|hazelnut\s*spread|nutella|spread|jam|honey|syrup|"
    r"chocolate|cocoa|cookies?|biscuits?|crackers?|chips|snacks?|popcorn|candy|gummies|cereal|granola|oatmeal|"
    r"ramen|noodles?|pasta|spaghetti|soup|sauce|ketchup|mayonnaise|mustard|dressing|vinegar|olive\s*oil|cooking\s*oil|"
    r"coffee(?!\s*(?:machine|maker|grinder|pot|mug))|espresso(?!\s*machine)|tea|matcha|juice|soda|beverage|milk|yogurt|cheese|butter|"
    r"protein\s*(?:bar|powder|shake)|whey|vitamins?|multivitamin|probiotics?|omega[\s-]?3|collagen|supplements?|capsules?|tablets?|"
    r"fresh\s+produce|potato(?:es)?|tomato(?:es)?|onions?|garlic|carrots?|broccoli|lettuce|spinach|apples|(?:fresh|organic|red|green|fuji|honeycrisp|gala)\s+apple|bananas?|oranges?|berries|strawberr(?:y|ies)|blueberr(?:y|ies)|grapes?|avocados?|"
    r"chicken|beef|pork|turkey|salmon|tuna|shrimp|eggs?|rice|flour|beans?|lentils?|tortillas?|salsa|hummus|tofu|oats?|"
    r"kimchi|dumpling|ice\s*cream|bread|bakery|peanuts?|almonds?|walnuts?|cashews?|pistachios?)\b",
    re.IGNORECASE,
)

_GENERAL_PRODUCT_RE = re.compile(
    r"가전디지털|디지털/가전|컴퓨터|데스크탑|데스크톱|일체형PC|미니PC|노트북|맥북|macbook|갤럭시북|그램|씽크패드|비보북|젠북|아이패드|ipad|태블릿|갤럭시탭|스마트폰|아이폰|iphone|갤럭시\s*[SZFlipFold]|"
    r"모니터|키보드|마우스|마우스패드|웹캠|그래픽카드|메인보드|프로세서|CPU|라이젠|인텔|SSD|외장SSD|HDD|외장하드|USB메모리|SD카드|메모리카드|프린터|복합기|스캐너|토너카트리지|잉크카트리지|"
    r"스피커|사운드바|이어폰|헤드폰|헤드셋|에어팟|갤럭시버즈|버즈|마이크|충전기|어댑터|보조배터리|케이블|멀티탭|공유기|라우터|허브|도킹스테이션|거치대|모니터암|카메라|미러리스|액션캠|웹캠|렌즈|삼각대|짐벌|드론|"
    r"텔레비전|스마트TV|빔프로젝터|프로젝터|게임기|플레이스테이션|플스|닌텐도|스위치|엑스박스|컨트롤러|조이스틱|"
    r"커피머신|커피메이커|커피포트|전기포트|무선주전자|에스프레소머신|믹서기|블렌더|착즙기|원액기|커피그라인더|우유거품기|탄산수제조기|"
    r"에어프라이어(?!용)|전자레인지(?!용)|오븐(?!구이|베이크)|가스레인지|인덕션|하이라이트|전기그릴|와플메이커|샌드위치메이커|토스터기|전기밥솥|압력밥솥|밥솥|식기세척기|음식물처리기|정수기|"
    r"냉장고|김치냉장고|냉동고|와인셀러|세탁기|건조기|의류관리기|스타일러|청소기|로봇청소기|무선청소기|침구청소기|물걸레청소기|공기청정기|가습기|제습기|선풍기|서큘레이터|에어컨|히터|온풍기|전기장판|온수매트|전기매트|다리미|스팀다리미|보풀제거기|미싱|재봉틀|"
    r"드라이기|헤어드라이어|고데기|매직기|에어랩|전동칫솔|구강세정기|면도기|전기면도기|제모기|체중계|인바디|혈압계|안마기|마사지기|안마의자|"
    r"주방용품|조리도구|보관용기|밀폐용기|반찬통|도시락통|텀블러|보온병|보냉병|물병|머그컵|유리컵|와인잔|프라이팬|궁중팬|냄비|전골냄비|뚝배기|주전자|도마|식칼|주방가위|채칼|국자|뒤집개|집게|수저|숟가락|젓가락|포크|나이프|식기|접시|그릇|찬기|면기|쟁반|트레이|식기건조대|싱크대|수세미|행주|고무장갑|호일|종이호일|크린랩|지퍼백|"
    r"가구|인테리어|홈데코|수납/정리|서랍장|서랍|수납장|수납함|수납박스|리빙박스|공간박스|트롤리|행거|시스템행거|옷장|붙박이장|신발장|거실장|TV장|장식장|진열장|책장|책상|컴퓨터책상|스탠딩책상|테이블|식탁|접이식식탁|아일랜드식탁|화장대|콘솔|협탁|선반|철제선반|렌지대|파티션|"
    r"의자|사무용의자|게이밍의자|식탁의자|스툴|벤치|소파|리클라이너|빈백|침대|침대프레임|매트리스|토퍼|이불|차렵이불|베개|경추베개|베개커버|매트리스커버|침구|패드|담요|커튼|암막커튼|블라인드|롤스크린|러그|카펫|발매트|주방매트|층간소음매트|벽지|시트지|조명|무드등|스탠드조명|형광등|LED등|전구|액자|시계|벽시계|탁상시계|거울|전신거울|우산|양산|빨래건조대|빨래바구니|옷걸이|바지걸이|휴지통|쓰레기통|분리수거함|"
    r"패션의류|패션잡화|남성의류|여성의류|아동의류|유아동의류|아우터|상의|하의|패딩|숏패딩|롱패딩|경량패딩|자켓|재킷|블레이저|코트|트렌치코트|점퍼|블루종|바람막이|윈드브레이커|플리스|뽀글이|조끼|베스트|가디건|니트|스웨터|맨투맨|스웻셔츠|후드티|후드집업|티셔츠|반팔티|긴팔티|카라티|셔츠|남방|블라우스|"
    r"바지|팬츠|청바지|데님팬츠|슬랙스|면바지|치노팬츠|조거팬츠|카고팬츠|트레이닝바지|트레이닝복|추리닝|반바지|숏팬츠|버뮤다팬츠|레깅스|원피스|스커트|치마|점프수트|정장|수트|한복|잠옷|파자마|홈웨어|수영복|비키니|래쉬가드|속옷|언더웨어|브라|브래지어|팬티|드로즈|트렁크|런닝|내복|발열내의|양말|덧신|스타킹|"
    r"신발|슈즈|운동화|스니커즈|런닝화|러닝화|워킹화|등산화|트레킹화|축구화|풋살화|농구화|배드민턴화|테니스화|골프화|볼링화|안전화|실내화|단화|캔버스화|구두|로퍼|더비슈즈|옥스포드화|부츠|앵클부츠|첼시부츠|레인부츠|장화|털부츠|어그|슬리퍼|샌들|쪼리|클로그|크록스|뮬|플랫슈즈|메리제인|하이힐|펌프스|깔창|신발끈|"
    r"에어포스|에어맥스|나이키\s*덩크|조던|코트비전|줌보메로|뉴발란스\s*\d{3,4}|아디다스\s*(?:삼바|가젤|슈퍼스타|스탠스미스)|컨버스\s*척테일러|반스\s*올드스쿨|아식스\s*젤|살로몬\s*XT|"
    r"가방|백팩|배낭|크로스백|메신저백|숄더백|토트백|에코백|보스턴백|더플백|클러치|파우치|노트북가방|서류가방|캐리어|여행가방|지갑|반지갑|장지갑|카드지갑|명함지갑|벨트|멜빵|모자|볼캡|버킷햇|비니|베레모|선캡|머플러|목도리|스카프|장갑|선글라스|안경테|청광안경|손목시계|스마트워치|애플워치|갤럭시워치|워치스트랩|목걸이|반지|귀걸이|팔찌|발찌|헤어핀|머리끈|브로치|키링|열쇠고리|"
    r"도서|단행본|양장본|문고본|소설|에세이|시집|만화책|웹툰단행본|수험서|문제집|참고서|기출문제|자격증책|어린이도서|동화책|원서|음반|블루레이|"
    r"문구|오피스|볼펜|만년필|샤프|연필|형광펜|마카|필통|노트|공책|다이어리|플래너|스케줄러|메모지|포스트잇|바인더|화일|클리어파일|복사용지|A4용지|가위|커터칼|스테이플러|테이프|박스테이프|풀|계산기|화이트보드|"
    r"스포츠/레저|자전거|전기자전거|킥보드|텐트|타프|침낭|캠핑의자|캠핑테이블|랜턴|쿨러|아이스박스|등산스틱|배낭|아령|덤벨|케틀벨|바벨|철봉|치닝디핑|실내자전거|런닝머신|스텝퍼|요가매트|폼롤러|라켓|배드민턴|테니스|탁구|골프채|골프공|골프장갑|축구공|농구공|야구글러브|낚싯대|릴|"
    r"완구|장난감|레고|블록|퍼즐|보드게임|피규어|프라모델|인형|봉제인형|미니카|RC카|유모차|카시트|아기띠|보행기|젖병|공갈젖꼭지|"
    r"반려동물|강아지사료|고양이사료|애견간식|고양이간식|배변패드|고양이모래|캣타워|스크래처|목줄|하네스|이동장|수족관|어항|"
    r"자동차용품|블랙박스|하이패스|차량용충전기|차량용거치대|와이퍼|워셔액|불스원샷|카매트|세차용품|타이어|엔진오일|"
    r"공구|전동드릴|드라이버세트|렌치|펜치|망치|줄자|수평계|레이저\s*레벨|라인\s*레이저|레이저\s*측정기|주택\s*개선|주거\s*개선|글루건|납땜|멀티미터|사다리|대차|건전지|배터리(?!\s*맛)|자물쇠|도어락|방충망|문풍지|경첩|나사|못|"
    r"휴대폰케이스|폰케이스|아이폰케이스|갤럭시케이스|에어팟케이스|보호필름|강화유리필름|스마트톡|그립톡|오픈소스|소스코드|아두이노|라즈베리파이|"
    r"\b(?:electronics|laptop|desktop|tablet|smartphone|monitor|keyboard|mouse|mousepad|webcam|graphics\s*card|hard\s*drive|printer|"
    r"speaker|soundbar|earbuds|earphones|headphones|headset|airpods|microphone|charger|adapter|power\s*bank|cable|router|camera|tripod|projector|"
    r"coffee\s*(?:machine|maker|grinder)|espresso\s*machine|blender|air\s*fryer|microwave|toaster|rice\s*cooker|refrigerator|washing\s*machine|vacuum\s*cleaner|air\s*purifier|humidifier|hair\s*dryer|"
    r"cookware|frying\s*pan|tumbler|water\s*bottle|furniture|chair|desk|table|sofa|mattress|pillow|blanket|curtain|lamp|mirror|"
    r"backpack|handbag|wallet|sunglasses|smartwatch|sneakers|running\s*shoes|boots|sandals|slippers|shoes|crocs|clogs?|"
    r"t-shirt|hoodie|jacket|coat|jeans|pants|shorts|dress|skirt|socks|underwear|hat|cap|"
    r"laser\s*level|measuring\s*tool|power\s*tool|hand\s*tool|home\s*improvement|"
    r"books?|novel|ebook|audiobook|kindle|paperback|hardcover|bicycle|tent|dumbbell|yoga\s*mat|lego|phone\s*case|screen\s*protector)\b",
    re.IGNORECASE,
)

# 페이지 본문/옵션 영역의 강한 일반 상품 보조 신호 (상품명에 품목 단어가 생략된 브랜드 모델명일 때 작동)
_PAGE_GENERAL_SPEC_RE = re.compile(
    r"사이즈\s*선택|색상\s*선택|발볼|굽높이|갑피|밑창|창소재|어깨너비|가슴단면|총장|소매길이|세탁방법|드라이클리닝|"
    r"\b2[2-8][05]\s*mm\b|방문설치|직접설치|가구배송|조립품|자재등급|E0등급|정격전압|소비전력|에너지소비효율|KC\s*인증|전파인증|"
    r"블루투스\s*\d|해상도|주사율|그래픽카드|운영체제|"
    r"shoe\s*size|screen\s*size|refresh\s*rate|battery\s*life|bluetooth\s*\d|warranty|product\s*dimensions",
    re.IGNORECASE,
)
_PAGE_FOOD_SPEC_RE = re.compile(
    r"영양정보|원재료명|총\s*내용량|\b\d{2,4}\s*kcal\b|소비기한|유통기한|냉장보관|냉동보관|실온보관|"
    r"품목보고번호|식품의\s*유형|HACCP|해썹|100\s*g당|100\s*ml당|"
    r"nutrition\s*facts|supplement\s*facts|serving\s*size|\bcalories\b|total\s*fat|daily\s*value",
    re.IGNORECASE,
)
_PAGE_COSMETIC_SPEC_RE = re.compile(
    r"전성분|화장품법에\s*따라|화장품책임판매업자|화장품제조업자|피부타입|기능성\s*화장품|SPF\s*\d+|PA\+{1,4}|"
    r"skin\s*type|dermatologist\s*tested|paraben[\s-]*free|cruelty[\s-]*free|broad\s*spectrum",
    re.IGNORECASE,
)

# ==============================================================================
# Phase 2: 성분표 앵커(오타 허용·한/영 통합) 및 표(Table) 다음 행 경계·플레이스홀더 패턴
# ==============================================================================
_ANCHOR_PRIMARY_RE = re.compile(
    r"원[재제채체][료로묘](?:명|및|함량|표시|:|：)|"
    r"^원[재제채체][료로묘]$|"
    r"원료(?:명|및함량)|주원료|성분(?:명|및함량|표시)|배합비율|"
    r"전[성정][분본]|모[든튼][성정][분본]|화장품법에따라기재|사용된모든성분|"
    r"알[레래리]르기(?:유발물질|유발성분|물질|정보|표시)",
    re.IGNORECASE,
)
_ANCHOR_PRIMARY_EN_RE = re.compile(
    r"^\s*(?:active|inactive|other|all|full)?\s*[il1]ngredients?(?:\s*list)?(?:\s*[:：]|\s*$)|"
    r"\b(?:active|inactive|other)?\s*[il1]ngredients?\s*[:：]|"
    r"^\s*(?:allergens?(?:\s*information)?|may\s*contain)\s*[:：]?|"
    r"\ballergens?(?:\s*information)?\s*[:：]|"
    r"^\s*contains\s*[:：]\s*[a-z]",
    re.IGNORECASE,
)
_ANCHOR_SECONDARY_RE = re.compile(r"영양[정성][보분]|nutritionfacts|supplementfacts", re.IGNORECASE)

# 2단/4단 상품정보제공고시 표 및 실물 포장지 라벨에서 '원재료명' 위/아래 다른 행(th) 경계 패턴 (한·영 통합)
_NEXT_TABLE_ROW_HEADER_RE = re.compile(
    r"^(?:영양[성정][분보]|유전자변형|수입식품|생산자|제조원|판매원|수입원|수입판매원|유통전문판매원|"
    r"제조연월일|소비.{0,2}기?한|유통기한|품질유지기한|또는품질유지기한|식품의?유형|제품명|반품및교환|"
    r"포장단위|포장재질|품목보고|보관방법|섭취량|섭취시주의|소비자안전|소비자상담|고객[상사]담|"
    r"A/S책임|제조국|원산지|사용기한|사용시주의|사용할때의주의|품질보증|화장품제조|화장품책임|책임판.*업자|기능성화장품|"
    r"directions|howtouse|suggesteduse|warnings?|caution|storage|keepoutofreach|distributedby|manufactured(?:by|for)|"
    r"madein|productof|nutritionfacts|supplementfacts|legaldisclaimer|safetyinformation|productdetails|technicaldetails|customerreviews|aboutthisitem|"
    r"key[il1]temfeat|key[il1]tem|itemfeat|productfeat|producthighlight|specifications?|specs|itemdeta[il1]ls|viewallitemdeta[il1]ls|howyoullgetthisitem|shipping|pickup|delivery|askmeanything|sponsoredproducts|similaritems|frequentlybought|customerquestions|ratingsandreviews)|"
    r"(?:경기도|서울특별시|인천광역시|충청[남북]도|경상[남북]도|전라[남북]도|강원도|평택시|진위면|뚜껑에표기|일-월-년|기준치에대한|2000kcal|이거나그이후)",
    re.IGNORECASE,
)

# '상품 상세설명 참조', '컨텐츠 참조' 등 실제 성분이 아닌 플레이스홀더 문구 (OCR 오타 변형 포함)
_INGREDIENT_PLACEHOLDER_RE = re.compile(
    r"상품\s*상세\s*(?:설명|페이지|이미지)?\s*참조|상세\s*(?:설명|페이지|이미지|정보|내용)\s*참조|"
    r"하단\s*(?:상세|이미지)?\s*참조|이미지\s*참조|별도\s*표기|패키지\s*참조|용기\s*별도\s*표기|"
    r"[컨콘건거]\s*[텐엔덴탠][츠즈스]\s*참조|[컨콘건거]\s*차조|페이지\s*참조|상세\s*참조|"
    r"해당\s*사항\s*없음|해당\s*없음|"
    r"농수산물의\s*원산지\s*표시에\s*관한\s*법률에\s*따른\s*원산지\s*표시\s*포함|"
    r"원산지\s*표시에\s*관한\s*법률|원산지\s*표시\s*포함|"
    r"화장품법에\s*따라\s*기재해야\s*하는\s*모든\s*성분|화장품법에\s*따라\s*기재|"
    r"식품위생법에\s*따른\s*표시\s*사항|유전자변형식품에\s*해당하는\s*경우|수입식품에\s*해당하는\s*경우"
)

# 표(Table) 끝 경계 버튼 및 하단 쇼핑몰 배너 차단 패턴
_TABLE_FOOTER_OR_BANNER_STOP_RE = re.compile(
    r"필수\s*표기\s*정보\s*더보기|상품\s*정보\s*더보기|상세\s*정보\s*더보기|"
    r"리뷰\s*베스트|베스트\s*어워즈|BEST\s*AWARDS|coupang|coupeng|쿠팡|"
    r"함께\s*비교하면|오늘의\s*판매자|상품평\s*\(|상품문의|배송/교환/반품",
    re.IGNORECASE,
)

# 성분 리스트에 섞이면 안 되는 UI·배너·영양표·포장규격 잡음 패턴
_INGREDIENT_UI_NOISE_RE = re.compile(
    r"필수표기정보|더보기|리뷰베스트|선정상품|베스트어워즈|중복수상|카테고리|가터고리|수있습니다|"
    r"coupang|coupeng|^best$|^awards$|공식수[입업일]|^정품$|상품상세|상품평|상품문의|"
    r"또는유[통투홍]기한|유[통투홍]기한|이거나그|이후인상|후인상[품등듬]|20\d{2}년|뚜껑에표기|기준치에대한|기준이므로|일-월-년|"
    r"경기도|서울특별시|평택시|진위면|매일유업|페레로|제품명|수입원|판매원|고객상담|고객사담|반품및교환|"
    r"100\s*g당|10\s*g당|100\s*ml당|10\s*ml당|"
    r"^나트[륨름통](?:\s|$)|^탄수화물(?:\s|$)|^한수화|^트[랜련]스지[방망]|^포화지[방망]|^콜레스테롤(?:\s|$)|^당류(?:\s|$)|^지방(?:\s|$)|^열량(?:\s|$)|^단백질(?:\s|$)|"
    r"^\d+(?:\.\d+)?\s*(?:9|g|kg|ml|l)?\s*\d*\s*(?:개|입|봉|팩|병|캔|세트|박스)$",
    re.IGNORECASE,
)

# 저해상도 극소형 라벨에서 Windows OCR이 깨뜨린 줄/토큰 감지 (한자·낱자모·비정상 기호)
_OCR_GARBLE_CHAR_RE = re.compile(r"[\u4e00-\u9fff\u3131-\u3163§¤€£¥ØÅäöü`~^\\|」「『』<>?*]")
# 현대 한국어 성분명에 거의 쓰이지 않는 깨진 한글 음절(겹받침/희귀 조합) + 한글-영문 비정상 혼합
_OCR_GARBLE_TOKEN_RE = re.compile(
    r"(?:[가-힣][a-zA-Z]{1,3}(?:\s|$)|^[a-zA-Z]{1,2}[가-힣]{1,2}\d*$|^[a-zA-Z]{2,}\d{2,}|"
    r"[a-zA-Z][가-힣][a-zA-Z]|[가-힣][a-zA-Z][가-힣]|[가-힣]\d+[가-힣]|[가-힣]\d+\s+[가-힣])"
)


# 앵커('원재료명'/'전성분'/'Ingredients')가 깨지거나 잘렸을 때 본문 패턴만으로 성분 문단을 찾기 위한 기초 원료 사전 (한·영)
_ANCHORLESS_KNOWN_INGREDIENTS = (
    "정제수", "정제소금", "정제염", "천일염", "설탕", "백설탕", "소맥분", "밀가루",
    "대두유", "대두", "땅콩", "우유", "계란", "난백", "팜유", "식물성유지", "식물성경화유",
    "목화씨앗유", "유채유", "카놀라유", "해바라기유", "올리브유", "참기름",
    "감자전분", "변성전분", "옥수수전분", "타피오카전분", "물엿", "올리고당", "포도당", "과당",
    "간장", "고춧가루", "마늘", "양파", "버터", "치즈", "코코아", "탈지분유", "유청분말",
    "유화제", "팽창제", "산도조절제", "합성향료", "천연향료", "구연산", "글루탐산나트륨", "혼합제제",
    "돼지고기", "소고기", "닭고기", "새우", "오징어", "고등어", "복숭아", "토마토", "호두", "아몬드",
    "글리세린", "부틸렌글라이콜", "프로판다이올", "나이아신아마이드", "판테놀", "히알루론산",
    "토코페롤", "세라마이드", "스쿠알란", "다이메티콘", "에탄올", "카보머", "잔탄검", "추출물",
)
_ANCHORLESS_KNOWN_INGREDIENTS_EN = (
    "water", "aqua", "sugar", "salt", "sea salt", "wheat flour", "enriched flour",
    "peanuts", "roasted peanuts", "soybean", "soybean oil", "soy lecithin", "lecithin",
    "milk", "skim milk", "whey", "palm oil", "vegetable oil", "canola oil", "sunflower oil",
    "rapeseed oil", "cottonseed oil", "cocoa", "hazelnuts", "corn syrup", "citric acid",
    "natural flavor", "vanilla", "baking soda", "yeast", "butter", "eggs",
    "glycerin", "butylene glycol", "niacinamide", "panthenol", "tocopherol", "dimethicone",
    "ceramide", "hyaluronic acid", "sodium hyaluronate", "cetyl alcohol", "cetearyl alcohol",
    "phenoxyethanol", "fragrance", "parfum", "xanthan gum", "carbomer", "squalane",
    "zinc oxide", "titanium dioxide",
)


def _has_uncommon_garble_hangul(text: str) -> bool:
    """KS X 1001(ISO-2022-KR) 2,350자 현대 표준 한글 범위를 벗어난 깨진 음절('켞','쁀','뗜','횜' 등) 포함 여부를 검사합니다."""
    for ch in text:
        if "가" <= ch <= "힣":
            try:
                ch.encode("iso2022_kr")
            except UnicodeEncodeError:
                return True
    return False


def classify_product_category(
    product_name: Optional[str],
    breadcrumbs: Optional[Sequence[str]] = None,
    page_texts: Optional[Sequence[str]] = None,
) -> str:
    """
    상품명(가중치 3) + 상단 카테고리 경로(Breadcrumb, 가중치 3) + 화면 내 스펙/문맥 신호(가중치 1)를
    종합하여 상품 성격을 식품('food')과 일반 상품('general_product') 중심으로 분류합니다.
    - 'food': 식품·건강기능식품 (원재료명/알레르기 성분표 탐색 필요)
    - 'general_product': 의류·신발·가구·가전·전자·화장품·생활용품·도서·공구 등 비식품 일반 상품 (즉시 조기 종료)
    - 'unknown': 판단 근거 부족 (안전 우선으로 성분표 탐색 계속)
    """
    primary_text = " ".join(part for part in [product_name or "", *(breadcrumbs or [])] if part).strip()
    context_text = " ".join(part for part in (page_texts or []) if part).strip()
    combined_all = f"{primary_text} {context_text}".strip()
    if not combined_all:
        return "unknown"

    # [안전 가드] 화면 어디든 원재료명·영양정보·소비기한·품목보고번호·Nutrition Facts 등 식품 신호가 있으면 식품으로 확정
    if _STRICT_INGREDIENT_DOMAIN_GUARD_RE.search(combined_all):
        return "food"

    # 가중 점수 합산 (화장품·뷰티·생활화학 키워드도 일반 상품 'general_product'에 포함)
    food_score = 0.0
    general_score = 0.0

    if primary_text:
        # OCR이 한글 복합어를 띄어 읽은 경우('배드민 턴화' -> '배드민턴화', '서랍 장' -> '서랍장')도 매칭되도록 공백 압축본 병행
        primary_compact = re.sub(r"(?<=[가-힣])\s+(?=[가-힣])", "", primary_text)
        food_hits = len(set(_FOOD_CATEGORY_RE.findall(primary_text)) | set(_FOOD_CATEGORY_RE.findall(primary_compact)))
        cos_hits = len(set(_COSMETIC_CATEGORY_RE.findall(primary_text)) | set(_COSMETIC_CATEGORY_RE.findall(primary_compact)))
        gen_hits = len(set(_GENERAL_PRODUCT_RE.findall(primary_text)) | set(_GENERAL_PRODUCT_RE.findall(primary_compact)))
        food_score += food_hits * 3.5
        general_score += (gen_hits + cos_hits) * 3.5

        # '커피머신', '에어프라이어', '우유거품기', '냉장고', '밥솥', '밀폐용기' 등 식품 단어가 포함된 가전/주방기구 보정
        if re.search(
            r"커피머신|커피메이커|커피포트|에스프레소머신|우유거품기|탄산수제조기|"
            r"에어프라이어(?!용)|전자레인지(?!용)|김치냉장고|냉장고|전기밥솥|압력밥솥|밥솥|"
            r"보관용기|밀폐용기|반찬통|도시락통|텀블러|보온병|프라이팬|냄비|식기|수저|"
            r"강아지사료|고양이사료|애견간식|고양이간식|오픈소스|소스코드",
            primary_text,
        ):
            general_score += 6.0
            food_score = max(0.0, food_score - 4.0)

    if context_text:
        food_score += min(len(_FOOD_CATEGORY_RE.findall(context_text)) * 0.8, 3.2)
        general_score += min(
            (len(_GENERAL_PRODUCT_RE.findall(context_text)) + len(_COSMETIC_CATEGORY_RE.findall(context_text))) * 0.9,
            4.5,
        )

        if _PAGE_FOOD_SPEC_RE.search(context_text):
            food_score += 5.0
        if _PAGE_GENERAL_SPEC_RE.search(context_text) or _PAGE_COSMETIC_SPEC_RE.search(context_text):
            general_score += 4.0

    best = max(food_score, general_score)
    if best < 2.5:
        return "unknown"

    if general_score > food_score and general_score >= 3.0:
        return "general_product"

    if food_score >= 2.5:
        return "food"

    return "unknown"


class OCRSingletonEngine:
    """
    [PaddleOCR / Windows Native OCR 싱글톤 패턴]
    워커 프로세스 시작 시(또는 최초 호출 시) 단 1회만 메모리에 로드하여 재사용합니다.
    """

    _instance: Optional["OCRSingletonEngine"] = None
    _lock: threading.Lock = threading.Lock()

    def __new__(cls) -> "OCRSingletonEngine":
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance

    def __init__(self) -> None:
        if getattr(self, "_initialized", False):
            return
        with self._lock:
            if getattr(self, "_initialized", False):
                return
            self._ocr_model = None
            self._tls = threading.local()
            self._load_model()
            self._initialized = True

    def _load_model(self) -> None:
        import os
        import sys
        import types

        self._use_windows_native_ocr = False
        self._win_ocr_proc = None
        self._win_ocr_lock = threading.Lock()
        self._en_ocr_model = None

        # 명시적으로 Windows Native OCR 강제 지정(VISION_USE_WIN_OCR=1)한 경우에만 Windows OCR 우선 사용;
        # 기본값은 실서버(Linux/Docker)와 동일한 PaddleOCR (korean + en 듀얼 인식기)
        if sys.platform == "win32" and os.getenv("VISION_USE_WIN_OCR", "0") == "1":
            try:
                self._use_windows_native_ocr = True
                self._ocr_model = None
                self._ensure_win_ocr_daemon()
                logger.info(
                    "[OCRSingletonEngine] Windows Native 한국어 OCR 상주 워커(2x 고해상도 보정 모드) 활성화 완료."
                )
                return
            except Exception as win_exc:
                logger.warning(f"[OCRSingletonEngine] Windows Native OCR 데몬 초기화 실패 ({win_exc}), PaddleOCR로 전환합니다.")
                self._use_windows_native_ocr = False

        try:
            try:
                import lmdb  # noqa: F401
            except Exception:
                # 학습 전용 LMDB 모듈이 Windows 정책 등으로 로드되지 않아도 추론이 정상 동작하도록 스텁 등록
                sys.modules.setdefault("lmdb", types.ModuleType("lmdb"))

            from paddleocr import PaddleOCR

            cpu_threads = min(8, os.cpu_count() or 4)
            paddle_kwargs = dict(
                lang="korean",
                use_angle_cls=False,
                use_gpu=False,
                cpu_threads=cpu_threads,
                det_limit_side_len=settings.OCR_DET_LIMIT_SIDE,
                rec_batch_num=settings.REC_BATCH_NUM,
                show_log=False,
            )
            # Windows 한글 사용자 경로에서 Paddle C++ 모델 로더 실패 방지: ASCII 경로에 모델이 있으면 우선 사용
            ascii_base = os.getenv("PADDLEOCR_MODEL_DIR") or r"C:\Users\Public\.paddleocr\whl"
            det_dir = os.path.join(ascii_base, "det", "ml", "Multilingual_PP-OCRv3_det_infer")
            rec_dir = os.path.join(ascii_base, "rec", "korean", "korean_PP-OCRv4_rec_infer")
            en_rec_dir = os.path.join(ascii_base, "rec", "en", "en_PP-OCRv4_rec_infer")
            cls_dir = os.path.join(ascii_base, "cls", "ch_ppocr_mobile_v2.0_cls_infer")
            if sys.platform == "win32" and os.path.isdir(det_dir) and os.path.isdir(rec_dir):
                paddle_kwargs["det_model_dir"] = det_dir
                paddle_kwargs["rec_model_dir"] = rec_dir
                if os.path.isdir(cls_dir):
                    paddle_kwargs["cls_model_dir"] = cls_dir

            logger.info(f"[OCRSingletonEngine] PaddleOCR (lang='korean', threads={cpu_threads}) 모델을 메모리에 로드합니다...")
            self._ocr_model = PaddleOCR(**paddle_kwargs)
            self._fix_recognition_width(self._ocr_model)

            # [소수점·쉼표·영문 정밀 보정] korean_dict.txt에는 '.', ',', '(', ')' 문자가 없어
            # 외화 소수 가격('$29.99'->'$2999', '$1.50'->'$150')과 영문 성분표 쉼표가 누락된다.
            # 경량 en_PP-OCRv4 인식기(10MB)를 함께 로드해 비한글 박스만 정밀 재인식한다.
            try:
                en_kwargs = dict(
                    lang="en",
                    use_angle_cls=False,
                    use_gpu=False,
                    cpu_threads=cpu_threads,
                    rec_batch_num=settings.REC_BATCH_NUM,
                    show_log=False,
                )
                if sys.platform == "win32":
                    if os.path.isdir(det_dir) and os.path.isdir(en_rec_dir):
                        en_kwargs["det_model_dir"] = det_dir
                        en_kwargs["rec_model_dir"] = en_rec_dir
                        if os.path.isdir(cls_dir):
                            en_kwargs["cls_model_dir"] = cls_dir
                    else:
                        en_kwargs = {}
                if en_kwargs:
                    self._en_ocr_model = PaddleOCR(**en_kwargs)
                    self._fix_recognition_width(self._en_ocr_model)
                    logger.info("[OCRSingletonEngine] PaddleOCR 영문·소수점 보정 인식기(en_PP-OCRv4) 로드 완료.")
            except Exception as en_exc:
                logger.warning(f"[OCRSingletonEngine] en_PP-OCRv4 보조 인식기 로드 생략 ({en_exc})")
                self._en_ocr_model = None

            logger.info("[OCRSingletonEngine] PaddleOCR 싱글톤 로드 완료.")
        except Exception as exc:
            logger.warning(
                f"[OCRSingletonEngine] PaddleOCR 로드 제한 감지 ({exc}). "
                "Windows Native 한국어 OCR 상주 워커로 자동 전환합니다."
            )
            self._ocr_model = None
            self._en_ocr_model = None
            self._use_windows_native_ocr = True

    @staticmethod
    def _fix_recognition_width(ocr_model) -> None:
        """
        [메모리 증가 방지 #66] 입력 폭을 REC_WIDTH_RATIOS 중 하나로만 정해 입력 모양 수를 고정한다.
        """
        recognizer = getattr(ocr_model, "text_recognizer", None)
        if recognizer is None or not hasattr(recognizer, "resize_norm_img"):
            logger.warning("[OCRSingletonEngine] 인식기 구조가 예상과 달라 입력 폭을 고정하지 못했습니다.")
            return
        original = recognizer.resize_norm_img
        ratios = sorted(float(x) for x in settings.REC_WIDTH_RATIOS.split(",") if x.strip())

        def fixed_width(img, max_wh_ratio):
            h, w = img.shape[:2]
            own = w / max(h, 1)
            return original(img, next((r for r in ratios if own <= r), ratios[-1]))

        recognizer.resize_norm_img = fixed_width

    @staticmethod
    def _to_fixed_canvas(image: np.ndarray) -> Tuple[np.ndarray, float]:
        """
        [메모리 증가 방지 #66 + 작은 ROI 확대 보정]
        검출 입력을 항상 OCR_CANVAS_WIDTH × OCR_CANVAS_HEIGHT 고정 모양으로 유지하면서,
        작은 성분표 ROI 크롭 이미지(높이 <= 800, 폭 <= 1300)는 동일 캔버스 안에서 최대 1.8배 확대하여
        11~12px 작은 한글 원재료명 인식률을 높인다(캔버스 크기는 고정이라 추가 메모리 증가 0).
        """
        import cv2

        if image.ndim == 2:
            image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
        canvas_w, canvas_h = settings.OCR_CANVAS_WIDTH, settings.OCR_CANVAS_HEIGHT
        h, w = image.shape[:2]
        max_scale = 1.8 if (h <= 800 and w <= 1350) else 1.0
        scale = min(canvas_w / max(w, 1), canvas_h / max(h, 1), max_scale)
        if abs(scale - 1.0) > 0.05:
            interp = cv2.INTER_CUBIC if scale > 1.0 else cv2.INTER_AREA
            image = cv2.resize(
                image,
                (min(canvas_w, max(1, int(w * scale))), min(canvas_h, max(1, int(h * scale)))),
                interpolation=interp,
            )
        canvas = np.full((canvas_h, canvas_w, 3), 255, dtype=np.uint8)
        canvas[: image.shape[0], : image.shape[1]] = image
        return canvas, scale

    def _ensure_win_ocr_daemon(self):
        import subprocess

        if self._win_ocr_proc is not None and self._win_ocr_proc.poll() is None:
            return self._win_ocr_proc

        ps_daemon_script = """
[Console]::InputEncoding = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Foundation, ContentType = WindowsRuntime]

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}
$lang = New-Object Windows.Globalization.Language('ko')
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)

while ($null -ne ($imgPath = [Console]::In.ReadLine())) {
    $imgPath = $imgPath.Trim()
    if ([string]::IsNullOrEmpty($imgPath)) { continue }
    $fs = $null
    $stream = $null
    try {
        $fs = [System.IO.File]::OpenRead($imgPath)
        $stream = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($fs)
        $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        $lines = @()
        foreach ($line in $result.Lines) {
            $minX = 999999; $minY = 999999; $maxX = 0; $maxY = 0
            foreach ($word in $line.Words) {
                $r = $word.BoundingRect
                if ($r.X -lt $minX) { $minX = $r.X }
                if ($r.Y -lt $minY) { $minY = $r.Y }
                if (($r.X + $r.Width) -gt $maxX) { $maxX = $r.X + $r.Width }
                if (($r.Y + $r.Height) -gt $maxY) { $maxY = $r.Y + $r.Height }
            }
            $lines += @{
                text = ($line.Words | ForEach-Object { $_.Text }) -join ''
                text_spaced = $line.Text
                x1 = $minX; y1 = $minY; x2 = $maxX; y2 = $maxY
            }
        }
        [Console]::Out.WriteLine((ConvertTo-Json -InputObject @($lines) -Compress))
        [Console]::Out.Flush()
    } catch {
        [Console]::Out.WriteLine("[]")
        [Console]::Out.Flush()
    } finally {
        if ($null -ne $stream) { $stream.Dispose() }
        if ($null -ne $fs) { $fs.Dispose() }
    }
}
"""
        self._win_ocr_proc = subprocess.Popen(
            ["powershell", "-NoProfile", "-Command", ps_daemon_script],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
        return self._win_ocr_proc

    def _run_windows_native_ocr(
        self, image: np.ndarray
    ) -> List[Tuple[List[List[float]], str, float]]:
        """
        Windows.Media.Ocr 엔진은 11~13px 웹 한글 폰트(원재료명 표·소형 상품명)를 1x 해상도에서
        누락하거나 오인식('원IH료멍')하는 특성이 있으므로, 저해상도/중해상도 입력을 최대 2.0배
        고화질 보간(INTER_CUBIC) 후 추론하고 좌표를 원본 스케일로 정확히 복원합니다.
        """
        import json
        import os
        import tempfile
        import cv2

        h, w = image.shape[:2]
        scale = min(2.0, 2560.0 / max(w, 1), 3200.0 / max(h, 1))
        if scale > 1.12:
            work_img = cv2.resize(
                image,
                (max(1, int(round(w * scale))), max(1, int(round(h * scale)))),
                interpolation=cv2.INTER_CUBIC,
            )
        else:
            scale = 1.0
            work_img = image

        with tempfile.NamedTemporaryFile(suffix=".bmp", delete=False) as tmp_file:
            tmp_path = tmp_file.name

        try:
            ok, encoded_buf = cv2.imencode(".bmp", work_img)
            if not ok:
                logger.error("[WindowsNativeOCR] BMP 인코딩 실패")
                return []
            with open(tmp_path, "wb") as out_f:
                out_f.write(encoded_buf.tobytes())
            if work_img is not image:
                del work_img
            with self._win_ocr_lock:
                proc = self._ensure_win_ocr_daemon()
                assert proc.stdin is not None and proc.stdout is not None
                proc.stdin.write(tmp_path + "\n")
                proc.stdin.flush()
                stdout_str = proc.stdout.readline().strip()

            if not stdout_str:
                return []

            raw_lines = json.loads(stdout_str)
            if isinstance(raw_lines, dict):
                raw_lines = [raw_lines]

            parsed_items: List[Tuple[List[List[float]], str, float]] = []
            for item in raw_lines:
                if not item:
                    continue
                x1 = float(item.get("x1", 0)) / scale
                y1 = float(item.get("y1", 0)) / scale
                x2 = float(item.get("x2", 0)) / scale
                y2 = float(item.get("y2", 0)) / scale
                box = [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]
                text = str(item.get("text_spaced") or item.get("text") or "").strip()
                if text:
                    parsed_items.append((box, text, 0.95))
            return parsed_items
        except Exception as exc:
            logger.error(f"[WindowsNativeOCR] 추론 오류: {exc}")
            return []
        finally:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    def run_ocr(self, image: np.ndarray) -> List[Tuple[List[List[float]], str, float]]:
        """
        OCR을 실행하고 결과를 표준화된 리스트 [(box_points, text, confidence), ...] 로 반환합니다.
        """
        if getattr(self, "_use_windows_native_ocr", False):
            return self._run_windows_native_ocr(image)

        if self._ocr_model is None:
            self._load_model()
            if getattr(self, "_use_windows_native_ocr", False):
                return self._run_windows_native_ocr(image)
            if self._ocr_model is None:
                return []

        canvas, scale = self._to_fixed_canvas(image)
        raw_result: Any = self._ocr_model.ocr(canvas, cls=False)
        del canvas
        parsed_items: List[Tuple[List[List[float]], str, float]] = []

        if not raw_result:
            return parsed_items

        lines = raw_result[0] if isinstance(raw_result, list) and len(raw_result) > 0 else []
        if not lines:
            return parsed_items

        img_h, img_w = image.shape[:2]
        en_model = getattr(self, "_en_ocr_model", None)

        for line in lines:
            if not line or len(line) < 2:
                continue
            box = [[float(x) / scale, float(y) / scale] for x, y in line[0]]
            text_info = line[1]
            if isinstance(text_info, (list, tuple)) and len(text_info) >= 2:
                text = str(text_info[0]).strip()
                score = float(text_info[1])
                if not text:
                    continue

                # [en_PP-OCRv4 정밀 재인식]
                # 한글이 없는 박스 중 (1) 숫자/통화 기호가 포함된 박스(가격 '$29.99'/'$1.50', 중량 '5 lb', 별점/리뷰수) 또는
                # (2) 2단어 이상 영문 문장/성분표 줄(쉼표·괄호 보존 필요)만 원본 해상도에서 타이트하게 크롭해 재인식한다.
                # 단일 영문 단어('Would', 'Make', 'You')는 korean_PP-OCRv4도 정확하므로 건너뛰어 속도와 이웃 글자 침범을 방지한다.
                if (
                    en_model is not None
                    and not re.search(r"[가-힣]", text)
                    and (
                        re.search(r"[\$€£¥\d]", text)
                        or (len(text) >= 12 and " " in text and re.search(r"[A-Za-z]{3,}", text))
                    )
                ):
                    try:
                        xs = [pt[0] for pt in box]
                        ys = [pt[1] for pt in box]
                        # 통화·가격 박스만 좌우 약간(2px) 여유를 주고, 단어 박스는 이웃 단어 침범 방지를 위해 1px 타이트 크롭
                        is_currency_box = bool(re.search(r"[\$€£¥]|KRW|USD|EUR|GBP", text, re.IGNORECASE))
                        pad_x = 2 if is_currency_box else 1
                        pad_y = 2
                        cx1 = max(0, int(round(min(xs))) - pad_x)
                        cy1 = max(0, int(round(min(ys))) - pad_y)
                        cx2 = min(img_w, int(round(max(xs))) + pad_x)
                        cy2 = min(img_h, int(round(max(ys))) + pad_y)
                        if (cx2 - cx1) >= 8 and (cy2 - cy1) >= 8:
                            crop = image[cy1:cy2, cx1:cx2]
                            en_res = en_model.ocr(crop, det=False, cls=False)
                            if en_res and en_res[0] and en_res[0][0]:
                                en_text = str(en_res[0][0][0]).strip()
                                en_score = float(en_res[0][0][1])
                                lost_fx_sym = any(sym in text and sym not in en_text for sym in ("€", "£", "¥", "₩"))
                                if en_text and en_score >= 0.72 and not lost_fx_sym:
                                    text = en_text
                                    score = max(score, en_score)
                    except Exception:
                        pass

                parsed_items.append((box, text, score))

        return parsed_items

    @staticmethod
    def calculate_bbox_area(box: List[List[float]]) -> float:
        xs = [pt[0] for pt in box]
        ys = [pt[1] for pt in box]
        width = max(xs) - min(xs)
        height = max(ys) - min(ys)
        return float(max(0.0, width) * max(0.0, height))

    @staticmethod
    def _merge_horizontal_line_items(parsed: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        같은 줄에서 살짝 떨어진 채 분리된 조각(예: '[단독]' + '나이키 에어포스 1', '109,000' + '원')을
        하나의 줄로 병합합니다. (2단 표의 좌/우 열처럼 간격이 넓은 경우는 병합하지 않음)
        """
        if len(parsed) <= 1:
            return parsed
        ordered = sorted(parsed, key=lambda it: (it["cy"], it["x1"]))
        used = [False] * len(ordered)
        merged_out: List[Dict[str, Any]] = []

        for i, base in enumerate(ordered):
            if used[i]:
                continue
            cur = dict(base)
            used[i] = True
            changed = True
            while changed:
                changed = False
                for j in range(len(ordered)):
                    if used[j]:
                        continue
                    nxt = ordered[j]
                    overlap_y = min(cur["y2"], nxt["y2"]) - max(cur["y1"], nxt["y1"])
                    min_h = max(1.0, min(cur["h"], nxt["h"]))
                    max_h = max(cur["h"], nxt["h"])
                    if overlap_y < 0.58 * min_h or (max_h / min_h) > 1.85:
                        continue
                    avg_h = (cur["h"] + nxt["h"]) * 0.5
                    max_x_gap = max(16.0, avg_h * 1.45)
                    # PaddleOCR 단어 박스는 인접 단어끼리 가로로 6~14px 겹치는 경우가 많으므로 겹침 허용폭 확대
                    max_x_overlap = max(14.0, avg_h * 0.65)
                    # 3단 레이아웃에서 중앙 컬럼 긴 제목 줄과 우측 Buy Box 단독 가격('KRW49,203')이
                    # 컬럼 간격(gap > 16px)을 넘어 하나로 합쳐지지 않도록 차단
                    right_gap = nxt["x1"] - cur["x2"]
                    left_gap = cur["x1"] - nxt["x2"]
                    if -max_x_overlap <= right_gap <= max_x_gap:
                        if (
                            right_gap > max(14.0, min_h * 0.75)
                            and _MAIN_PRICE_RE.search(nxt["text"])
                            and len(cur["text"]) >= 8
                            and not _MAIN_PRICE_RE.search(cur["text"])
                        ):
                            continue
                        cur["text"] = f"{cur['text']} {nxt['text']}".strip()
                    elif -max_x_overlap <= left_gap <= max_x_gap:
                        if (
                            left_gap > max(14.0, min_h * 0.75)
                            and _MAIN_PRICE_RE.search(cur["text"])
                            and len(nxt["text"]) >= 8
                            and not _MAIN_PRICE_RE.search(nxt["text"])
                        ):
                            continue
                        cur["text"] = f"{nxt['text']} {cur['text']}".strip()
                    else:
                        continue
                    cur["x1"] = min(cur["x1"], nxt["x1"])
                    cur["y1"] = min(cur["y1"], nxt["y1"])
                    cur["x2"] = max(cur["x2"], nxt["x2"])
                    cur["y2"] = max(cur["y2"], nxt["y2"])
                    cur["w"] = cur["x2"] - cur["x1"]
                    cur["h"] = cur["y2"] - cur["y1"]
                    cur["cx"] = (cur["x1"] + cur["x2"]) * 0.5
                    cur["cy"] = (cur["y1"] + cur["y2"]) * 0.5
                    cur["area"] = cur["w"] * cur["h"]
                    cur["score"] = max(cur["score"], nxt["score"])
                    used[j] = True
                    changed = True
            merged_out.append(cur)

        merged_out.sort(key=lambda it: (it["y1"], it["x1"]))
        return merged_out

    @staticmethod
    def _parse_price_and_currency(text: str) -> Tuple[Optional[Union[int, float]], Optional[str]]:
        """
        대표 판매가 텍스트('31,900원', '₩109,000', '$12.99', 'US $14 50', '€19.90', '£9.99', '¥1,980')에서
        (가격, 통화코드) 튜플을 추출합니다. KRW/JPY는 int, USD/EUR/GBP 소수 가격은 float으로 반환합니다.
        """
        if not text:
            return None, None
        # 괄호 안 단위가격 '(100g당 638원)', '($0.45 / Ounce)' 및 후행 단위가격 '30.0 ¢/lb' 제거
        cleaned = _UNIT_PRICE_TRAILING_RE.sub(" ", _UNIT_PRICE_PAREN_RE.sub(" ", text))

        # 1) 한국 원화 (KRW: '원', '₩', 'KRW' + OCR 쉼표 오인식 'KRW15 017', 'KRW15|017', 'KRW23.371')
        krw_matches = re.findall(
            r"(?:₩\s*)?(\d{1,3}(?:,\d{3})+|\b\d{3,8})\s*원|"
            r"₩\s*(\d{1,3}(?:,\d{3})+|\d{3,8})(?:\.\d{1,2})?|"
            r"(?<![A-Za-z])KRW\s*(\d{1,3}(?:[,|.]\d{3})+|\d{1,3}\s+\d{3}(?!\d)|\d{3,8})(?:\.(\d{1,2})(?!\d))?",
            cleaned,
            re.IGNORECASE,
        )
        krw_vals: List[Union[int, float]] = []
        for g1, g2, g3, g3_dec in krw_matches:
            raw_num = re.sub(r"[,|.\s]", "", (g1 or g2 or g3 or "")).strip()
            if not raw_num.isdigit():
                continue
            val_int = int(raw_num)
            if 100 <= val_int <= 100_000_000:
                if g3 and g3_dec and int(g3_dec) > 0:
                    krw_vals.append(round(float(f"{val_int}.{g3_dec}"), 2))
                else:
                    krw_vals.append(val_int)
        if krw_vals:
            return krw_vals[-1], "KRW"

        # 2) 외화 (USD / EUR / GBP / JPY)
        fx_pattern = re.compile(
            r"(?:(US\s*\$|\$|USD)\s*(\d{1,4}(?:,\d{3})*(?:\.\d{2})?)(?:\s+(\d{2})(?!\d))?)|"
            r"(?:(€|EUR)\s*(\d{1,4}(?:,\d{3})*(?:\.\d{2})?))|"
            r"(?:(£|GBP)\s*(\d{1,4}(?:,\d{3})*(?:\.\d{2})?))|"
            r"(?:([¥￥]|JPY)\s*(\d{1,3}(?:,\d{3})+|\d{3,8}))",
            re.IGNORECASE,
        )
        fx_vals: List[Tuple[Union[int, float], str]] = []
        for m in fx_pattern.finditer(cleaned):
            raw_token = ""
            if m.group(1):
                cur = "USD"
                raw_token = m.group(2)
                num_str = raw_token.replace(",", "")
                cents = m.group(3)
                # 아마존 위첨자 센트('$16<sup>99</sup>')는 화면에 소수점('.')이 아예 없어
                # OCR이 쉼표 없는 4자리 '$1699' (또는 '$1699 99')로 읽는다 -> 16.99 복원
                if "," not in raw_token and "." not in num_str and len(num_str) == 4 and num_str.isdigit():
                    num_str = f"{num_str[:-2]}.{num_str[-2:]}"
                elif cents and "." not in num_str:
                    num_str = f"{num_str}.{cents}"
            elif m.group(4):
                cur = "EUR"
                raw_token = m.group(5)
                num_str = raw_token.replace(",", "")
                if "," not in raw_token and "." not in num_str and len(num_str) == 4 and num_str.isdigit():
                    num_str = f"{num_str[:-2]}.{num_str[-2:]}"
            elif m.group(6):
                cur = "GBP"
                raw_token = m.group(7)
                num_str = raw_token.replace(",", "")
                if "," not in raw_token and "." not in num_str and len(num_str) == 4 and num_str.isdigit():
                    num_str = f"{num_str[:-2]}.{num_str[-2:]}"
            elif m.group(8):
                cur = "JPY"
                num_str = m.group(9).replace(",", "")
            else:
                continue

            try:
                fval = float(num_str)
            except ValueError:
                continue
            if cur == "JPY":
                ival = int(round(fval))
                if 50 <= ival <= 10_000_000:
                    fx_vals.append((ival, cur))
            else:
                if 0.01 <= fval <= 1_000_000.0:
                    parsed: Union[int, float] = int(fval) if (fval.is_integer() and "." not in num_str) else round(fval, 2)
                    fx_vals.append((parsed, cur))

        if fx_vals:
            # Walmart 'Now $1.50 $3.76'처럼 현재 판매가가 'Now' 직후(앞쪽)에 오고 취소선 원가가 뒤에 오는 경우 앞쪽 우선
            if re.search(r"\bnow\s*(?:US\s*)?[\$€£]", cleaned, re.IGNORECASE):
                return fx_vals[0]
            return fx_vals[-1]
        return None, None

    @staticmethod
    def _parse_price_amount(text: str) -> Optional[Union[int, float]]:
        """대표 판매가 텍스트에서 숫자 가격(KRW 정수 또는 USD 등 소수점)을 추출합니다."""
        amount, _currency = OCRSingletonEngine._parse_price_and_currency(text)
        return amount

    @staticmethod
    def _extract_label_product_name(parsed: List[Dict[str, Any]]) -> Optional[str]:
        """
        오프라인 실물 포장지(식품표시사항 / 화장품 표시라벨)의 '제품명: ...' 또는
        2단 표('제품명' | '신라면') 구조에서 명시적 제품명을 추출합니다.
        """
        for it in parsed:
            txt = it["text"].strip()
            # 1) 2단 표: 좌측 셀이 '제품명' 단독 헤더인 경우 같은 행 우측 셀 탐색
            if _LABEL_NAME_KEY_ONLY_RE.match(txt):
                right_cells = []
                for other in parsed:
                    if other is it:
                        continue
                    if other["x1"] < it["x2"] - 8.0:
                        continue
                    overlap_y = min(it["y2"], other["y2"]) - max(it["y1"], other["y1"])
                    min_h = max(1.0, min(it["h"], other["h"]))
                    cy_diff = abs(it["cy"] - other["cy"])
                    if overlap_y >= 0.35 * min_h or cy_diff <= max(it["h"], other["h"]) * 0.75:
                        right_cells.append(other)
                if right_cells:
                    right_cells.sort(key=lambda c: c["x1"])
                    val = right_cells[0]["text"].strip(" :：·•|")
                    val = _LABEL_NEXT_FIELD_CUT_RE.sub("", val).strip()
                    if val and len(val) >= 2 and not _LABEL_PLACEHOLDER_VALUE_RE.search(val):
                        return val
                continue

            # 2) 한 줄 인라인: '제품명 : 농심 신라면' / 'Product Name: Skippy Peanut Butter'
            m = _LABEL_NAME_INLINE_RE.match(txt)
            if m:
                val = (m.group(1) or m.group(2) or "").strip(" :：·•|")
                val = _LABEL_NEXT_FIELD_CUT_RE.sub("", val).strip()
                if val and len(val) >= 2 and not _LABEL_PLACEHOLDER_VALUE_RE.search(val):
                    return val
        return None

    def extract_product_title_and_category(
        self,
        ocr_items: List[Tuple[List[List[float]], str, float]],
        img_width: int,
        img_height: int,
    ) -> Tuple[Optional[str], str, List[str]]:
        """
        [Phase 1: 전 쇼핑몰 호환 레이아웃 삼각측량 기반 상품명 추출 & 다중 신호 카테고리 분류]
        (기존 3-튜플 호환 래퍼; 가격까지 함께 얻으려면 `extract_product_metadata` 사용)
        """
        title, category, breadcrumbs, _price = self.extract_product_metadata(
            ocr_items, img_width=img_width, img_height=img_height
        )
        return title, category, breadcrumbs

    def extract_product_metadata(
        self,
        ocr_items: List[Tuple[List[List[float]], str, float]],
        img_width: int,
        img_height: int,
    ) -> Tuple[Optional[str], str, List[str], Optional[Union[int, float]]]:
        """
        [Phase 1: 전 쇼핑몰 호환 레이아웃 삼각측량 기반 상품명·카테고리·카테고리경로·대표 판매가 추출]
        (기존 4-튜플 호환 래퍼; 통화 코드까지 함께 얻으려면 `extract_product_metadata_with_currency` 사용)
        """
        title, category, breadcrumbs, price, _currency = self.extract_product_metadata_with_currency(
            ocr_items, img_width=img_width, img_height=img_height
        )
        return title, category, breadcrumbs, price

    def extract_product_metadata_with_currency(
        self,
        ocr_items: List[Tuple[List[List[float]], str, float]],
        img_width: int,
        img_height: int,
    ) -> Tuple[Optional[str], str, List[str], Optional[Union[int, float]], Optional[str]]:
        """
        [Phase 1: 한·영 전 쇼핑몰 호환 레이아웃 삼각측량 기반 상품명·카테고리·카테고리경로·대표 판매가·통화 추출]
        쿠팡·네이버·무신사 등 한국 쇼핑몰과 Amazon·iHerb·Target 등 영문 쇼핑몰을 모두 지원합니다.
        """
        if not ocr_items:
            return None, "unknown", [], None, None

        W = max(float(img_width), 1.0)
        H = max(float(img_height), 1.0)

        raw_parsed: List[Dict[str, Any]] = []
        for box, raw_text, score in ocr_items:
            text = raw_text.strip()
            if score < 0.45 or len(text) < 1:
                continue
            xs = [pt[0] for pt in box]
            ys = [pt[1] for pt in box]
            x1, x2 = float(min(xs)), float(max(xs))
            y1, y2 = float(min(ys)), float(max(ys))
            w, h = max(1.0, x2 - x1), max(1.0, y2 - y1)
            raw_parsed.append(
                {
                    "text": text,
                    "score": float(score),
                    "x1": x1, "y1": y1, "x2": x2, "y2": y2,
                    "w": w, "h": h,
                    "cx": (x1 + x2) * 0.5,
                    "cy": (y1 + y2) * 0.5,
                    "area": w * h,
                }
            )

        parsed = [it for it in self._merge_horizontal_line_items(raw_parsed) if len(it["text"]) >= 2]
        if not parsed:
            return None, "unknown", [], None, None

        heights = sorted(it["h"] for it in parsed)
        median_h = heights[len(heights) // 2] if heights else 16.0

        breadcrumbs: List[str] = []
        page_context_lines: List[str] = []
        main_prices: List[Dict[str, Any]] = []
        review_anchors: List[Dict[str, Any]] = []
        buy_buttons: List[Dict[str, Any]] = []

        # 우측 끝 크롬 사이드패널(꿀픽 등) 제외 기준선: 넓은 데스크톱 창에서 x1 > 0.80*W
        sidebar_x = 0.80 * W if W >= 960 else 0.96 * W

        # 상품 상세 하단 스폰서 광고/추천 경계선('Report an issue...', '함께 비교하면 좋을 상품' 등) 탐지
        below_hero_y = H * 1.05
        for it in parsed:
            if it["y1"] >= 0.45 * H and _BELOW_HERO_BOUNDARY_RE.search(it["text"]):
                below_hero_y = min(below_hero_y, it["y1"])

        for it in parsed:
            txt = it["text"]
            if it["x1"] <= sidebar_x and it["y1"] <= 0.98 * H:
                page_context_lines.append(txt)

            if _BREADCRUMB_RE.search(txt) and it["y1"] < 0.36 * H and it["x1"] <= sidebar_x:
                breadcrumbs.append(txt)

            if it["y1"] < 0.11 * H or it["y1"] >= below_hero_y:
                continue

            # 우측 Buy Box(Walmart/Amazon 등) 내부 중앙 정렬된 'Add to cart' 버튼 텍스트는 x1≈0.80~0.88*W에 위치할 수 있음
            if it["x1"] <= 0.88 * W and _BUY_BUTTON_RE.search(txt):
                buy_buttons.append(it)

            if it["x1"] > sidebar_x:
                continue

            txt_for_price = _UNIT_PRICE_TRAILING_RE.sub(" ", _UNIT_PRICE_PAREN_RE.sub(" ", txt)).strip()
            if (
                len(txt_for_price) <= 46
                and _MAIN_PRICE_RE.search(txt_for_price)
                and not _SECONDARY_PRICE_NOISE_RE.search(txt_for_price)
            ):
                main_prices.append(it)
            if _REVIEW_ANCHOR_RE.search(txt):
                review_anchors.append(it)

        # [Buy-Box 삼각측량]
        # 1) 리뷰/별점 바로 아래 메인 가격(아마존 3단 레이아웃·쿠팡·아이허브 중앙 컬럼)을 최우선으로 삼고,
        #    없으면 구매/장바구니 버튼 기준 또는 우측/중앙 컬럼의 대형 판매가를 선택합니다.
        def _select_primary_price() -> Optional[Dict[str, Any]]:
            if not main_prices:
                return None
            # 2순위 후보(구매 버튼 컬럼의 대표 판매가)를 먼저 계산해 폰트 크기 비교 기준으로 활용
            best_buy_aligned: Optional[Dict[str, Any]] = None
            if buy_buttons:
                btn = min(buy_buttons, key=lambda b: b["y1"])
                aligned = [
                    p for p in main_prices
                    if p["y1"] <= btn["y2"] + 30.0 and abs(p["x1"] - btn["x1"]) <= 0.25 * W
                ]
                if aligned:
                    best_buy_aligned = max(aligned, key=lambda p: (p["h"] * 1.6 - (p["y1"] / H) * 20.0))

            # 1순위: 같은 컬럼 리뷰/별점 앵커 바로 아래(0 ~ 0.30*H)에 위치한 메인 판매가
            # 단, Walmart처럼 중앙 컬럼에는 가로로 나란히 놓인 작은 옵션 카드 가격('$7.28 | $17.54', h=17)만 있고
            # 우측 Buy Box 구매 버튼 위에 더 큰 단독 판매가('$7.28', h=24)가 있으면 Buy Box 대형 가격을 우선한다.
            if review_anchors:
                rev_aligned = [
                    p for p in main_prices
                    if p["y1"] <= 0.72 * H
                    and any(
                        abs(r["x1"] - p["x1"]) <= 0.16 * W
                        and (r["y1"] - 10.0) <= p["y1"] <= (r["y2"] + 0.30 * H)
                        for r in review_anchors
                    )
                ]
                if rev_aligned:
                    # 같은 가로줄에 2개 이상 가격이 나란히 놓인 옵션 선택 카드('$7.28' | '$17.54')는 단독 가격보다 후순위
                    non_variant_rev = [
                        p for p in rev_aligned
                        if not any(
                            other is not p and abs(other["cy"] - p["cy"]) <= max(14.0, p["h"] * 0.85)
                            for other in main_prices
                        )
                    ]
                    best_rev = max(
                        non_variant_rev or rev_aligned,
                        key=lambda p: (p["h"] * 1.6 - (p["y1"] / H) * 20.0),
                    )
                    is_variant_row = best_rev not in non_variant_rev
                    if best_buy_aligned is None or (
                        not is_variant_row and best_rev["h"] >= best_buy_aligned["h"] * 0.88
                    ):
                        return best_rev

            # 2순위: 구매 버튼 위쪽(y1 < buy_y + 30) & 같은 컬럼의 가격
            #        단, 아마존 3단 레이아웃처럼 구매 버튼이 우측 끝(x1>=0.72*W)에 있고 중앙 컬럼에 동급 대형 가격이 있으면 중앙 우선
            if best_buy_aligned is not None and buy_buttons:
                btn = min(buy_buttons, key=lambda b: b["y1"])
                if btn["x1"] >= 0.72 * W and best_buy_aligned["x1"] >= 0.72 * W:
                    center_prices = [
                        p for p in main_prices
                        if 0.30 * W <= p["x1"] <= 0.68 * W
                        and p["y1"] <= 0.68 * H
                        and p["h"] >= best_buy_aligned["h"] * 0.88
                    ]
                    if center_prices:
                        return max(center_prices, key=lambda p: (p["h"] * 1.6 - (p["y1"] / H) * 20.0))
                return best_buy_aligned

            center_col = [p for p in main_prices if 0.28 * W <= p["x1"] <= 0.70 * W and p["y1"] <= 0.72 * H]
            right_col = [p for p in main_prices if 0.28 * W <= p["x1"] <= 0.78 * W and p["y1"] <= 0.72 * H]
            pool = center_col or right_col or [p for p in main_prices if p["y1"] <= 0.75 * H] or main_prices
            return max(pool, key=lambda p: (p["h"] * 1.5 - (p["y1"] / H) * 22.0))

        price_ref = _select_primary_price()
        detected_price, detected_currency = (
            self._parse_price_and_currency(price_ref["text"]) if price_ref is not None else (None, None)
        )

        # 리뷰/원산지 앵커는 메인 가격보다 위(또는 같은 컬럼 상단)에 있을 때만 제목 하단 경계로 채택
        # (스마트스토어처럼 하단 탭바에 '리뷰 1,234'가 있는 경우 제목 경계를 망치지 않도록 방어)
        ref: Optional[Dict[str, Any]] = price_ref
        if review_anchors:
            if price_ref is not None:
                upper_reviews = [
                    r for r in review_anchors
                    if abs(r["x1"] - price_ref["x1"]) <= 0.16 * W
                    and (price_ref["y1"] - 0.28 * H) <= r["y1"] <= price_ref["y1"] + 10.0
                ]
                if upper_reviews:
                    ref = min(upper_reviews, key=lambda r: r["y1"])
                else:
                    # 아마존 3단 레이아웃(도서 등): 가격은 우측 Buy-Box(x1>=0.64*W)에 있고,
                    # 상품명·별점 리뷰는 중앙 컬럼(x1=0.25~0.62*W)에 분리된 경우 중앙 리뷰 앵커를 제목 기준으로 채택
                    center_revs = [
                        r for r in review_anchors
                        if 0.25 * W <= r["x1"] <= 0.62 * W
                        and r["y1"] <= 0.60 * H
                        and (price_ref["x1"] - r["x1"]) >= 0.20 * W
                    ]
                    if center_revs:
                        ref = min(center_revs, key=lambda r: r["y1"])
            else:
                right_rev = [r for r in review_anchors if 0.28 * W <= r["x1"] <= 0.78 * W and r["y1"] <= 0.65 * H]
                pool_rev = right_rev or [r for r in review_anchors if r["y1"] <= 0.65 * H]
                if pool_rev:
                    ref = min(pool_rev, key=lambda r: r["y1"])

        if ref is None and buy_buttons:
            ref = min(buy_buttons, key=lambda b: b["y1"])

        # [오프라인 실물 라벨 우선 추출]
        # 쇼핑몰 구매영역(구매버튼·리뷰 앵커)이 없는 실물 포장지 뒷면/라벨 사진에서
        # '제품명: ...' / '품목명: ...' 표기가 명시되어 있으면 이를 최우선 상품명으로 채택합니다.
        if not buy_buttons and not review_anchors:
            label_title = self._extract_label_product_name(parsed)
            if label_title:
                label_title = re.sub(r"\s+", " ", label_title).strip()
                label_title = re.sub(
                    r"(?<!\d)(\d{2,3})9(?=\s*(?:\d+\s*(?:개|봉|팩|입|병|캔)|[x×*,]|개|봉|팩|입|$))",
                    r"\1g",
                    label_title,
                )
                label_cat = classify_product_category(label_title, breadcrumbs, page_context_lines)
                return label_title, label_cat, breadcrumbs, detected_price, detected_currency

        candidates: List[Tuple[float, Dict[str, Any]]] = []
        for it in parsed:
            raw_txt = it["text"]
            txt = _TITLE_INLINE_SUFFIX_RE.sub("", raw_txt).strip()
            if it is ref or it is price_ref:
                continue
            if it["y1"] >= below_hero_y:
                continue
            if not txt:
                continue
            if _BREADCRUMB_RE.search(txt):
                continue
            if _REVIEW_ANCHOR_RE.search(txt) or (_MAIN_PRICE_RE.search(txt) and len(txt) < 28):
                continue
            if _NON_TITLE_LINE_RE.search(txt):
                continue
            if not re.search(r"[가-힣A-Za-z]{2,}", txt):
                continue

            pts = 0.0
            if it["x1"] > sidebar_x:
                pts -= 130.0

            # 깨진 한자/낱자모/비표준 한글/혼합 잡음(예: '99.8%금잠4적 • 판매자의 다른 수,醬') 강력 감점
            if (
                _TITLE_GARBLE_CHAR_RE.search(txt)
                or _has_uncommon_garble_hangul(txt)
                or _TITLE_GARBLE_MIX_RE.search(txt)
            ):
                pts -= 95.0

            if ref is not None:
                same_col = (
                    abs(it["x1"] - ref["x1"]) <= 0.14 * W
                    or (
                        ref["w"] <= 0.22 * W
                        and ref["x1"] - 0.06 * W <= it["x1"] <= ref["x2"] + 0.06 * W
                        and it["x1"] <= sidebar_x
                    )
                )
                # 다나와/가격비교처럼 사진+가격표 위쪽 상단 전체폭에 상품명이 배치된 레이아웃인지 확인
                is_top_spanning_header = (
                    it["y2"] <= ref["y1"] - 0.025 * H
                    and 0.11 * H <= it["y1"] <= 0.34 * H
                    and it["x1"] <= 0.32 * W
                    and it["w"] >= 0.22 * W
                    and it["h"] >= 1.05 * median_h
                )

                if same_col and it["y2"] <= ref["y1"] + max(14.0, 0.025 * H):
                    dy_ratio = max(0.0, ref["y1"] - it["y2"]) / H
                    if dy_ratio <= 0.32:
                        pts += 135.0 - dy_ratio * 210.0
                    elif dy_ratio <= 0.50:
                        pts += 68.0 - (dy_ratio - 0.32) * 180.0
                elif is_top_spanning_header:
                    pts += 82.0
                elif it["x2"] < ref["x1"] - 0.03 * W:
                    # 앵커 왼쪽 상품 갤러리 사진 내부 텍스트 감점
                    # 단, 3단 레이아웃에서 가격이 우측 Buy Box(x1>=0.65*W)에만 있을 때 중앙 컬럼(x1>=0.28*W) 상단 대형 제목은 감점하지 않음
                    if not (ref["x1"] >= 0.65 * W and 0.28 * W <= it["x1"] <= 0.62 * W and it["y1"] <= 0.40 * H and it["h"] >= 1.2 * median_h):
                        pts -= 80.0
                elif price_ref is not None and it["y1"] > price_ref["y2"] + max(14.0, 0.025 * H):
                    # 메인 판매가보다 아래는 배송·옵션 영역
                    pts -= 55.0
                elif it["y1"] > ref["y2"] + max(16.0, 0.03 * H):
                    pts -= 45.0
            else:
                # 가격/리뷰/구매버튼 앵커가 전혀 없는 화면: 상단~중단 제목 크기·길이 중심 평가
                if 0.12 * H <= it["cy"] <= 0.55 * H:
                    pts += 35.0
                pts += min(it["area"] / 900.0, 40.0)

            # 최상단 브라우저 탭·주소창·쇼핑몰 GNB 감점
            if H >= 380 and it["cy"] < 0.11 * H:
                pts -= 70.0
            elif 0.12 * H <= it["cy"] <= 0.65 * H and it["x1"] <= sidebar_x:
                pts += 18.0

            # 텍스트 길이 & 한글/영문 구성 점수 (짧은 단독 브랜드명 '한샘', '나이키'보다 본 상품명 우대)
            if re.search(r"[가-힣]", txt):
                pts += 15.0
            tlen = len(txt)
            if 12 <= tlen <= 95:
                pts += 34.0
            elif 7 <= tlen < 12:
                pts += 18.0
            elif tlen <= 4:
                pts -= 16.0

            # 폰트 높이 비율 점수 (본문보다 눈에 띄게 큰 제목 폰트 우대, 사진 속 초대형 배너 글씨 감점)
            rel_h = it["h"] / max(median_h, 8.0)
            h_ratio = it["h"] / H
            if H >= 400 and h_ratio > 0.10 and tlen <= 12:
                pts -= 42.0
            elif 1.30 <= rel_h <= 2.8:
                pts += 34.0
            elif 1.05 <= rel_h < 1.30:
                pts += 22.0
            elif 0.82 <= rel_h < 1.05:
                pts += 10.0
            elif rel_h < 0.72:
                pts -= 12.0

            candidates.append((pts, it))

        if not candidates:
            fallback_pool = [
                it
                for it in parsed
                if not _NON_TITLE_LINE_RE.search(it["text"])
                and self.is_ingredient_anchor(it["text"]) == 0
                and it["text"].count(",") < 3
            ]
            title = max(fallback_pool, key=lambda it: it["area"])["text"] if fallback_pool else None
            cat = classify_product_category(title, breadcrumbs, page_context_lines)
            return title, cat, breadcrumbs, detected_price, detected_currency

        candidates.sort(key=lambda pair: pair[0], reverse=True)
        best = candidates[0][1]

        # 다중 줄(2~5줄)로 줄바꿈된 상품명 자동 병합 (같은 X 시작점·유사 폰트 높이·바로 인접한 줄)
        # Amazon 영문 장문 제목은 4~5줄까지 줄바꿈되므로(예: 1줄 'haruharu wonder...', 2줄 'Size', 3~4줄 부제)
        # 위쪽 줄(실제 브랜드/상품명 시작부)을 먼저 병합하고 최대 5줄까지 허용한다.
        merged = [best]
        merged_changed = True
        while merged_changed and len(merged) < 5:
            merged_changed = False
            for direction in ("above", "below"):
                for _, other in candidates[1:]:
                    if other in merged or len(other["text"]) < 3:
                        continue
                    # 쿠팡 상단 브랜드샵 링크('누텔라>', '스키피>')는 다중 줄 제목으로 병합하지 않음
                    if re.search(r"[>›]\s*$", other["text"]) and len(other["text"]) <= 14:
                        continue
                    if abs(other["x1"] - best["x1"]) > max(38.0, 0.055 * W):
                        continue
                    h_ratio_pair = other["h"] / max(best["h"], 1.0)
                    if not (0.62 <= h_ratio_pair <= 1.60):
                        continue
                    top_y = min(m["y1"] for m in merged)
                    bot_y = max(m["y2"] for m in merged)
                    top_cy = min(m["cy"] for m in merged)
                    bot_cy = max(m["cy"] for m in merged)
                    max_gap = max(12.0, best["h"] * 1.45)
                    max_v_overlap = max(8.0, best["h"] * 0.30)
                    is_above = other["cy"] < top_cy - 6.0 and (-max_v_overlap <= top_y - other["y2"] <= max_gap)
                    is_below = other["cy"] > bot_cy + 6.0 and (-max_v_overlap <= other["y1"] - bot_y <= max_gap)
                    if direction == "above" and not is_above:
                        continue
                    if direction == "below" and not is_below:
                        continue
                    if is_above:
                        top_text_cur = min(merged, key=lambda m: m["y1"])["text"].lower()
                        cand_prefix = other["text"].strip(" []()>›.,:;-").lower()
                        if cand_prefix and top_text_cur.startswith(cand_prefix):
                            continue
                    bound_y = ref["y1"] + max(12.0, 0.02 * H) if ref is not None else H
                    if other["y2"] <= bound_y:
                        merged.append(other)
                        merged_changed = True
                        if len(merged) >= 5:
                            break
                if len(merged) >= 5:
                    break

        # 만약 바로 위에 짧은 브랜드명(예: '한샘', '나이키', '라운드랩')이 붙어 있으면 앞에 결합해 품목/브랜드 문맥 보존
        top_line = min(merged, key=lambda m: m["y1"])
        for _, other in candidates[1:]:
            if other in merged:
                continue
            otxt = other["text"].strip(" []()>›.,:;-")
            # 깨진 브랜드 뱃지('보 드A들')나 원형 로고 오인식 소문자 잡음('utrll')은 결합 제외
            if _OCR_GARBLE_TOKEN_RE.search(otxt) or _has_uncommon_garble_hangul(otxt):
                continue
            if not (re.search(r"[가-힣]{2,}", otxt) or re.fullmatch(r"[A-Z][A-Za-z0-9&\- ]{1,15}", otxt)):
                continue
            if 2 <= len(otxt) <= 16 and abs(other["x1"] - top_line["x1"]) <= max(32.0, 0.04 * W):
                gap_up = top_line["y1"] - other["y2"]
                if 0.0 <= gap_up <= max(14.0, top_line["h"] * 1.3) and otxt.lower() not in top_line["text"].lower():
                    merged.append(other)
                    break

        merged.sort(key=lambda m: m["y1"])
        title = " ".join(m["text"] for m in merged)
        # eBay 번역 제목 뒤 꼬리('- 원래 제목 표시') 및 남은 하이픈 정리
        title = _TITLE_INLINE_SUFFIX_RE.sub("", title)
        title = re.sub(r"[\-–—]\s*$", "", title)
        # 같은 줄 오른쪽에 붙은 네이버 스마트스토어 별점('* 4.93 (최근 6개월 ...)') 꼬리 제거
        title = re.sub(r"\s*[*★☆]\s*[0-5]\.\d.*$", "", title)
        # OCR이 각도 기호('°')를 중국어 마침표('。')로 읽은 경우('360。' -> '360°') 보정
        title = re.sub(r"(\d+)\s*。", r"\1°", title)
        # 중복 쉼표·쉼표 앞 공백 정리 ('Potatoes , , 5 lb Bag' / 'Potatoes ,5 lb Bag' -> 'Potatoes, 5 lb Bag')
        title = re.sub(r"\s*,\s*(?:,\s*)+", ", ", title)
        title = re.sub(r"\s+,", ",", title)
        title = re.sub(r"(?<!\d),(?=\S)", ", ", title)
        title = re.sub(r"\s+", " ", title).strip()
        # OCR 중량 오인식 '4009' -> '400g' 보정 (단 연도 2019/2029 및 모델번호 제외)
        title = re.sub(
            r"(?<!\d)(\d{2,3})9(?=\s*(?:\d+\s*(?:개|봉|팩|입|병|캔)|[x×*,]|개|봉|팩|입|$))",
            r"\1g",
            title,
        )

        category = classify_product_category(title, breadcrumbs, page_context_lines)
        return title, category, breadcrumbs, detected_price, detected_currency

    @staticmethod
    def is_ingredient_anchor(text: str) -> int:
        """
        성분표 앵커 매칭 여부를 우선순위 점수로 반환합니다 (한·영 통합).
        - 2: 핵심 성분 앵커 ('원재료명', '전성분', '알레르기 유발물질', 'Ingredients:', 'Active Ingredients', 'Allergens:', 'Contains:')
        - 1: 보조 앵커 ('영양정보', '영양성분', 'Nutrition Facts', 'Supplement Facts')
        - 0: 매칭 안 됨
        """
        raw = (text or "").strip()
        norm = re.sub(r"[\s·•:：()\[\]\-_]+", "", raw)
        if not norm:
            return 0
        if _ANCHOR_PRIMARY_RE.search(norm) or _ANCHOR_PRIMARY_EN_RE.search(raw):
            return 2
        norm_lower = norm.lower()
        for kw in settings.ANCHOR_KEYWORDS:
            kw_norm = kw.replace(" ", "").lower()
            if kw_norm and kw_norm not in ("영양정보", "영양성분", "nutritionfacts", "supplementfacts"):
                if re.search(r"[가-힣]", kw_norm):
                    if kw_norm in norm_lower:
                        return 2
                elif norm_lower.startswith(kw_norm):
                    return 2
        if _ANCHOR_SECONDARY_RE.search(norm):
            return 1
        return 0

    @staticmethod
    def _is_placeholder_table_anchor(
        ocr_items: List[Tuple[List[List[float]], str, float]],
        anchor_box: List[List[float]],
    ) -> bool:
        """
        2단/4단 상품정보제공고시 표에서 앵커('원재료명 및 함량') 바로 오른쪽 셀의 내용이
        '컨텐츠 참조' / '상세설명 참조' / '별도 표기' 같은 플레이스홀더뿐인지 판별합니다.
        """
        ax2 = max(pt[0] for pt in anchor_box)
        ay1 = min(pt[1] for pt in anchor_box)
        ay2 = max(pt[1] for pt in anchor_box)
        row_h = max(16.0, ay2 - ay1)

        right_texts: List[str] = []
        for box, text, score in ocr_items:
            if score < 0.45 or not text:
                continue
            bx1 = min(pt[0] for pt in box)
            by1 = min(pt[1] for pt in box)
            by2 = max(pt[1] for pt in box)
            if bx1 < ax2 - 10.0:
                continue
            # 같은 행(또는 바로 인접한 줄)의 우측 셀만 검사
            if by1 <= ay2 + row_h * 0.9 and by2 >= ay1 - row_h * 0.9:
                right_texts.append(text.strip())

        if not right_texts:
            return False
        joined = " ".join(right_texts)
        # 짧은 셀이 '~참조' / '~표기' 또는 '거 EI즈 大卜조'(컨텐츠 참조 깨짐) 형태면 플레이스홀더로 판정
        if re.search(r"참조\s*$|별도\s*표기|거\s*EI즈|大卜조", joined) and len(joined) <= 18:
            return True
        if not _INGREDIENT_PLACEHOLDER_RE.search(joined):
            return False
        remainder = _INGREDIENT_PLACEHOLDER_RE.sub("", joined)
        remainder = re.sub(r"[\s·•:：()\[\]\-_.,/]+", "", remainder)
        return len(remainder) == 0

    @staticmethod
    def _is_collapsed_accordion_anchor(
        ocr_items: List[Tuple[List[List[float]], str, float]],
        anchor_box: List[List[float]],
        anchor_text: str,
        tile_width: int,
    ) -> bool:
        """
        Walmart/Amazon 등의 접혀 있는 아코디언 헤더(예: 단독 'Ingredients v' 바로 아래에
        내용 없이 곧바로 'Key item features' / 'Specs' 같은 다음 섹션 헤더가 이어지는 경우)를
        감지하여 빈 앵커로 건너뜁니다.
        """
        raw = (anchor_text or "").strip()
        # 같은 줄에 실제 성분 본문이 함께 있으면 접힌 아코디언이 아님 ('Ingredients: Water, Sugar...')
        if not re.fullmatch(
            r"(?:(?:active|inactive|other|all|full)\s+)?[il1]ngredients?(?:\s*list)?\s*[:：v∨^∧>›]?",
            raw,
            re.IGNORECASE,
        ):
            return False

        ax1 = min(pt[0] for pt in anchor_box)
        ax2 = max(pt[0] for pt in anchor_box)
        ay1 = min(pt[1] for pt in anchor_box)
        ay2 = max(pt[1] for pt in anchor_box)
        row_h = max(14.0, ay2 - ay1)
        safe_w = max(tile_width, 1)
        col_x_max = ax1 + max(440.0, 0.27 * safe_w)

        # 같은 행 오른쪽(동일 컬럼 내부)에 실제 성분 값 셀이 있으면 접힌 아코디언이 아님
        for box, text, score in ocr_items:
            if score < 0.45 or not text:
                continue
            bx1 = min(pt[0] for pt in box)
            by1 = min(pt[1] for pt in box)
            by2 = max(pt[1] for pt in box)
            if ax2 - 4.0 <= bx1 <= col_x_max and by1 <= ay2 + row_h * 0.6 and by2 >= ay1 - row_h * 0.6:
                t_clean = text.strip(" v∨^∧>›|:-")
                if len(t_clean) >= 3 and not _BUY_BUTTON_RE.search(t_clean) and not _MAIN_PRICE_RE.search(t_clean):
                    return False

        # 같은 컬럼 바로 아래에서 다음 섹션 헤더(Key item features, Specs, Nutrition facts 등)까지의 줄 확인
        below_same_col: List[Tuple[float, str]] = []
        for box, text, score in ocr_items:
            if score < 0.45 or not text:
                continue
            bx1 = min(pt[0] for pt in box)
            by1 = min(pt[1] for pt in box)
            if by1 <= ay2 + 2.0 or by1 > ay2 + 260.0:
                continue
            if (ax1 - 45.0) <= bx1 <= col_x_max:
                below_same_col.append((by1, text.strip()))

        if not below_same_col:
            return False

        below_same_col.sort(key=lambda t: t[0])
        first_below_norm = re.sub(r"[\s·•:：()\[\]\-_]+", "", below_same_col[0][1])
        # 'Ingredients' 바로 아래 첫 줄이 곧바로 다음 섹션 헤더('Key item features', 'Specs', 'About this item' 등)이면 접힌 상태!
        return bool(_NEXT_TABLE_ROW_HEADER_RE.search(first_below_norm))

    def _collect_table_aware_roi_text(
        self,
        ocr_items: List[Tuple[List[List[float]], str, float]],
        anchor_box: List[List[float]],
        tile_width: int,
        anchor_text: str = "",
    ) -> str:
        """
        [2단·4단 상품정보제공고시 표(Table) 대응 수집기]
        1) 우측 셀이 '컨텐츠 참조'·'상세설명 참조' 등 플레이스홀더뿐이거나 접힌 아코디언 헤더이면
           즉시 빈 문자열을 반환해 아래 배너·특징 문구·Buy Box가 성분으로 섞이는 것을 차단합니다.
        2) HTML `<th>원재료명 및 함량</th>`이 세로 중앙 정렬(`vertical-align: middle`)되어 있을 때
           오른쪽 `<td>`의 첫 줄들이 `anchor_y`보다 최대 `ROI_TOP_PADDING(160px)` 위에 위치하는 문제를 해결합니다.
        3) 2단 표 좌측 헤더뿐 아니라 4단 표 우측 절반 헤더(예: 쿠팡 '필수 표기 정보')에서도
           좌측 열 텍스트 유입을 막고, 다음 행 헤더·표 하단 버튼/배너에서 수집을 정지합니다.
        """
        if self._is_placeholder_table_anchor(ocr_items, anchor_box):
            return ""
        if anchor_text and self._is_collapsed_accordion_anchor(ocr_items, anchor_box, anchor_text, tile_width):
            return ""

        ax1 = min(pt[0] for pt in anchor_box)
        ax2 = max(pt[0] for pt in anchor_box)
        ay1 = min(pt[1] for pt in anchor_box)
        ay2 = max(pt[1] for pt in anchor_box)

        roi_top = ay1 - settings.ROI_TOP_PADDING
        roi_bottom = ay1 + settings.ROI_CROP_HEIGHT
        safe_w = max(tile_width, 1)
        anchor_has_ko = bool(re.search(r"[가-힣]", anchor_text)) if anchor_text else True
        is_left_th = ax2 < 0.46 * safe_w
        # 쿠팡 4단 표의 우측 절반 th (예: x1=51%, 폭이 좁고 오른쪽에 값 셀이 존재)
        is_right_half_th = (not is_left_th) and ((ax2 - ax1) < 0.25 * safe_w) and (ax2 < 0.78 * safe_w)
        # '원재료명'과 오른쪽 본문이 한 줄로 병합된 실물 라벨(예: x1=220..901)도 좌측 컬럼 표로 취급
        is_merged_left_row = (not is_left_th) and (not is_right_half_th) and (ax1 < 0.42 * safe_w)
        is_table_th = is_left_th or is_right_half_th
        # 영문 3단 쇼핑몰 중앙 컬럼 섹션 헤더(예: Walmart 'Ingredients')는 우측 Buy Box 유입 차단
        en_col_x_max = (ax1 + max(440.0, 0.27 * safe_w)) if (not anchor_has_ko and ax1 >= 0.30 * safe_w) else float("inf")

        # 1) 위쪽(ay1 이전)에 다른 행 헤더('제조연월일, 소비기한', '식품유형' 등)가 있으면 roi_top을 그 아래로 제한
        #    -> 쿠팡 4단 표에서 위 행의 소비기한 텍스트가 원재료명으로 새는 현상 원천 차단!
        for box, text, score in ocr_items:
            if score < 0.45:
                continue
            bx1 = min(pt[0] for pt in box)
            by2 = max(pt[1] for pt in box)
            if by2 >= ay1 - 2.0 or by2 < roi_top:
                continue
            if (is_table_th or is_merged_left_row) and abs(bx1 - ax1) <= max(70.0, 0.09 * safe_w):
                norm_t = re.sub(r"[\s·•:：()\[\]]+", "", text)
                if _NEXT_TABLE_ROW_HEADER_RE.search(norm_t):
                    roi_top = max(roi_top, by2 + 4.0)

        # 2) 다음 행(th) 또는 표 종료 버튼/배너 시작 Y좌표 탐지하여 하단 경계(stop_y) 정밀 제한
        stop_y = roi_bottom
        for box, text, score in ocr_items:
            if score < 0.45:
                continue
            bx1 = min(pt[0] for pt in box)
            by1 = min(pt[1] for pt in box)
            if by1 <= ay2 + 6.0 or by1 >= stop_y:
                continue
            if _TABLE_FOOTER_OR_BANNER_STOP_RE.search(text):
                stop_y = min(stop_y, by1 - 4.0)
                continue
            norm_t = re.sub(r"[\s·•:：()\[\]]+", "", text)
            if _NEXT_TABLE_ROW_HEADER_RE.search(norm_t):
                if (is_table_th or is_merged_left_row) and abs(bx1 - ax1) <= max(90.0, 0.12 * safe_w):
                    stop_y = min(stop_y, by1 - 4.0)
                elif re.search(r"경기도|서울특별시|평택시|고객[상사]담|뚜껑에표기|기준치에대한|제품명|수입원", norm_t):
                    stop_y = min(stop_y, by1 - 4.0)

        collected: List[Tuple[float, float, str]] = []
        for box, text, score in ocr_items:
            if score < 0.45:
                continue
            bx1 = min(pt[0] for pt in box)
            by1 = min(pt[1] for pt in box)
            by2 = max(pt[1] for pt in box)

            # 4단 표 우측 절반 앵커일 때 좌측 열(용량/수량 등)이 섞이지 않도록 X 하한 제한
            if is_right_half_th and bx1 < ax1 - 24.0:
                continue
            if bx1 > en_col_x_max:
                continue

            # 앵커보다 위쪽(ay1 이전) 텍스트는 한국어 세로 중앙정렬 표의 우측 셀일 때만 포함
            if by2 < ay1 - 4.0:
                if (not anchor_has_ko) or by1 < roi_top:
                    continue
                if is_table_th and bx1 >= ax2 - 15.0:
                    pass
                elif is_merged_left_row and bx1 >= ax1 + 60.0:
                    pass
                else:
                    continue
            elif by1 > stop_y:
                continue

            if _TABLE_FOOTER_OR_BANNER_STOP_RE.search(text):
                continue
            if _BUY_BUTTON_RE.search(text) or _REVIEW_ANCHOR_RE.search(text) or _MAIN_PRICE_RE.search(text):
                continue

            collected.append((by1, bx1, text))

        collected.sort(key=lambda t: (round(t[0] / 10.0), t[1]))
        return "\n".join(t[2] for t in collected)

    def extract_anchorless_ingredients(
        self,
        ocr_items: List[Tuple[List[List[float]], str, float]],
    ) -> List[str]:
        """
        [앵커리스(Anchor-less) 성분 문단 자동 탐지]
        '원재료명'/'전성분' 제목 셀이 배경색·잘림·오타로 누락된 경우에도,
        화면에 쉼표로 나열된 성분 문단(기초 식품/화장품 원료 2개 이상 포함)이 존재하면
        해당 인접 행 블록을 모아 정제된 성분 리스트를 추출합니다.
        """
        if not ocr_items:
            return []

        rows: List[Dict[str, Any]] = []
        for box, text, score in ocr_items:
            if score < 0.45 or not text or not text.strip():
                continue
            xs = [float(pt[0]) for pt in box]
            ys = [float(pt[1]) for pt in box]
            rows.append(
                {
                    "text": text.strip(),
                    "x1": min(xs),
                    "y1": min(ys),
                    "x2": max(xs),
                    "y2": max(ys),
                    "h": max(1.0, max(ys) - min(ys)),
                }
            )
        if not rows:
            return []

        rows.sort(key=lambda r: (round(r["y1"] / 10.0), r["x1"]))

        def _known_hits(s: str) -> set:
            compact = re.sub(r"\s+", "", s)
            hits = {kw for kw in _ANCHORLESS_KNOWN_INGREDIENTS if kw in compact}
            lower = s.lower()
            for kw_en in _ANCHORLESS_KNOWN_INGREDIENTS_EN:
                if re.search(r"\b" + re.escape(kw_en) + r"\b", lower):
                    hits.add(kw_en)
            return hits

        # 연속된 인접 줄들을 그룹핑해 성분 나열 문단 후보 평가
        best_cleaned: List[str] = []
        best_hits_count = 0

        for i, base in enumerate(rows):
            if _TABLE_FOOTER_OR_BANNER_STOP_RE.search(base["text"]):
                continue
            # 상품명/라벨 헤더('제품명:', '식품유형:')/리뷰/가격 줄은 성분 문단 시작에서 제외
            if (
                _MAIN_PRICE_RE.search(base["text"])
                or _REVIEW_ANCHOR_RE.search(base["text"])
                or _LABEL_NAME_INLINE_RE.match(base["text"])
                or _LABEL_NAME_KEY_ONLY_RE.match(base["text"])
                or re.match(r"^\s*식품의?\s*유형\b", base["text"])
            ):
                continue

            base_hits = _known_hits(base["text"])
            if not base_hits and base["text"].count(",") == 0:
                continue

            block = [base]
            bot_y = base["y2"]
            for j in range(i + 1, min(len(rows), i + 8)):
                nxt = rows[j]
                if _TABLE_FOOTER_OR_BANNER_STOP_RE.search(nxt["text"]):
                    break
                norm_t = re.sub(r"[\s·•:：()\[\]]+", "", nxt["text"])
                if _NEXT_TABLE_ROW_HEADER_RE.search(norm_t):
                    break
                # 세로로 바로 이어지고 가로 위치가 비슷한 같은 문단 줄만 합침
                if 0.0 <= (nxt["y1"] - bot_y) <= max(28.0, base["h"] * 2.2):
                    if abs(nxt["x1"] - base["x1"]) <= 180.0 or (nxt["x1"] <= base["x2"] and nxt["x2"] >= base["x1"]):
                        block.append(nxt)
                        bot_y = max(bot_y, nxt["y2"])

            joined = "\n".join(r["text"] for r in block)
            hits = _known_hits(joined)
            comma_count = joined.count(",") + joined.count("·") + joined.count("•")
            if len(hits) >= 2 and comma_count >= 2:
                cleaned = self.clean_ingredient_text(joined)
                if len(cleaned) >= 3 and len(hits) > best_hits_count:
                    best_hits_count = len(hits)
                    best_cleaned = cleaned

        return best_cleaned

    def _extract_dark_allergy_bars_near_anchor(
        self,
        tile_img: np.ndarray,
        anchor_box: List[List[float]],
    ) -> List[str]:
        """
        한국 식품표시광고법상 '원재료명' 바로 아래에 검정 바탕 + 흰 글씨 바로 강조 표기되는
        알레르기 유발물질 박스('· 알레르기 정보 : 우유, 대두 함유')를 자동 감지해 반전 OCR로 복원합니다.
        """
        import cv2

        h, w = tile_img.shape[:2]
        ay1 = int(min(pt[1] for pt in anchor_box))
        ay2 = int(max(pt[1] for pt in anchor_box))
        ax1 = int(min(pt[0] for pt in anchor_box))

        # 앵커 바로 아래 120px 구간에서 가로로 긴 검정/진회색 띠 탐색
        y_top = max(0, ay1)
        y_bot = min(h, ay2 + 120)
        x_left = max(0, ax1)
        x_right = min(w, int(w * 0.92))
        if y_bot - y_top < 20 or x_right - x_left < 120:
            return []

        band = tile_img[y_top:y_bot, x_left:x_right]
        gray = cv2.cvtColor(band, cv2.COLOR_BGR2GRAY) if band.ndim == 3 else band
        # 어두운 픽셀(< 70) 비율이 25% 이상인 가로 줄 구간 찾기
        dark_rows = (gray < 70).mean(axis=1) > 0.25
        ys = np.where(dark_rows)[0]
        if len(ys) < 14:
            return []

        # 연속된 검정 띠 중 높이가 16~75px인 첫 번째 띠 추출
        splits = np.where(np.diff(ys) > 3)[0]
        groups = np.split(ys, splits + 1)
        target_bar = None
        for grp in groups:
            gh = int(grp[-1] - grp[0] + 1)
            if 16 <= gh <= 75:
                y0 = max(0, int(grp[0]) - 4)
                y1 = min(band.shape[0], int(grp[-1]) + 5)
                sub = gray[y0:y1, :]
                dark_cols = (sub < 70).mean(axis=0) > 0.4
                xs = np.where(dark_cols)[0]
                if len(xs) >= 100:
                    x0 = max(0, int(xs[0]) - 4)
                    x1 = min(band.shape[1], int(xs[-1]) + 5)
                    target_bar = band[y0:y1, x0:x1]
                    break

        if target_bar is None:
            return []

        inv = 255 - (cv2.cvtColor(target_bar, cv2.COLOR_BGR2GRAY) if target_bar.ndim == 3 else target_bar)
        inv_bgr = cv2.cvtColor(inv, cv2.COLOR_GRAY2BGR)
        bar_items = self.run_ocr(inv_bgr)
        if not bar_items:
            return []
        bar_text = " ".join(t for _, t, sc in bar_items if sc >= 0.45 and t)
        if not re.search(r"알[레래리]르기|함유|우유|대두|밀|땅콩|계란|복숭아|호두|아몬드|돼지고기|쇠고기|새우", bar_text):
            return []
        return self.clean_ingredient_text(bar_text)

    def find_all_anchors_and_initial_ingredients(
        self,
        tiles: List[Tuple[int, np.ndarray]],
        precomputed_first_tile: Optional[List[Tuple[List[List[float]], str, float]]] = None,
    ) -> Tuple[List[int], List[str]]:
        """
        [다중 앵커 탐색 + '상세설명 참조' 자동 우회]
        한 화면 안에 상단 요약표('원재료명 | 상세설명 참조')와 실제 하단 성분표가 동시에 있을 때,
        첫 번째 빈 앵커에서 멈추지 않고 프레임 내 모든 앵커 후보를 검사하여 실제 성분을 찾아냅니다.
        """
        anchor_hits: List[Tuple[int, int, List[List[float]], List[Tuple[List[List[float]], str, float]], int, np.ndarray, str]] = []
        all_frame_texts: List[str] = []
        all_tile_ocr_items: List[Tuple[List[List[float]], str, float]] = []
        tile0_items_saved: List[Tuple[List[List[float]], str, float]] = []
        tile0_shape: Tuple[int, int] = (0, 0)

        for idx, (y_offset, tile_img) in enumerate(tiles):
            ocr_items = (
                precomputed_first_tile
                if (idx == 0 and precomputed_first_tile is not None)
                else self.run_ocr(tile_img)
            )
            if idx == 0:
                tile0_items_saved = ocr_items
                tile0_shape = (tile_img.shape[1], tile_img.shape[0])
            for box, t_str, sc in ocr_items:
                if sc >= 0.45 and t_str:
                    all_frame_texts.append(t_str)
                    shifted_box = [[pt[0], pt[1] + y_offset] for pt in box]
                    all_tile_ocr_items.append((shifted_box, t_str, sc))
            tile_w = tile_img.shape[1]
            for box, text, _ in ocr_items:
                prio = self.is_ingredient_anchor(text)
                if prio > 0:
                    min_y_in_tile = min(pt[1] for pt in box)
                    global_anchor_y = int(y_offset + min_y_in_tile)
                    # 중복 타일 오버랩 구간의 동일 앵커 중복 제거
                    if any(abs(global_anchor_y - prev[1]) <= 28 for prev in anchor_hits):
                        continue
                    logger.info(
                        f"[Anchor Found] prio={prio}, 텍스트='{text}', Global Y={global_anchor_y}px"
                    )
                    anchor_hits.append((prio, global_anchor_y, box, ocr_items, tile_w, tile_img, text))

        tls = getattr(self, "_tls", None)
        if tls is not None:
            tls.last_scan_info = {
                "tile0_items": tile0_items_saved,
                "tile0_size": tile0_shape,
                "all_texts": all_frame_texts,
            }

        if not anchor_hits:
            # 앵커('원재료명'/'전성분')가 누락·잘림된 경우에도 본문 성분 나열 문단이 있으면 자동 복구
            anchorless = self.extract_anchorless_ingredients(all_tile_ocr_items)
            if anchorless:
                logger.info(f"[Anchorless Match] 앵커 없이 성분 문단 추출 성공 ({len(anchorless)}건)")
                return [0], anchorless
            return [], []

        # 핵심 성분 앵커(prio=2: 원재료명/전성분/모든성분/알레르기)를 보조 앵커(prio=1: 영양정보)보다 먼저 평가
        anchor_hits.sort(key=lambda h: (-h[0], h[1]))

        # '원재료명 및 함량 | 컨텐츠 참조' 같은 플레이스홀더나 접힌 아코디언 앵커는 2차 ROI 크롭 후보에서도 제외
        non_placeholder_ys: List[int] = []
        for prio, _gy, box, ocr_items, tile_w, tile_img, a_text in anchor_hits:
            if self._is_placeholder_table_anchor(ocr_items, box) or self._is_collapsed_accordion_anchor(
                ocr_items, box, a_text, tile_w
            ):
                logger.info(f"[Anchor Skipped] 플레이스홀더/접힌 아코디언 앵커 우회: Global Y={_gy}px, text='{a_text}'")
                continue
            non_placeholder_ys.append(_gy)
            # 보조 앵커('영양정보', prio=1) 단독으로는 빠른 추출을 확정하지 않고 2차 정밀 ROI에서 원재료명 확인
            if prio < 2:
                continue
            raw_roi_text = self._collect_table_aware_roi_text(ocr_items, box, tile_w, anchor_text=a_text)
            fast_ingredients = self.clean_ingredient_text(raw_roi_text)
            if len(fast_ingredients) >= 2:
                # 바로 아래 검정 바탕 흰 글씨 알레르기 박스('알레르기 정보 : 우유, 대두 함유')가 있으면 병합
                try:
                    bar_allergens = self._extract_dark_allergy_bars_near_anchor(tile_img, box)
                    for al in bar_allergens:
                        if al not in fast_ingredients:
                            fast_ingredients.append(al)
                except Exception:
                    pass
                return [h[1] for h in anchor_hits], fast_ingredients

        return non_placeholder_ys, []

    def find_anchor_and_initial_ingredients(
        self,
        tiles: List[Tuple[int, np.ndarray]],
        anchor_keywords: List[str] = settings.ANCHOR_KEYWORDS,
    ) -> Tuple[Optional[int], List[str]]:
        anchor_ys, fast_ingredients = self.find_all_anchors_and_initial_ingredients(tiles)
        return (anchor_ys[0] if anchor_ys else None), fast_ingredients

    def extract_and_clean_ingredients(self, enhanced_roi: np.ndarray) -> List[str]:
        """
        CLAHE 및 샤프닝 전처리가 완료된 ROI 이미지에서 표 경계를 고려해 텍스트를 추출하고 정제합니다.
        """
        ocr_items = self.run_ocr(enhanced_roi)
        if not ocr_items:
            return []

        tile_w = enhanced_roi.shape[1]
        # ROI 내부에서 핵심 앵커 위치를 다시 잡아 2단 표 경계 필터링 적용
        best_box = None
        best_text = ""
        best_prio = 0
        for box, text, score in ocr_items:
            if score < 0.45:
                continue
            p = self.is_ingredient_anchor(text)
            if p > best_prio:
                best_prio = p
                best_box = box
                best_text = text

        # 2차 정밀 ROI에서도 '원재료명/전성분/알레르기' 핵심 앵커(prio=2)가 확인되지 않으면
        # 앵커리스 성분 문단 매칭(기초 원료 2개 이상 + 쉼표 나열)으로 한 번 더 확인 후, 그래도 없으면 차단
        if best_box is None or best_prio < 2:
            return self.extract_anchorless_ingredients(ocr_items)

        combined_text = self._collect_table_aware_roi_text(ocr_items, best_box, tile_w, anchor_text=best_text)
        return self.clean_ingredient_text(combined_text)

    @staticmethod
    def clean_ingredient_text(raw_text: str) -> List[str]:
        """
        정규표현식(Regex) + 한국어 OCR 오타 보정 기반 성분 텍스트 정제 파이프라인:
        1. '상세설명 참조'·법령 안내문·타 행 헤더 제거
        2. 한국어 소형 폰트 대표 OCR 오타 보정 ('일가루' -> '밀가루', '대두, 일' -> '대두, 밀', '나트름' -> '나트륨' 등)
        3. 괄호 안 알레르기 핵심 원료 보존 및 원산지·퍼센트 수치 제거
        4. 중복 없는 성분 리스트(List[str]) 반환
        """
        if not raw_text or not raw_text.strip():
            return []

        # 0-0. 특수문자 제거 전에 저해상도 깨진 OCR 줄(한자·낱자모·이상 기호 다수 포함)을 줄 단위로 선제 제거
        valid_lines: List[str] = []
        for raw_line in raw_text.splitlines():
            sline = raw_line.strip()
            if not sline:
                continue
            garble_hits = len(_OCR_GARBLE_CHAR_RE.findall(sline))
            # 한자/낱자모/이상 기호가 2개 이상이거나, 표준 한글 밖 깨진 음절('켞','쁀' 등)이 포함되면 깨진 OCR 줄로 폐기
            if (
                garble_hits >= 2
                or (garble_hits >= 1 and len(sline) <= 18)
                or _has_uncommon_garble_hangul(sline)
            ):
                continue
            valid_lines.append(sline)
        if not valid_lines:
            return []

        text = "\n".join(valid_lines)

        # 영문 우세 성분표 여부 판별 (영문 글자 수가 한글 글자 수의 3배 초과면 영문 원문 정제 모드로 처리)
        en_char_cnt = len(re.findall(r"[A-Za-z]", text))
        ko_char_cnt = len(re.findall(r"[가-힣]", text))
        is_english_dominant = en_char_cnt >= 6 and (en_char_cnt > ko_char_cnt * 3)

        # 0. 플레이스홀더('상세설명 참조', '컨텐츠 참조' 등) 및 법령 상투어 선제 제거
        text = _INGREDIENT_PLACEHOLDER_RE.sub(",", text)

        # 1. 앵커 헤더 문구 제거 (한·영 통합, 'lngredients' OCR 오타 포함)
        header_pattern = (
            r"(?:원[재제채체][료로묘]명\s*및\s*함량|원[재제채체][료로묘]\s*및\s*함량|원[재제채체][료로묘]명|원[재제채체][료로묘]|"
            r"원료명\s*및\s*함량|원료\s*및\s*함량|성분명\s*및\s*함량|성분\s*및\s*함량|주원료명|"
            r"영양정보|영양성분|전[성정][분본]|모[든튼]\s*[성정][분본]|성분명|원료명|배합비율|및\s*함량|"
            r"(?:active|inactive|other|all|full)?\s*[il1]ngredients?(?:\s*list)?|"
            r"allergens?(?:\s*information)?|may\s*contain|contains|nutrition\s*facts|supplement\s*facts)\s*[:：]?"
        )
        text = re.sub(header_pattern, ",", text, flags=re.IGNORECASE)

        if is_english_dominant:
            # 영문 산세리프 OCR 대표 오타('OiI' -> 'Oil') 및 한글 1글자 오인식 잡음 제거
            text = re.sub(r"\bOiI\b", "Oil", text)
            text = re.sub(r"[가-힣]", " ", text)
            # 영문 상투 문구 및 배합 보조 문장 제거
            text = re.sub(
                r"\b(?:to\s+prevent\s+separation|less\s+than\s+\d+(?:\.\d+)?%?\s+of|contains\s+\d+(?:\.\d+)?%?\s+or\s+less\s+of|"
                r"distributed\s+by\b.*|manufactured\s+(?:by|for)\b.*|product\s+of\s+[a-z\s]+|made\s+in\s+[a-z\s]+|"
                r"to\s+preserve\s+freshness|for\s+color|as\s+a\s+preservative)\b",
                ",",
                text,
                flags=re.IGNORECASE,
            )
            text = re.sub(r"\b(?:and/or|and)\b", ",", text, flags=re.IGNORECASE)

        # 1-1. 한국어 OCR 닫는 괄호 오타 '), ' -> '기 ' 보정 및 대표 원료 오인식 복원
        text = re.sub(r"\(([^(),]{1,25}?)기(?=\s|,|$)", r"(\1),", text)
        text = re.sub(r"([가-힣]{2,10}(?:산|우유|대두|밀|계란|땅콩))기(?=\s|,|$)", r"(\1),", text)
        text = text.replace("일가루", "밀가루").replace("우리일", "우리밀").replace("통일가루", "통밀가루")
        text = text.replace("나트름", "나트륨").replace("칼름", "칼륨").replace("칼숨", "칼슘")
        text = text.replace("마틀", "마늘").replace("도H지고기", "돼지고기")

        # 2. 괄호 안을 지우지 않고 쉼표로 펼쳐 '(밀:미국산)'·'(우유, 대두)'·'(cottonseed, soybean)' 내부 알레르기 원료 보존 (#62)
        text = re.sub(r"[()\[\]{}]", ",", text)

        # 3. 함량 퍼센트·중량 수치 제거 ('%'는 비단어 문자이므로 \b를 뒤에 붙이지 않음!)
        text = re.sub(r"\d+(?:\.\d+)?\s*(?:%|(?:kcal|mg|mcg|iu|oz|fl\s*oz|lb|g|kg|ml|l)\b)", "", text, flags=re.IGNORECASE)

        # 4. L•글루탐산나트륨 -> L-글루탐산나트륨 선제 복원 후 구분자 통일
        text = re.sub(r"([A-Za-z])\s*[•·]\s*(?=[가-힣])", r"\1-", text)
        text = re.sub(r"[\n\r•·;:/|]+", ",", text)
        text = re.sub(r"\.(?=\s|$)", ",", text)
        text = re.sub(r"(?<=[가-힣])\s+(?=[A-Za-z]\s*[-•])", ",", text)

        # 5. 특수문자 정리
        text = re.sub(r"[^가-힣a-zA-Z0-9,\-\s]", " ", text)

        stopwords = {
            "함유", "포함", "함량", "원재료", "원재료명", "전성분", "모든성분", "외", "기타", "기준", "일일영양성분", "영양성분",
            "기준치에대한비율", "총내용량", "내용량", "용량", "중량", "수량", "포장단위",
            "나트륨", "탄수화물", "당류", "식이섬유", "지방", "트랜스지방", "포화지방", "콜레스테롤", "단백질", "열량",
            "미국산", "호주산", "국내산", "국산", "중국산", "독일산", "말레이시아산", "인도네시아산", "베트남산", "태국산",
            "캐나다산", "브라질산", "스페인산", "이탈리아산", "프랑스산", "칠레산", "페루산", "아르헨티나산", "러시아산", "노르웨이산",
            "외국산", "수입산", "별도표기", "상세참조", "상세설명참조", "상품상세참조", "컨텐츠참조", "콘텐츠참조", "컨텐즈참조",
            "원산지", "제조원", "유통전문판매원", "수입판매원",
            "생산자및소재지", "소비자상담", "품목보고번호", "소비기한", "유통기한", "보관방법", "주식회사", "정품", "공식수입", "공식수업",
        }
        en_stopwords = {
            "and", "or", "the", "of", "for", "with", "from", "in", "to", "as", "by", "on", "at",
            "less", "than", "more", "each", "made", "contains", "contain", "may", "free", "none",
            "ingredients", "ingredient", "allergens", "allergen", "warnings", "warning", "directions",
            "calories", "total fat", "saturated fat", "trans fat", "cholesterol", "sodium",
            "total carbohydrate", "dietary fiber", "total sugars", "added sugars", "protein",
            "daily value", "serving size", "servings per container", "amount per serving",
            "percent daily values", "see label", "see package", "add to cart", "buy now",
            "free shipping", "in stock", "sponsored", "best", "new", "usa", "product of usa",
        }

        cleaned_ingredients: List[str] = []
        seen = set()

        for token in text.split(","):
            # 한자/낱자모/특수기호 과다 깨짐 토큰 사전 차단 (극소형 저해상도 라벨 OCR 깨짐 방어)
            if re.search(r"[\u4e00-\u9fff\u3131-\u3163]", token):
                continue

            item = re.sub(r"\s+", " ", token).strip(" -_.")
            item = re.sub(r"(?<=[가-힣])\s+(?=[가-힣])", "", item)
            if not item:
                continue

            # Windows OCR이 단독 알레르기 원료 '밀'을 '일'로 오인식한 토큰('대두, 일, 돼지고기') 정확히 복원
            if item == "일":
                item = "밀"

            if item.isdigit() or (len(item) < 2 and item not in ALLERGEN_SINGLE_CHARS):
                continue

            if len(item) > 80:
                # 80자를 넘는 장문 일반 문단은 성분명이 아님 (교차오염 알레르기 안내문 30~70자는 보존)
                continue

            if (
                _NEXT_TABLE_ROW_HEADER_RE.search(item)
                or _INGREDIENT_PLACEHOLDER_RE.search(item)
                or _INGREDIENT_UI_NOISE_RE.search(item)
            ):
                continue

            if is_english_dominant:
                item_lower = item.lower()
                if item_lower in en_stopwords:
                    continue
                # 영문 성분 모드에서는 2글자 이하 무의미 단어 제외하되, 3글자 이상 영문 성분(salt, milk, soy, egg, tea, oat 등) 보존
                if len(item_lower) < 3:
                    continue
                if re.search(
                    r"\b(?:calories|daily\s+value|serving\s+size|total\s+fat|trans\s+fat|saturated\s+fat|distributed|manufactured|"
                    r"you\s*save|yousave|price\s+when\s+purchased|free\s+\d+|returns?|key\s+item|how\s+you|delivery\s+savings|"
                    r"try\s+\d+\s+days|out\s+of\s+stock|as\s+soon\s+as|view\s+all|pickup\s+from|ask\s*me|shopping\s+assistant|"
                    r"sign\s+in|best\s*sel[lt]er|your|yours|i\s+want|i\s+can|[il1]t\s+(?:tastes|has|is|can)|"
                    r"is\s+a|are\s+a|source\s+of|tastes?\s+delicious|great\s+diversity|cooking\s+methods?|recipes?\s+around|the\s+world)\b",
                    item_lower,
                ):
                    continue
                if item_lower not in seen:
                    seen.add(item_lower)
                    cleaned_ingredients.append(item)
                continue

            # 한글 단어 사이에 무작위 숫자나 영문이 비정상적으로 섞인 깨짐 토큰('년4 수있습니다', '39이4', '보F', '월드Et', 'NG000 썸산하고') 제외
            # (단, 'L-글루탐산나트륨', 'DL-사과산', '비타민B12', '오메가3', '5-리보뉴클레오티드' 같은 정상 성분은 보존)
            if not re.match(r"^(?:[A-Z]{1,2}-|5-|비타민|오메가|칼슘|유산균)", item):
                if _OCR_GARBLE_TOKEN_RE.search(item):
                    continue
            if re.search(r"\b\d{2,}\s*[가-힣]{1,2}$", item) and not re.search(r"비타민|오메가|칼슘", item):
                continue
            # 한국어 페이지에서 순수 영문 짧은 깨짐 토큰('lilf', 'SCL', '대상' 단독 법인명 등) 제외
            if re.fullmatch(r"[A-Za-z]{2,5}", item):
                continue
            if item in ("대상", "농심", "오뚜기", "삼양", "롯데", "해태", "크라운", "빙그레", "매일", "남양", "동원", "청정원", "비비고", "풀무원"):
                continue

            if item in stopwords or (item.endswith("산") and len(item) <= 4 and item not in ACID_INGREDIENTS):
                continue

            if "소비자" in item or "전화번호" in item or "교환" in item or "보상" in item:
                continue

            item = re.sub(r"[알그얼][레래리]르기\s*(?:유발\s*(?:물질|성분)|정보|표시)?|유발\s*(?:물질|성분)", "", item).strip(" -_.")
            if item == "일":
                item = "밀"
            elif item == "일함유":
                item = "밀함유"
            if not item or (len(item) < 2 and item not in ALLERGEN_SINGLE_CHARS):
                continue
            if item in stopwords:
                continue

            # 함량 퍼센트 '%'가 누락되어 뒤에 숫자 2자리가 붙은 OCR 오인식 보정 ('탈지분유81' -> '탈지분유')
            if not re.search(r"비타민|오메가|칼슘|유산균", item):
                item = re.sub(r"(?<=[가-힣])\d{2}$", "", item).strip()
            if not item or (len(item) < 2 and item not in ALLERGEN_SINGLE_CHARS):
                continue

            # PaddleOCR(korean)은 쉼표(',')가 없어 검정 알레르기 바 '우유, 대두 함유'가 '우유대두함유'로 붙는다.
            # 법정 알레르기 원료명 조합 + '함유' 형태면 개별 알레르기 원료로 정확히 분리한다.
            if item.endswith("함유") and len(item) >= 4:
                body = item[:-2]
                legal_allergens = (
                    "돼지고기", "닭고기", "쇠고기", "소고기", "복숭아", "토마토", "오징어", "고등어", "아황산류", "조개류",
                    "우유", "대두", "땅콩", "계란", "난류", "메밀", "호두", "새우", "아몬드", "밀", "게", "잣",
                )
                split_parts: List[str] = []
                pos = 0
                while pos < len(body):
                    matched_al = None
                    for al in legal_allergens:
                        if body.startswith(al, pos):
                            matched_al = al
                            break
                    if matched_al:
                        split_parts.append(matched_al)
                        pos += len(matched_al)
                    else:
                        split_parts = []
                        break
                if len(split_parts) >= 2:
                    for al in split_parts:
                        if al not in seen:
                            seen.add(al)
                            cleaned_ingredients.append(al)
                    continue

            if item not in seen:
                seen.add(item)
                cleaned_ingredients.append(item)

        return cleaned_ingredients


def get_ocr_engine() -> OCRSingletonEngine:
    return OCRSingletonEngine()
