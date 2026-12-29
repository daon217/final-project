# CoolPick Web (apps/web)

매장에서 상품 사진을 찍으면 비슷한 상품을 추천해 주는 영어 반응형 웹입니다. Vite + React + TypeScript, npm을 씁니다.

## 실행

```bash
cd apps/web
npm install
npm run dev        # http://localhost:5173
npm run typecheck
npm run build
```

## 환경변수 (`.env.example` 참고)

| 이름 | 설명 |
|---|---|
| `VITE_API_BASE_URL` | 백엔드 주소. **비워 두면 가짜 API(mock)로 동작** |
| `VITE_USE_MOCK` | `true`면 주소가 있어도 가짜 API 사용 |

토큰 등 비밀값은 넣지 않습니다(사진 인식 서버를 앱이 직접 부르지 않음).

## 가짜 API 시나리오 (개발용)

주소에 `?mock=` 을 붙이면 분석 결과를 바꿀 수 있습니다.
`food`(기본) · `cosmetic` · `product` · `medication` · `ocr_failed` · `timeout` · `not_found` · `empty`

가짜 회원 정보는 브라우저 localStorage(`coolpick.mock.*`)에 저장됩니다.

## 구조

```
src/
  api/        types.ts(API 타입) · client.ts(fetch/업로드) · index.ts(실제/가짜 선택) · mock.ts
  lib/        image.ts(1600px JPEG 변환) · recs.ts(Top/Used 분류·판매처 추출) · storage.ts · nav.ts(?result=, ?view=) · auth.tsx · consent.ts · validation.ts · allergens.ts
  components/ Layout(헤더·푸터) · Result(결과 화면) · ui(입력칸·체크박스·칩·배너·팝업) · icons
  pages/      Home(업로드→분석→결과) · Auth(로그인·가입) · MyPage · Recent
```

## 백엔드 확정이 필요한 부분 (코드에 `TODO(backend)` 표시)

- 아이디 중복 확인 API 경로
- 비밀번호 변경, 신체 정보, 최근 추천 리스트 API 경로·형식
- 약물/화장품 구분 값(`product.domain`의 `medication`, `cosmetic`), 성분 목록(`product.ingredients`), 판매처(`product.seller`)
- 웹에서 부를 방식(프록시 또는 CORS 등록)
