"""영문 쇼핑몰(Amazon/iHerb 등) 및 영문 성분표(식품/화장품 INCI)·외화 가격(USD/EUR/GBP/JPY) 통합 테스트."""
import numpy as np
import pytest

from app.vision.ocr_engine import OCRSingletonEngine, classify_product_category


def _box(x1: float, y1: float, x2: float, y2: float):
    return [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]


def _make_bare_engine() -> OCRSingletonEngine:
    eng = object.__new__(OCRSingletonEngine)
    eng._use_windows_native_ocr = False
    return eng


@pytest.mark.parametrize(
    "raw,expected_price,expected_currency",
    [
        ("$12.99", 12.99, "USD"),
        ("$12 99", 12.99, "USD"),  # Amazon superscript cents OCR split
        ("US $1,299.00", 1299.0, "USD"),
        ("$12.99 ($0.45 / Ounce)", 12.99, "USD"),
        ("-39% $1699 99 $4.63/fluid ounce", 16.99, "USD"),
        ("$45.99 ($5.91/fluid ounce)", 45.99, "USD"),
        ("USD 24.50", 24.5, "USD"),
        ("€14.50", 14.5, "EUR"),
        ("£9.99", 9.99, "GBP"),
        ("¥1,980", 1980, "JPY"),
        ("31,900원", 31900, "KRW"),
        ("₩ 139,000", 139000, "KRW"),
        ("-8% KRW49,203", 49203, "KRW"),
        ("KRW 49,203", 49203, "KRW"),
        ("-60/0KRW15 017", 15017, "KRW"),
        ("KRW23.371", 23371, "KRW"),
        ("KRW15|017", 15017, "KRW"),
        ("KRW40,186.60", 40186.6, "KRW"),
        ("Free Delivery", None, None),
    ],
)
def test_parse_price_and_currency_multilingual(raw, expected_price, expected_currency):
    price, currency = OCRSingletonEngine._parse_price_and_currency(raw)
    assert price == expected_price
    assert currency == expected_currency


def test_amazon_english_food_product_metadata():
    engine = _make_bare_engine()
    W, H = 1920, 1080
    ocr_items = [
        (_box(80, 30, 240, 70), "amazon", 0.98),
        (_box(120, 130, 620, 155), "Grocery & Gourmet Food > Pantry Staples > Peanut Butter", 0.95),
        (_box(780, 175, 1020, 198), "Visit the SKIPPY Store", 0.96),
        (_box(780, 210, 1460, 250), "SKIPPY Super Chunk Peanut Butter, 16.3 Ounce Jar (Pack of 2)", 0.98),
        (_box(780, 270, 1080, 296), "4.8 out of 5 stars 63,967 ratings", 0.96),
        (_box(780, 320, 960, 345), "List Price: $18.99", 0.95),
        (_box(780, 360, 980, 405), "$12.99 ($0.40 / Ounce)", 0.98),
        (_box(780, 430, 1040, 458), "FREE delivery Tomorrow", 0.96),
        (_box(780, 490, 1020, 535), "Add to Cart", 0.98),
        (_box(780, 550, 1020, 595), "Buy Now", 0.98),
    ]
    title, cat, breadcrumbs, price, currency = engine.extract_product_metadata_with_currency(ocr_items, W, H)
    assert "SKIPPY Super Chunk Peanut Butter" in (title or "")
    assert cat == "food"
    assert price == 12.99
    assert currency == "USD"
    assert len(breadcrumbs) == 1


@pytest.mark.parametrize(
    "title,expected",
    [
        ("SKIPPY Super Chunk Peanut Butter 16.3 oz", "food"),
        ("CeraVe Moisturizing Cream Daily Face and Body Moisturizer 16 oz", "general_product"),
        ("Apple 2024 MacBook Air 15-inch Laptop with M3 chip", "general_product"),
        ("Nike Air Force 1 Low Men's Sneakers White", "general_product"),
        ("De'Longhi Espresso Machine Coffee Maker", "general_product"),
    ],
)
def test_english_category_classification(title, expected):
    assert classify_product_category(title) == expected


