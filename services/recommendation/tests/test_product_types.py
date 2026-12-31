import pytest

from services.recommendation.contracts import UserProfile
from services.recommendation.pipeline import Recommender
from services.recommendation.product_types import ACCESSORY, product_same_kind, product_type
from services.recommendation.tests.test_food_types import Fake, food


@pytest.mark.parametrize("name,kind", [  # 실제 수집된 상품명
    ("삼성전자 NT200B5C i5 4G SSD128G Win10삼성전자", "노트북·PC"),      # '노트북' 없이 사양으로
    ("[최종 259만]삼성 갤럭시북5 프로360 NT960QHA-K51A 루나 울트라5 16GB/512GB", "노트북"),
    ("2023 14Z90R-GR50K 인텔 i5-1340P/WIN11/14인치", "노트북·PC"),
    ("ASUS TUF A14 경량 게이밍 노트북", "노트북"),
    ("CHUWI CoreBook X Gaming Laptop AMD Ryzen 5", "노트북"),
    ("GIGABYTE - GAMING A16 Gaming Laptop - 165Hz RTX 5050", "노트북"),   # RTX 있어도 laptop 이면 노트북
    ("2.4GHz Wireless Optical Mouse Mice & USB Receiver for PC Laptop", "마우스"),   # for Laptop 마우스는 노트북 아님
    ("TBZ NT950XEW-A51A WIN10 노트북 키스킨(지문막힘) WFMTLVV", ACCESSORY),  # 노트북보다 액세서리가 먼저
    ("썬더볼트5 USB4 80Gbps M.2 SSD 외장하드 케이스 SC110", ACCESSORY),
    ("삼성전자 외장하드 Y3 1TB + 파우치 증정 HX-MK10Y", "저장장치"),        # 파우치 '증정'은 덤
    ("Bose QuietComfort 15 노이즈 캔슬링 헤드폰 케이스 포함", "헤드폰"),   # 케이스 '포함'은 덤, 본품은 헤드폰
    ("Apple AirPods Pro 2 USB-C", "이어폰"),
    ("삼성 갤럭시 버즈3 프로 블루투스 이어폰", "이어폰"),
    ("Sony WH-1000XM5 Wireless Noise Canceling Headphones Black", "헤드폰"),
    ("JBL Flip 6 Portable Bluetooth Speaker", "스피커"),
    ("에어팟 프로 2세대 실리콘 케이스", ACCESSORY),
    ("너의 모든 것을 사랑해 (리커버 에디션)", None),
    ("갤럭시 S22 울트라 S22U 버건디 SM-S908N", "스마트폰"),
    ("델 DELL 27인치 QHD P2720D 민트급 IPS 모니터", "모니터"),
    ("2.4GHz USB Wireless Optical Mouse Mice for Apple MacBook Laptop", "마우스"),   # 맥북 아님
    ("[로지텍코리아 정품]무선 게이밍 마우스 G304 LIGHTSPEED", "마우스"),
    ("AULA F99 Wireless Mechanical RGB Keyboard", "키보드"),
    ("RGB PC Gaming Keyboard Mouse & Headset Set LED", "키보드·마우스"),   # 세트는 양쪽 검색에
    ("로지텍 MX 키보드 커버", ACCESSORY),
    ("Anker 547 USB-C Hub (7-in-1) for MacBook", ACCESSORY),
    ("Tomtoc 360 Protective Sleeve for MacBook Air 13", ACCESSORY),
    ("게이밍 마우스 패드 대형", ACCESSORY),
    ("Apple MacBook Air 13-inch M4 16GB 256GB Midnight", "노트북"),
    ("GIGABYTE GeForce RTX 4060 WINDFORCE OC 8GB", "그래픽카드"),
    ("Sapphire PULSE AMD Radeon RX 9070 XT 16GB", "그래픽카드"),
    ("Lenovo LOQ-E 15.6\" Ryzen 7 7735HS 16GB DDR5 512GB RTX 3050", "노트북·PC"),   # RTX 있어도 사양으로 노트북·PC
    ("MSI Mag Codex R2 게이밍 PC i5/16G/500GB/RTX5060", "데스크탑·PC"),   # 이름에 PC 본체라고 적힘
])
def test_product_type(name, kind):
    assert product_type(name) == kind


def test_category_used_when_name_unknown():
    assert product_type("스텐 3중 바닥 24cm", "프라이팬") == "프라이팬"
    assert product_type("스텐 3중 바닥 24cm", "product") is None
    assert product_type("생선 저장 케이스", "밀폐찬통/반찬용기") == "밀폐찬통/반찬용기"   # 분류가 이름보다 먼저
    assert product_same_kind(None, "노트북 키스킨", None) is False   # 품목 몰라도 액세서리는 뺌
    assert product_same_kind(None, "스텐 냄비", None) is True


def test_laptop_query_excludes_named_desktop_keeps_spec_only():
    assert product_same_kind("노트북", "MSI Mag Codex R2 게이밍 PC i5/16G", None) is False
    assert product_same_kind("노트북", "삼성전자 NT200B5C i5 4G SSD128G Win10", None) is True   # 사양만: 둘 다 가능
    assert product_same_kind("노트북·PC", "[최종 259만]삼성 갤럭시북5 프로360", None) is True
    assert product_same_kind("데스크탑·PC", "ASUS TUF A14 게이밍 노트북", None) is False
    # 넓은 수집 분류여도 상품명 품목이 맞으면 같은 품목, 분류가 맞는 것은 그대로
    assert product_same_kind("마우스", "무선 게이밍 마우스 G304", "디지털/가전") is True
    # 마우스 검색에 키보드는 안 섞이고, 키보드·마우스 세트는 양쪽 모두
    assert product_same_kind("마우스", "AULA F99 Wireless Mechanical RGB Keyboard", None) is False
    assert product_same_kind("키보드", "Logitech MX Master 3S Wireless Mouse", None) is False
    assert product_same_kind("마우스", "RGB PC Gaming Keyboard Mouse & Headset Set", None) is True
    assert product_same_kind("키보드", "RGB PC Gaming Keyboard Mouse & Headset Set", None) is True
    assert product_same_kind("노트북", "Wireless Mouse for Apple MacBook", "Computer Mice") is False


