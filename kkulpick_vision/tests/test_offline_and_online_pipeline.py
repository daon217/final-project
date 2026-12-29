"""오프라인 단건 업로드(실물 라벨·앞/뒷면 병합·회전 보정·/api/v1/vision/analyze) 및 온라인 조기 종료 테스트."""
import base64
import cv2
import numpy as np
from fastapi.testclient import TestClient

from app.main import app as main_app
from app.vision import pipeline
from app.vision.ocr_engine import OCRSingletonEngine


def _box(x1: float, y1: float, x2: float, y2: float):
    return [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]


def _make_bare_engine() -> OCRSingletonEngine:
    eng = object.__new__(OCRSingletonEngine)
    eng._use_windows_native_ocr = False
    return eng


def _dummy_png_bytes(w: int = 400, h: int = 300, fill: int = 255) -> bytes:
    img = np.full((h, w, 3), fill, dtype=np.uint8)
    ok, buf = cv2.imencode(".png", img)
    assert ok
    return buf.tobytes()


def test_offline_back_label_extracts_product_name_inline_and_table():
    """쇼핑몰 UI 없는 실물 포장지 뒷면(식품표시사항)에서 제품명·카테고리 추출 검증."""
    engine = _make_bare_engine()

    # 1) 2단 표 형태 ('제품명' | '오뚜기 진라면 매운맛 120g')
    ocr_table = [
        (_box(40, 30, 260, 62), "식품표시사항", 0.97),
        (_box(40, 80, 140, 110), "제품명", 0.97),
        (_box(180, 80, 520, 110), "오뚜기 진라면 매운맛 120g", 0.97),
        (_box(40, 130, 140, 160), "식품유형", 0.96),
        (_box(180, 130, 300, 160), "유탕면", 0.96),
        (_box(40, 190, 160, 220), "원재료명", 0.97),
        (_box(180, 190, 760, 220), "소맥분(밀:호주산), 팜유, 변성전분, 정제염", 0.96),
    ]
    title, cat, _bcs, price = engine.extract_product_metadata(ocr_table, 800, 600)
    assert title == "오뚜기 진라면 매운맛 120g"
    assert cat == "food"
    assert price is None

    # 2) 한 줄 인라인 + 다음 필드 붙음 ('제품명: 라로슈포제 시카플라스트 밤 내용량: 100ml')
    ocr_inline = [
        (_box(40, 50, 680, 82), "제품명: 라로슈포제 시카플라스트 밤 수분크림 내용량: 100ml", 0.96),
        (_box(40, 120, 160, 150), "전성분", 0.96),
        (_box(180, 120, 680, 150), "정제수, 판테놀, 마데카소사이드, 글리세린", 0.95),
    ]
    title2, cat2, _, _ = engine.extract_product_metadata(ocr_inline, 800, 600)
    assert title2 == "라로슈포제 시카플라스트 밤 수분크림"
    assert cat2 == "general_product"


def test_offline_merges_back_then_front_photos(monkeypatch):
    """오프라인 업로드: 1장째가 뒷면(성분표만), 2장째가 앞면(상품명+가격)이어도 하나로 병합."""
    back_bytes = _dummy_png_bytes(fill=200)
    front_bytes = _dummy_png_bytes(fill=240)

    class _StubOfflineEngine(OCRSingletonEngine):
        def __new__(cls):
            return object.__new__(cls)

        def __init__(self):
            self._use_windows_native_ocr = False

        def run_ocr(self, image):
            mean_val = float(image.mean())
            if mean_val < 220:
                # 뒷면: 원재료명만 있음
                return [
                    (_box(30, 80, 150, 110), "원재료명", 0.97),
                    (_box(170, 80, 390, 110), "소맥분(밀:미국산), 팜유, 감자전분, 정제염", 0.96),
                ]
            # 앞면: 상품명 + 마트 가격표
            return [
                (_box(60, 80, 340, 120), "농심 신라면 120g 5입", 0.98),
                (_box(60, 150, 190, 190), "4,500원", 0.98),
            ]

    monkeypatch.setattr(pipeline, "get_ocr_engine", lambda: _StubOfflineEngine())

    out = pipeline.analyze_offline_images(
        [
            {"filename": "back.png", "bytes": back_bytes},
            {"filename": "front.png", "bytes": front_bytes},
        ]
    )
    res = out["result"]
    assert res["status"] == "success"
    assert res["product_name"] == "농심 신라면 120g 5입"
    assert res["price"] == 4500
    assert res["product_category"] == "food"
    assert "소맥분" in res["ingredients"]
    assert "감자전분" in res["ingredients"]
    assert len(out["debug"]["frames"]) == 2
    assert all(not f["skipped"] for f in out["debug"]["frames"])