def test_english_food_and_cosmetic_ingredient_cleaning():
    food_raw = (
        "INGREDIENTS: ROASTED PEANUTS, SUGAR, HYDROGENATED VEGETABLE OIL "
        "(COTTONSEED, SOYBEAN AND RAPESEED OIL) TO PREVENT SEPARATION, SALT.\n"
        "ALLERGENS: PEANUTS\n"
        "Distributed by Hormel Foods Corporation"
    )
    food_ings = OCRSingletonEngine.clean_ingredient_text(food_raw)
    lowers = [x.lower() for x in food_ings]
    for expected in ("roasted peanuts", "sugar", "hydrogenated vegetable oil", "cottonseed", "soybean", "rapeseed oil", "salt", "peanuts"):
        assert expected in lowers
    assert not any("hormel" in x or "distributed" in x for x in lowers)

    cos_raw = (
        "Ingredients: Aqua / Water, Glycerin, Cetearyl Alcohol, Niacinamide, "
        "Ceramide NP, Hyaluronic Acid, Dimethicone, Tocopherol.\n"
        "Directions: Apply liberally as often as needed."
    )
    cos_items = [
        (_box(60, 80, 760, 110), "Ingredients: Aqua / Water, Glycerin, Cetearyl Alcohol, Niacinamide,", 0.97),
        (_box(60, 118, 680, 148), "Ceramide NP, Hyaluronic Acid, Dimethicone, Tocopherol.", 0.97),
        (_box(60, 175, 520, 205), "Directions: Apply liberally as often as needed.", 0.96),
    ]
    fake_tile = np.zeros((300, 820, 3), dtype=np.uint8)
    anchor_ys, cos_ings = _make_bare_engine().find_all_anchors_and_initial_ingredients(
        [(0, fake_tile)], precomputed_first_tile=cos_items
    )
    assert len(anchor_ys) == 1
    cos_lowers = [x.lower() for x in cos_ings]
    for expected in ("aqua", "water", "glycerin", "cetearyl alcohol", "niacinamide", "ceramide np", "hyaluronic acid", "dimethicone", "tocopherol"):
        assert expected in cos_lowers
    assert not any("apply" in x or "directions" in x for x in cos_lowers)


def test_english_anchorless_ingredients_recovery():
    engine = _make_bare_engine()
    ocr_items = [
        (_box(60, 80, 740, 110), "Roasted Peanuts, Sugar, Palm Oil, Soy Lecithin, Sea Salt", 0.96),
        (_box(60, 150, 480, 180), "Storage: Keep in a cool dry place", 0.95),
    ]
    fake_tile = np.zeros((260, 800, 3), dtype=np.uint8)
    anchor_ys, ings = engine.find_all_anchors_and_initial_ingredients(
        [(0, fake_tile)], precomputed_first_tile=ocr_items
    )
    assert anchor_ys == [0]
    lowers = [x.lower() for x in ings]
    assert "roasted peanuts" in lowers and "sugar" in lowers and "sea salt" in lowers


def test_ebay_korean_localized_skips_seller_feedback_and_approx_krw():
    """eBay 한국어 UI: 판매자 긍정적 피드백/깨진 한자·약 KRW 환산가·정가·쿠폰가를 건너뛰고 상품명과 US $29.99를 추출."""
    engine = _make_bare_engine()
    W, H = 1904, 907
    ocr_items = [
        (_box(160, 126, 590, 150), "6 EXTRA 15% OFF $65+ •", 0.95),
        (_box(1176, 174, 1407, 196), "Crocs 성인 딜런 클로그-", 0.95),
        (_box(1409, 182, 1485, 195), "원래 제목 표시", 0.95),
        (_box(1176, 210, 1449, 225), "Official Crocs eBay Store - Free Returns", 0.95),
        (_box(1236, 283, 1438, 297), "99.8% 금잠4적 • 판매자의 다른 수,醬", 0.95),
        (_box(1178, 347, 1292, 371), "US $29.99", 0.95),
        (_box(1177, 380, 1291, 394), "약 KRW40,186.60", 0.95),
        (_box(1177, 399, 1361, 415), "정가 US $54.99 (45% 할인)", 0.95),
        (_box(1176, 428, 1442, 443), "쿠폰 코드 적용 시 ₩34,158.61 가격 상세 정보", 0.95),
        (_box(1233, 753, 1462, 768), "Ends Jan 04 • 최대 KRW670,000.00", 0.95),
        (_box(1429, 820, 1491, 836), "즉시 구매", 0.95),
        (_box(1407, 880, 1513, 894), "장바구니에 추가", 0.95),
    ]
    title, cat, _bcs, price, currency = engine.extract_product_metadata_with_currency(ocr_items, W, H)
    assert title == "Crocs 성인 딜런 클로그"
    assert price == 29.99
    assert currency == "USD"
    assert cat == "general_product"


