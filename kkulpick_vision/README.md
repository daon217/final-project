# 꿀픽(KkulPick) 비전 AI 파이프라인 (`kkulpick_vision`)

오프라인 사진 업로드(단건 동기 분석)와 온라인 앱 브라우저 자동 캡처(실시간 스트리밍 분석)를 모두 지원하는 한국어·영어 통합 비전 AI 백엔드입니다.  
**PaddleOCR (`korean` + `en` 듀얼 인식기)** 기반으로 상품명·대표 판매가·통화·카테고리(`food` / `general_product`)·원재료명 리스트를 추출해 7개 표준 JSON 필드로 반환합니다.

---

## 1. 디렉토리 구조

```text
kkulpick_vision/
├── app/
│   ├── __init__.py
│   ├── main.py             # FastAPI 엔드포인트 (/analyze, /init, /frame, /status) 및 서비스 토큰 인증
│   ├── config.py           # Redis URL, 25프레임 타임아웃, ROI/CLAHE·캔버스 고정 상수
│   ├── schemas.py          # Pydantic 요청 DTO 및 최종 7필드 응답 JSON 규격
│   ├── celery_app.py       # Celery 인스턴스 및 워커 시작 시 OCR 싱글톤 프리로드
│   ├── tasks.py            # 온라인 스트리밍 Celery 비동기 태스크 (조기 종료, ROI 분석, Lua 원자 마감)
│   └── vision/
│       ├── __init__.py
│       ├── pipeline.py     # 오프라인 단건 동기 분석 & 온라인 스트리밍 공통 파이프라인
│       ├── preprocessor.py # 가로 타일링, 해상도 정규화, 자동 회전·조명·어두운 라벨 반전·CLAHE 전처리
│       └── ocr_engine.py   # PaddleOCR (korean + en) 싱글톤, 한·영 레이아웃 삼각측량, 표·성분 정제
├── tests/
│   ├── test_clean_ingredients.py          # 괄호·1글자 알레르기·산 성분 보존 회귀 테스트 (#62)
│   ├── test_frame_lifecycle.py            # OCR 예외 마감·Lua 원자 마감 경쟁 방어 테스트 (#64)
│   ├── test_service_auth.py               # 서비스 토큰 인증 및 개발 우회 테스트
│   ├── test_title_and_category.py         # 한국 쇼핑몰 상품명·가격·품목 분류·표 성분 추출 테스트
│   ├── test_offline_and_online_pipeline.py # 오프라인 단건 병합·실물 라벨·온라인 조기 종료 테스트
│   └── test_english_support.py            # Amazon/Walmart/eBay 한·영 레이아웃·외화·영문 성분표 테스트
├── pytest.ini
├── requirements.txt
├── requirements-dev.txt
└── README.md
```

---

## 2. 지원 모드 및 API 엔드포인트

1. **오프라인 버전 — 단건 동기 분석 (`POST /api/v1/vision/analyze`)**
   - 사용자가 직접 촬영·업로드한 사진 1~N장(`multipart/form-data` 또는 JSON Base64)을 즉시 동기 분석해 최종 JSON을 바로 반환합니다.
   - 앞/뒷면 업로드 순서와 무관하게 **상품명·대표 판매가·통화·카테고리·원재료명**을 병합하며, 실물 라벨(`제품명`·`식품유형`), 자동 회전(90°/180°/270°), 조명/어두운 배경 반전 보정을 지원합니다.
2. **온라인 버전 — 앱 브라우저 자동 캡처 (`POST /init` → `POST /frame` → `GET /status/{session_id}`)**
   - **일반 상품(`general_product`)**: 첫 화면 1장에서 상품명·가격·통화 확인 후 즉시 `status: "success"`, `ingredients: []`로 조기 종료합니다.
   - **식품(`food`)**: 원재료명(`원재료명`, `Ingredients` 등) 성분표가 나올 때까지 순차 분석 후 발견 즉시 조기 종료(Early Exit)합니다.
   - `is_last_frame == True`(EOF) 또는 25프레임 도달 시 미발견이면 `status: "analysis_unavailable"`로 마감합니다.

---

## 3. 최종 응답 JSON 규격 (7필드)

```json
{
  "session_id": "sess_kkulpick_001",
  "status": "success",
  "product_name": "누텔라 스프레드 370g, 1개",
  "price": 6800,
  "currency": "KRW",
  "product_category": "food",
  "ingredients": ["설탕", "식물성지방", "탈지분유", "헤이즐넛", "향료바닐린향", "저지방코코아파우더", "레시틴", "우유", "대두"]
}
```

- `status`: `"processing"` | `"success"` | `"analysis_unavailable"`
- `price` / `currency`: `KRW`·`JPY`는 정수, `USD`·`EUR`·`GBP`는 소수점 허용 (`"KRW" | "USD" | "EUR" | "GBP" | "JPY" | null`)
- `product_category`: `"food"` (식품·건강기능식품) | `"general_product"` (비식품 일반 상품 전반, 화장품 포함) | `"unknown"`
- `ingredients`: 중복 제거된 원재료명 리스트 (한국어 라벨은 한국어, 영문 라벨은 영문 원문 유지)

---

## 4. 실행 및 테스트 방법

```bash
# 1) 의존성 설치
pip install -r requirements.txt

# 2) Redis & Celery 워커 실행 (온라인 스트리밍 모드)
redis-server
celery -A app.celery_app.celery_app worker --loglevel=info --pool=solo

# 3) FastAPI 서버 실행 (로컬 단독 테스트 시 VISION_DEV_NO_AUTH=1)
VISION_DEV_NO_AUTH=1 uvicorn app.main:app --host 127.0.0.1 --port 8100 --reload

# 4) 자동 테스트 실행
pytest -q
```

---

## 5. OCR 엔진 및 메모리·속도 설정 (devlog #66)

- **PaddleOCR 듀얼 인식기 (`korean_PP-OCRv4` + `en_PP-OCRv4`)**: 한국어 모델 사전에 없는 소수점(`.`), 쉼표(`,`), 괄호(`()`) 누락을 방지하기 위해 비한글 숫자/가격·영문 문장 박스만 경량 `en_PP-OCRv4` 인식기로 원본 해상도 재인식합니다.
- **입력 모양 고정 (#66)**: 메모리 계단식 증가(OOM) 방지를 위해 검출 캔버스와 인식 폭 비율을 고정합니다.

| 설정 (환경변수) | 기본값 | 의미 |
| --- | --- | --- |
| `OCR_CANVAS_WIDTH` × `OCR_CANVAS_HEIGHT` | 1920 × 1600 | 글자 검출 입력 캔버스 고정 (작은 ROI는 최대 1.8배 확대) |
| `OCR_DET_LIMIT_SIDE` | 1280 | 검출 모델 입력 긴 변 상한 |
| `REC_WIDTH_RATIOS` | `8,20` | 글자 인식 입력 폭 비율 고정 (`384px` / `960px`) |
| `REC_BATCH_NUM` | 1 | 인식 배치 크기 고정 |
| `WORKER_MAX_MEMORY_PER_CHILD_KB` | 1500000 | Celery 워커 자식 프로세스 메모리 상한 |
