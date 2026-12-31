# 임베딩·성분 매칭·추천

담당: 박정우 · 브랜치: `part/박정우-recommendation`

## DB 없이 추천 테스트하기 (지금 단계)

DB 스키마가 확정되기 전까지 JSON 파일로 저장하는 로컬 구현으로 전체 흐름을 돌립니다.
추천 흐름은 **벡터 후보 → 알레르기 규칙 제외(코드) → 최종 선별·이유(code_ranker)** 입니다.
랭커는 알레르기 검사를 통과한 후보만 보고, 후보 밖 상품을 고르면 코드에서 버립니다.

저장소 루트에서 (Python 3.12, `pydantic` 필요):

```bash
python -m services.recommendation.cli validate services/recommendation/samples/products.sample.jsonl
python -m services.recommendation.cli ingest   services/recommendation/samples/products.sample.jsonl
python -m services.recommendation.cli profile  services/recommendation/samples/profiles.sample.json
python -m services.recommendation.cli recommend --user u-milk --query "아이 간식"
```

- 데이터는 `.reco-data/` 에 저장됩니다 (`--data` 로 변경). 폴더째 주고받으면 같은 데이터로 테스트할 수 있습니다.
- `--embedder hash`(기본): 모델 다운로드 없는 테스트용. `--embedder st` 는 sentence-transformers 다국어 모델.
- `--ranker code`(기본): 검색어 의도(없는·안 짠·많은·싼) 규칙으로 고르고 이유를 씀. `--ranker rule` 은 유사도 순.
- 테스트: `python -m pytest -q services/recommendation/tests`

### 최준서(수집)와 같이 테스트

1. 수집기 출력을 [수집 상품 계약](../../contracts/collected-product.v1.md) 형식의 `.jsonl` 로 저장
2. `validate` 로 형식 확인 → 오류 줄 번호가 나오면 수정
3. `ingest` → `recommend` 로 결과 확인

## 백엔드 DB 확정 후 붙이는 방법

| 파일 | 역할 |
| --- | --- |
| `contracts.py` | 고정 데이터 형식 (수집 상품, 프로필, 추천 결과) |
| `ports.py` | 저장소 인터페이스: `CatalogRepository`, `ProfileRepository`, `VectorIndex` |
| `adapters/local.py` | 지금 쓰는 JSON 구현 |
| `adapters/postgres.py` | DB 확정 후 채울 자리 (`vectors.candidates()` 감싸기 등) |
| `tests/contract_suite.py` | 새 어댑터가 통과해야 하는 동작 테스트 |

DB 어댑터를 만들고 `contract_suite` 를 통과하면 `Recommender(catalog, index, embedder, ranker)` 에 넘기는 객체만 바뀌고, 알레르기 규칙·랭커·수집 형식은 그대로입니다.

## 아직 안 된 것