def test_amazon_3col_korean_krw_ignores_gift_card_and_right_buybox():
    """아마존 3단 데스크톱(한국어/KRW): 중앙 3줄 상품명과 -8% KRW49,203을 추출하고 $10 기프트카드·우측 배송/반품 박스를 배제."""
    engine = _make_bare_engine()
    W, H = 1909, 892
    ocr_items = [
        (_box(844, 271, 1398, 296), "디지털 각도 디스플레이가 있는 3라인 레이저 레벨, 360。", 0.95),
        (_box(844, 303, 1410, 328), "회전 베이스가 있는 그린 크로스 라인 레이저 레벨 도구, 원", 0.95),
        (_box(844, 335, 1329, 360), "버튼 제로, 타일 설치, 벽걸이, 목공 및 주택 개선용", 0.95),
        (_box(843, 366, 985, 380), "DikTalk 스토어 방문하기", 0.95),
        (_box(842, 391, 961, 403), "4.6 (10)", 0.95),
        (_box(866, 414, 993, 428), "3 지속가능성 속성", 0.95),
        (_box(843, 461, 1010, 486), "-8% KRW49,203", 0.95),
        (_box(843, 494, 960, 506), "정가: KRW53,193", 0.95),
        (_box(842, 530, 1404, 546), "You're invited to apply for Amazon Store Card. Get a $10 Amazon Gift Card on approval.", 0.95),
        (_box(843, 602, 1220, 617), "대한민국 배송에 수입 요금이 없으며 KRW 11,772 배송 상세 내용", 0.95),
        # 우측 Buy Box (x1 >= 0.76*W)
        (_box(1460, 281, 1556, 295), "프라임 멤버 가격", 0.95),
        (_box(1460, 309, 1574, 334), "KRW49,203", 0.95),
        (_box(1528, 405, 1595, 419), "프라임 가입", 0.95),
        (_box(1465, 495, 1542, 507), "배송 Amazon", 0.95),
        (_box(1465, 519, 1538, 530), "판매 DikTalk", 0.95),
        (_box(1465, 535, 1659, 547), "반품 2027년 1월 31일까지 반품 가능", 0.95),
        (_box(1460, 634, 1485, 648), "정가", 0.95),
        (_box(1460, 660, 1551, 679), "KRW54,523", 0.95),
        (_box(1460, 726, 1569, 741), "KRW 65,178 이상", 0.95),
    ]
    title, cat, _bcs, price, currency = engine.extract_product_metadata_with_currency(ocr_items, W, H)
    assert "3라인 레이저 레벨" in (title or "")
    assert "360°" in (title or "")
    assert "주택 개선용" in (title or "")
    assert price == 49203
    assert currency == "KRW"
    assert cat == "general_product"

    # 리뷰 행이 전혀 없는 경우에도 중앙 컬럼 제목과 KRW 49,203을 동일하게 추출해야 함
    no_review_items = [item for item in ocr_items if item[1] != "4.6 (10)"]
    title2, cat2, _bcs2, price2, currency2 = engine.extract_product_metadata_with_currency(no_review_items, W, H)
    assert "3라인 레이저 레벨" in (title2 or "")
    assert price2 == 49203
    assert currency2 == "KRW"
    assert cat2 == "general_product"