def test_online_general_product_stops_after_first_frame(monkeypatch):
    """온라인 자동 캡처: 일반 상품이면 1장에서 즉시 종료하고 나머지 프레임은 스킵."""
    frame0 = _dummy_png_bytes(fill=250)
    frame1 = _dummy_png_bytes(fill=180)
    calls = {"count": 0}

    class _StubOnlineEngine(OCRSingletonEngine):
        def __new__(cls):
            return object.__new__(cls)

        def __init__(self):
            self._use_windows_native_ocr = False

        def run_ocr(self, image):
            calls["count"] += 1
            return [
                (_box(180, 60, 380, 90), "나이키 에어포스 1 화이트 운동화", 0.98),
                (_box(180, 120, 310, 155), "139,000원", 0.98),
                (_box(180, 180, 290, 210), "바로구매", 0.97),
            ]

    monkeypatch.setattr(pipeline, "get_ocr_engine", lambda: _StubOnlineEngine())

    out = pipeline.analyze_online_stream_frames(
        [
            {"filename": "scroll_0.png", "bytes": frame0},
            {"filename": "scroll_1.png", "bytes": frame1},
        ]
    )
    res = out["result"]
    assert res["status"] == "success"
    assert res["product_category"] == "general_product"
    assert res["price"] == 139000
    assert res["ingredients"] == []
    assert calls["count"] == 1
    assert out["debug"]["frames"][0]["skipped"] is False
    assert out["debug"]["frames"][1]["skipped"] is True


def test_main_api_offline_analyze_endpoint_multipart_and_json(monkeypatch):
    """app/main.py의 POST /api/v1/vision/analyze가 multipart 및 JSON Base64 모두 처리하는지 검증."""
    monkeypatch.setenv("VISION_DEV_NO_AUTH", "1")
    monkeypatch.delenv("VISION_SERVICE_TOKEN", raising=False)

    class _StubApiEngine(OCRSingletonEngine):
        def __new__(cls):
            return object.__new__(cls)

        def __init__(self):
            self._use_windows_native_ocr = False

        def run_ocr(self, image):
            return [
                (_box(30, 40, 360, 70), "제품명: 종가집 포기김치 1kg", 0.98),
                (_box(30, 90, 160, 120), "12,900원", 0.98),
                (_box(30, 140, 130, 170), "원재료명", 0.97),
                (_box(150, 140, 390, 170), "절임배추, 무, 고춧가루, 마늘, 새우젓", 0.96),
            ]

    monkeypatch.setattr(pipeline, "get_ocr_engine", lambda: _StubApiEngine())

    client = TestClient(main_app)
    img_bytes = _dummy_png_bytes()

    # 1) multipart/form-data
    r_mp = client.post(
        "/api/v1/vision/analyze",
        files=[("files", ("kimchi.png", img_bytes, "image/png"))],
    )
    assert r_mp.status_code == 200
    body_mp = r_mp.json()
    assert body_mp["status"] == "success"
    assert body_mp["product_name"] == "종가집 포기김치 1kg"
    assert body_mp["price"] == 12900
    assert body_mp["product_category"] == "food"
    assert "고춧가루" in body_mp["ingredients"]

    # 2) application/json (Base64)
    b64 = base64.b64encode(img_bytes).decode("ascii")
    r_json = client.post(
        "/api/v1/vision/analyze",
        json={"session_id": "offline-json-1", "images": [b64]},
    )
    assert r_json.status_code == 200
    body_json = r_json.json()
    assert body_json["session_id"] == "offline-json-1"
    assert body_json["status"] == "success"
    assert body_json["price"] == 12900


def test_anchorless_ingredient_extraction_recovers_missing_header():
    """'원재료명'/'전성분' 제목 셀이 잘리거나 깨져 누락되어도 쉼표 나열 성분 문단을 자동 추출하는지 검증."""
    engine = _make_bare_engine()
    ocr_items = [
        (_box(40, 40, 260, 70), "정품 공식수입", 0.96),
        (_box(120, 120, 760, 150), "땅콩 93.0%, 설탕, 식물성경화유(목화씨앗유,", 0.96),
        (_box(120, 158, 620, 188), "대두유, 유채유), 정제소금, 대두 함유", 0.96),
        (_box(120, 210, 420, 238), "보관방법 직사광선을 피해 보관", 0.95),
    ]
    fake_tile = np.zeros((320, 820, 3), dtype=np.uint8)
    anchor_ys, ings = engine.find_all_anchors_and_initial_ingredients(
        [(0, fake_tile)], precomputed_first_tile=ocr_items
    )
    assert anchor_ys == [0]
    for expected in ("땅콩", "설탕", "식물성경화유", "목화씨앗유", "대두유", "유채유", "정제소금"):
        assert expected in ings
    assert not any("보관" in x for x in ings)


def test_dark_label_detector_and_whitespace_trimmer():
    """파란 배경 흰 글씨 라벨 감지·반전 및 좌우 흰 여백 자동 제거 검증."""
    from app.vision.preprocessor import (
        enhance_dark_label_for_ocr,
        is_dark_or_colored_label,
        trim_horizontal_whitespace,
    )

    # 1) 파란 배경 (BGR: 190, 90, 20) -> 어두운/유색 배경으로 감지 + 반전 시 밝은 배경(>200)으로 변환
    blue_label = np.full((200, 400, 3), (190, 90, 20), dtype=np.uint8)
    assert is_dark_or_colored_label(blue_label) is True
    inv = enhance_dark_label_for_ocr(blue_label)
    assert float(np.median(inv)) > 180.0

    # 2) 양옆이 흰색인 1900px 이미지에서 중앙 600px 콘텐츠만 남기고 여백 제거
    wide = np.full((300, 1900, 3), 255, dtype=np.uint8)
    wide[:, 650:1250] = (40, 40, 40)
    trimmed = trim_horizontal_whitespace(wide)
    assert 600 <= trimmed.shape[1] <= 660