- `devapp.py` 의 HTTP `/internal/process` 연결 (아직 501, `business_ready=false`)
- 알레르기 판정은 키워드 사전 기반입니다 (`allergens.py`). `contains` / `may_contain` / `unknown` / `not_detected` 4단계이고, 애매하면 더 나쁜 단계로 봅니다. 사전에 없는 이름은 놓칠 수 있으므로 `not_detected`는 안전 보장이 아닙니다. `not_detected`는 성분표를 쉼표·괄호·`and`·`/` 등으로 나눈 토막이 모두 "수식어 + 아는 성분 이름 하나"이고 문장이 끝까지 있을 때만 냅니다(`label_gate.py`). 두 낱말 이상으로 된 이름은 `known_words.py`의 `COMBOS`에 적힌 조합만 압니다. 모르는 이름이 하나라도 있거나, 한글이 있거나, 표시와 성분표가 다르면 `unknown`이고, `spices`·`natural flavor`처럼 속을 밝히지 않는 말이 있으면 FDA 9종 밖의 알레르기도 `unknown`입니다.
- 영문 이름은 출처별로 나눴습니다: `_FDA_WORDS`는 FDA 자료에 적힌 이름(문서·날짜·URL은 코드 주석), `_WORDS`는 보탠 별칭입니다. `coconut`은 `tree_nut`과 별개 코드입니다.
- 백엔드가 부를 함수는 `api.py`의 `recommend()`, `supported_allergens()`입니다 (DB 없이 후보 상품 목록을 인자로 받음).
- 9종 밖 알레르기(소·돼지·옥수수 등)는 표시 의무가 없어, 원료가 이름에 드러나거나 `known_words.py`의 `ORIGINS`에 출처를 적은 이름만 `not_detected`의 근거로 씁니다. 추출물(`vanilla extract`)의 알코올처럼 라벨에 안 적히는 원료도 같은 파일에 있습니다. 새 이름을 넣고 분류하지 않으면 `unknown`이 됩니다.
- 지금 식품에 사용자의 알레르기가 들어 있으면 `substitutes.py`의 표로 대신할 종류(간장 → 코코넛 아미노스)도 찾습니다. `domain`이 `food`일 때만 찾고, 부르는 쪽이 다른 분류의 후보도 넘겨야 나옵니다.
- 약과 보충제는 `medicine.py`의 `classify()`가 나눕니다. 라벨 문구(`Drug Facts`, `Active ingredient` / `Supplement Facts`)가 상품명보다 우선이고, 약인지 보충제인지 애매하면 약입니다. `recommend()`는 언제나 `medicine`(bool)을 돌려주며, 참이면 `items`는 비고 `excluded`는 `None`이고 `not_detected`와 `complete`를 쓰지 않습니다. 상품 DB의 분류(`category`)는 더 엄격한 쪽으로만 씁니다: `Medicine`이면 약이고(라벨에서 활성 성분과 용도를 둘 다 읽은 화장품만 빠집니다), `Supplements`면 보충제이며(의심 단계는 풀지 않습니다), `Food`·`General`과 모르는 값은 없는 것과 같고, `Beauty`는 화장품의 추천에만 씁니다. 보충제는 식품처럼 검사하지만 식품을 볼 때 대신 나오지 않습니다. 약인 후보는 언제나 빼고, 일반 상품을 볼 때는 보충제와 `Nutrition Facts`가 있는 후보도 뺍니다. 보고 있는 상품과 후보의 종류는 `_kind()` 하나로 정합니다.
- 보충제는 `ingredients_raw`에 Supplement Facts 표의 성분 줄과 그 밖의 성분 목록이 둘 다 있고 모든 낱말을 알 때만 `complete`입니다(`full_label()`, FDA Q&A 5판 E.2). 표의 제목이나 영양 정보만으로는 인정하지 않습니다. `Dietary Fiber`·`Total Fat` 같은 줄은 그 원료가 적혀 있을 때만 넘어갑니다. 단백질 가루는 표가 있든 없든 단백질의 원료가 적혀 있어야 합니다. `Milk-free`, `Contains no fish`, `May contain milk`의 이름은 원료로 세지 않습니다(`_states()`).
- 이름 목록에 없어도 약다운 표현(`Maximum Strength`, `24HR`, 증상, 식품에 없는 `mg`)이 있으면 `is_suspect()`가 거릅니다. 추천하지 않고 `not_detected`도 내지 않지만 `medicine`은 `false`입니다. 라벨의 약 성분, 약 상표, 뚜렷한 약 용어는 `domain`이나 물건 말(`Kit`, `Bottle`)과 상관없이 셉니다. 자외선 차단제, 비듬 샴푸, 여드름 세안제, 땀 억제제, 치약, 구강청결제는 상품명에 종류가 뚜렷하고 라벨의 활성 성분과 용도가 모두 그 종류의 허용 목록에 있으면 `Drug Facts`가 있어도 일반 상품입니다(`is_cosmetic()`, `domain=product`만). 활성 성분을 읽지 못하면 약입니다. 라벨의 제목은 줄 시작이나 `:` 앞에서만 보므로, 줄바꿈도 `:`도 없는 한 줄 라벨은 약이 됩니다. SPF가 있는 입술 제품은 입술 보호 성분도 됩니다. 손 소독제와 그 리필은 이름만으로 약입니다. 화장품(위 여섯 종류나 `category=Beauty`)을 볼 때는 성분 글이 있어도 다른 화장품과 일반 상품을 추천합니다. 백엔드는 일반 상품끼리의 대안을 다시 거르지 않으므로, 화장품이 아닌 일반 상품에 성분 글이 있으면 `recommend()`가 `items`를 비워야 합니다. 의심되는 일반 상품을 보고 있으면 상태는 `not_applicable`이 아니고 일반 상품도 추천하지 않습니다. 상표만 적힌 이름은 알 수 없으므로 `ingredients_raw`에 `Drug Facts`·`Supplement Facts` 제목이 함께 있어야 합니다.
- 후보의 `product_id`가 문자열이 아니면 그 후보만 건너뜁니다. 같은 ID가 여러 번 오면 한 번만, 그 ID의 후보가 모두 성분 검사를 통과하고 판매 중일 때만 추천합니다. 일반 상품과 식품(또는 종류를 모르는 상품)이 섞인 ID는 추천하지 않습니다.