def test_amazon_books_3col_right_only_price_and_ocr_split_krw():
    """아마존 도서 3단 레이아웃: 중앙 컬럼에 제목+별점만 있고 우측(x=67%) Buy Box에 '-60/0KRW15 017'이 있는 경우."""
    engine = _make_bare_engine()
    W, H = 1905, 801
    ocr_items = [
        (_box(563, 148, 1156, 172), "Would You Rather Book For Kids - 300+ Hilarious, Silly,", 0.95),
        (_box(564, 180, 1153, 204), "and Challenging Questions To Make You Laugh (Funny", 0.95),
        (_box(563, 212, 913, 235), "Jokes and Activities - Ages 7-13)", 0.95),
        (_box(564, 241, 824, 256), "기준 Stephen J. Ellis (저자) 형식: 단행본", 0.95),
        (_box(563, 270, 699, 282), "4.7 ***** (3,916)", 0.95),
        (_box(1276, 160, 1314, 174), "양장본", 0.95),
        (_box(1276, 188, 1338, 199), "KRW23.371", 0.95),
        (_box(1404, 160, 1442, 174), "단행본", 0.95),
        (_box(1404, 188, 1468, 198), "KRW15|017", 0.95),
        (_box(1270, 216, 1532, 231), "기타 사용됨 및 신규의 최저 가격: KRW 6,199", 0.95),
        (_box(1273, 259, 1328, 273), "새로 구매", 0.95),
        (_box(1273, 294, 1438, 315), "-60/0KRW15 017", 0.95),
        (_box(1423, 606, 1516, 619), "장바구니에 추가", 0.95),
        (_box(1442, 646, 1496, 660), "지금 구매", 0.95),
    ]
    title, cat, _bcs, price, currency = engine.extract_product_metadata_with_currency(ocr_items, W, H)
    assert "Would You Rather Book For Kids" in (title or "")
    assert "Ages 7-13)" in (title or "")
    assert price == 15017
    assert currency == "KRW"
    assert cat == "general_product"


def test_walmart_collapsed_ingredients_accordion_returns_no_ingredients_and_correct_title():
    """Walmart: 접혀 있는 'Ingredients v' 아코디언 아래 'Key item features' 및 우측 Buy Box가 원재료로 오인식되지 않아야 함."""
    engine = _make_bare_engine()
    W, H = 1905, 905
    ocr_items = [
        (_box(872, 233, 1165, 246), "10K+ bought since yesterday, try a subscription", 0.95),
        (_box(1190, 233, 1256, 244), "Best seller", 0.95),
        (_box(863, 290, 1167, 305), "Fresh Whole Russet Potatoes , 5 lb Bag", 0.95),
        (_box(863, 316, 1055, 328), "** ** (4.5) | 206.4K ratings", 0.95),
        (_box(863, 368, 946, 383), "Ingredients", 0.95),
        (_box(881, 438, 1004, 453), "Key item features", 0.95),
        (_box(904, 478, 1303, 493), "Potatoes are a good source of carbohydrates, proteins and", 0.95),
        (_box(904, 502, 971, 514), "vitamin C.", 0.95),
        (_box(904, 526, 1093, 538), "It tastes delicious in a mash.", 0.95),
        (_box(880, 664, 921, 678), "Specs", 0.95),
        (_box(1393, 252, 1646, 276), "Now $1.50 $3.76 30.0 ¢/lb", 0.95),
        (_box(1395, 290, 1495, 305), "You save $2.26", 0.95),
        (_box(1391, 314, 1558, 328), "Price when purchased online", 0.95),
        (_box(1411, 337, 1537, 351), "Free 90-day returns", 0.95),
        (_box(1526, 375, 1605, 386), "Add to cart", 0.95),
        (_box(1392, 437, 1561, 452), "How you'll get this item:", 0.95),
        (_box(1483, 715, 1688, 740), "Ask me anything", 0.95),
    ]
    title, cat, _bcs, price, currency = engine.extract_product_metadata_with_currency(ocr_items, W, H)
    assert title == "Fresh Whole Russet Potatoes, 5 lb Bag"
    assert cat == "food"
    assert price == 1.5
    assert currency == "USD"

    # PaddleOCR이 '30.0 ¢/lb'를 '30.0 /lb', '30.0 e/lb', '30.0 t/lb', '30.0c/lb' 등 다양하게 읽어도 메인 가격($1.50) 유지
    for unit_variant in ("30.0 /lb", "30.0 e/lb", "30.0 t/lb", "30.0c/lb", "30.0 ¢ / lb"):
        variant_items = [
            (box, (f"Now $1.50 $3.76 {unit_variant}" if text.startswith("Now $1.50") else text), sc)
            for box, text, sc in ocr_items
        ]
        _t, _c, _b, p_var, cur_var = engine.extract_product_metadata_with_currency(variant_items, W, H)
        assert p_var == 1.5 and cur_var == "USD", f"Failed for unit variant: {unit_variant}"

    fake_tile = np.zeros((H, W, 3), dtype=np.uint8)
    anchor_ys, ings = engine.find_all_anchors_and_initial_ingredients(
        [(0, fake_tile)], precomputed_first_tile=ocr_items
    )
    assert anchor_ys == []
    assert ings == []