def test_laptop_page_shows_same_kind_when_ranker_picks_nothing():
    class PicksNothing:  # 'NT200B5C와 다르다'며 빈 목록을 돌려준 경우
        name = "local"
        def rank(self, *a):
            return []
    rows = [food(1, "TBZ NT950XEW-A51A WIN10 노트북 키스킨(지문막힘)", 0.66),
            food(2, "[최종 259만]삼성 갤럭시북5 프로360 NT960QHA-K51A 루나 울트라5", 0.64),
            food(3, "썬더볼트5 USB4 80Gbps M.2 SSD 외장하드 케이스 SC110", 0.71),
            food(4, "2023 14Z90R-GR50K 인텔 i5-1340P/WIN11/14인치", 0.71)]
    fake = Fake(rows)
    r = Recommender(fake, fake, fake, PicksNothing()).recommend(
        UserProfile("u"), "삼성전자 NT200B5C i5 4G SSD128G Win10삼성전자", min_score=0.5, score_margin=0.25, domain="product")
    assert {p.name for p in r.picks} == {"2023 14Z90R-GR50K 인텔 i5-1340P/WIN11/14인치",   # 노트북만, 키스킨·케이스 없음
                                         "[최종 259만]삼성 갤럭시북5 프로360 NT960QHA-K51A 루나 울트라5"}
    assert r.ranker == "rule-fallback"


def test_brand_query_keeps_only_kinds_of_matching_products():
    # '로지텍'은 품목 말이 없다 -> 이름이 맞는 상품들의 품목(마우스·키보드)만, 점수 높은 책은 빠짐.
    # 품목 말 없는 같은 브랜드 상품('Logitech G Pro X Superlight')은 이름이 맞아 남는다.
    from services.recommendation.rankers import CodeRanker
    rows = [food(1, "싯다르타 (헤르만 헤세)", 0.80),
            food(2, "Logitech MX Master 3S Wireless Mouse", 0.70),
            food(3, "Logitech MX Keys S Wireless Keyboard", 0.65),
            food(4, "Logitech G Pro X Superlight", 0.60)]
    fake = Fake(rows)
    r = Recommender(fake, fake, fake, CodeRanker()).recommend(
        UserProfile("u"), "로지텍", min_score=0.5, score_margin=0.25, domain="product")
    names = {p.name for p in r.picks}
    assert "싯다르타 (헤르만 헤세)" not in names
    assert names == {"Logitech MX Master 3S Wireless Mouse", "Logitech MX Keys S Wireless Keyboard", "Logitech G Pro X Superlight"}


def test_unknown_kind_query_keeps_only_name_matches():
    # '생수'는 품목·브랜드 품목을 모른다 -> 이름에 생수가 든 상품만, 점수만 높은 책은 대체품으로도 안 나옴
    from services.recommendation.rankers import CodeRanker
    rows = [food(1, "싯다르타", 0.80), food(2, "잘 살 궁리", 0.78),
            food(3, "제주 삼다수 생수 2L 6병", 0.62), food(4, "아이시스 8.0 생수 500ml", 0.60)]
    fake = Fake(rows)
    r = Recommender(fake, fake, fake, CodeRanker()).recommend(
        UserProfile("u"), "생수", min_score=0.5, score_margin=0.25, domain="product")
    assert {p.name for p in r.picks} == {"제주 삼다수 생수 2L 6병", "아이시스 8.0 생수 500ml"}
    # 이름이 맞는 상품이 하나도 없으면 예전처럼 유사도로 고른다(결과가 비지 않게)
    r = Recommender(fake, fake, fake, CodeRanker()).recommend(
        UserProfile("u"), "겨울 아우터", min_score=0.5, score_margin=0.25, domain="product")
    assert r.picks


def test_brand_query_does_not_match_other_brands_via_item_alias():
    # '나이키'의 별칭 '운동화'로 휠라 운동화가 나이키 일치가 되지 않는다 (넓은 품목 말은 브랜드 별칭으로 안 씀)
    from services.recommendation.rankers import CodeRanker
    rows = [food(1, "휠라 방한 운동화 푸퍼 슬립 온", 0.80),
            food(2, "Nike Air Force 1 '07 Triple White", 0.70),
            food(3, "나이키 x 톰 삭스 마스야드 슈 3.0", 0.65)]
    fake = Fake(rows)
    r = Recommender(fake, fake, fake, CodeRanker()).recommend(
        UserProfile("u"), "나이키", min_score=0.5, score_margin=0.25, domain="product")
    assert {p.name for p in r.picks} == {"Nike Air Force 1 '07 Triple White", "나이키 x 톰 삭스 마스야드 슈 3.0"}
    # 넓은 말 '운동화' 검색은 별칭(나이키 등)을 그대로 써서 모두 운동화로 본다
    r = Recommender(fake, fake, fake, CodeRanker()).recommend(
        UserProfile("u"), "운동화", min_score=0.5, score_margin=0.25, domain="product")
    assert len(r.picks) == 3