## 수집 데이터 연결 (2026-11-18)

수집기 데이터가 준비되면 아래 둘 중 하나로 바로 넣습니다. 둘 다 키가 필요 없습니다 (`COLLECTOR_TOKEN`은 수집기가 백엔드에 올릴 때만 씀).

```powershell
# 1) 최준서 Observation v2 파일을 바로 넣기 (JSON 배열 또는 JSONL)
py -m services.recommendation.cli import-observations observations_v2.json --domain food

# 2) 백엔드 DB에 들어간 상품을 읽어오기
#    로컬 워크스페이스: http://127.0.0.1:3000/backend  /  팀 터널: http://127.0.0.1:18000
py -m services.recommendation.cli pull-offers --api-base http://127.0.0.1:3000/backend --domain food
```

- 변환 코드: `adapters/offers_api.py`. variant 가 있으면 `source:listing_id#variant` 를 상품 id 로 씁니다.
- **성분 필드는 아직 없습니다.** 백엔드 `Observation`(services/api/kkulpick/models.py)은 `extra=forbid` 이고 성분 필드가 없어서,
  성분이 들어오려면 백엔드에 필드가 추가돼야 합니다. 필드가 생기면 `_INGREDIENT_KEYS` 의 이름만 맞추면 알레르기 판정에 바로 쓰입니다.
- 성분 정보가 없는 상품은 저장·검색은 되지만 알레르기가 있는 사용자에게는 추천되지 않습니다 (안전 확인 불가). 지금 상품과 대체 상품이 둘 다 일반 상품이면 "확인하지 않음"으로 남깁니다.

## catalog DB + pgvector 로 돌리기 (`--store pg`)

상품은 DB(app.offers + catalog_items)에서 읽고, 임베딩은 `food_embeddings` 에 저장·HNSW 검색합니다.
내부에서 백엔드의 `services/api/kkulpick/vectors.py` (`register`/`put`/`candidates`) 를 그대로 씁니다.

```powershell
$env:KKULPICK_CATALOG_OWNER_DSN="host=127.0.0.1 port=5433 dbname=kkulpick_catalog user=kkulpick_catalog_owner password=..."
$env:KKULPICK_CATALOG_DSN="host=127.0.0.1 port=5433 dbname=kkulpick_catalog user=kkulpick_catalog_app password=..."

# 1) 모델 계약 + HNSW 인덱스 등록 (모델마다 한 번, owner 계정). 계약은 못 바꾸니 모델이 바뀌면 새 id.
py -m services.recommendation.cli --embedder st --model-id food-minilm-v1 register-model
# 2) DB 상품 전체 임베딩 → pgvector
py -m services.recommendation.cli --store pg --embedder st --model-id food-minilm-v1 reindex
# 3) 추천 (프로필은 아직 로컬 JSON)
py -m services.recommendation.cli --store pg --embedder st --model-id food-minilm-v1 recommend --user u-none --query "단백질 간식"
```

- 상품 id 는 `source:listing_id#variant_key` (DB 는 variant_key 필수, 없으면 `default` 로 봄).
- item 하나에 판매처가 여럿이면 판매 중인 것 중 가장 싼 offer 로 대표합니다.
- pg 모드에서 `ingest`/`import-observations` 는 막혀 있습니다. 상품은 수집기 → API 경로로만 넣습니다.
- 통합 테스트: `KKULPICK_TEST_PG_DSN`, `KKULPICK_TEST_PG_OWNER_DSN` 설정 후 `tests/test_postgres_adapter.py`.
  pgvector 0.8 이상 필요 (팀 Docker 이미지 0.8.7 은 OK. 0.6 에서는 `hnsw.iterative_scan` 설정 때문에 실패).