def test_walmart_buybox_large_price_beats_small_center_variant_cards():
    """Walmart: 중앙 컬럼의 작은 옵션 카드($7.28 / $17.54)보다 우측 Buy Box 대형 대표 가격($7.28)을 우선 선택."""
    engine = _make_bare_engine()
    W, H = 1905, 905
    ocr_items = [
        (_box(863, 260, 945, 274), "Spring Valley.", 0.95),
        (_box(863, 286, 1300, 306), "Spring Valley Extra Strength Hair Skin & Nails Collagen", 0.98),
        (_box(863, 314, 1230, 334), "Support Softgels, 5,000 mcg Biotin, 120 Count", 0.98),
        (_box(863, 344, 1060, 358), "(4.6) 9,837 ratings", 0.96),
        (_box(863, 398, 960, 412), "Total Count: 120", 0.95),
        # 중앙 컬럼의 작은 옵션 카드 가격 (h=12)
        (_box(880, 448, 922, 460), "$7.28", 0.95),
        (_box(964, 448, 1012, 460), "$17.54", 0.95),
        # 우측 Buy Box의 대형 대표 판매가 (h=28) + Add to cart
        (_box(1392, 250, 1468, 278), "$7.28", 0.99),
        (_box(1474, 260, 1550, 274), "6.1 ¢/count", 0.95),
        (_box(1524, 340, 1608, 360), "Add to cart", 0.99),
    ]
    title, cat, _bcs, price, currency = engine.extract_product_metadata_with_currency(ocr_items, W, H)
    assert title is not None
    assert not title.startswith("Spring Valley. Spring Valley")
    assert "Spring Valley Extra Strength Hair Skin & Nails" in title
    assert price == 7.28
    assert currency == "USD"
    assert cat == "food"


def test_amazon_superscript_price_fluid_ounce_and_sponsored_ad_exclusion():
    """아마존: 위첨자 가격('$1699 99 $4.63/fluid ounce')을 16.99로 복원하고 하단 스폰서 광고('Pyunkang Yul')를 차단."""
    engine = _make_bare_engine()
    W, H = 1179, 890
    ocr_items = [
        (_box(429, 212, 908, 232), "haruharu wonder Best Glow Trial Kit, Skin care Starter Set, Travel", 0.98),
        (_box(430, 235, 460, 252), "Size", 0.98),
        (_box(430, 256, 897, 273), "Daily Routine, Double Cleansing & Hydration, Mini Size, Hydrated, Glowing, Toner,", 0.98),
        (_box(430, 274, 663, 291), "Barrier Essence, Vegan, Korean Skin Care", 0.98),
        (_box(430, 292, 585, 308), "Visit the HARUHARU Store", 0.98),
        (_box(432, 312, 548, 327), "4.4***279", 0.95),
        (_box(434, 398, 490, 420), "-39%", 0.98),
        (_box(488, 398, 537, 421), "$1699", 0.98),
        (_box(528, 398, 650, 418), "99 $4.63/fluid ounce", 0.97),
        (_box(430, 426, 528, 441), "List Price:$28.00", 0.97),
        (_box(430, 461, 924, 476), "Get $10 off instantly: Pay $6.99 $16.99 upon approval for the Amazon Store Card.", 0.97),
        (_box(450, 729, 693, 744), "Report an issue with this product or seller", 0.97),
        (_box(592, 767, 872, 782), "Pyunkang Yul PKY Radiance Skincare Gift Set for", 0.97),
        (_box(591, 782, 873, 802), "Flawless and Radiant Skin with Deep Hydration...", 0.97),
        (_box(729, 812, 867, 827), "$45.99 ($5.91/fluid ounce)", 0.97),
        (_box(1024, 565, 1092, 580), "Add to cart", 0.98),
    ]
    title, cat, _bcs, price, currency = engine.extract_product_metadata_with_currency(ocr_items, W, H)
    assert title is not None
    assert "haruharu wonder Best Glow Trial Kit" in title
    assert "Pyunkang Yul" not in title
    assert price == 16.99
    assert currency == "USD"
    assert cat == "general_product"
