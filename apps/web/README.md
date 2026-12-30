# CoolPick Web (apps/web)

매장에서 상품 사진을 찍으면 비슷한 상품을 추천해 주는 영어 반응형 웹입니다. Vite + React + TypeScript, npm을 씁니다.

## 실행

```bash
cd apps/web
npm install
npm run dev        # http://localhost:5173
npm run typecheck
npm run build          # 검사용 빌드(CI). 주소 없이도 통과하지만 가짜 API는 들어가지 않음
npm run build:deploy   # 배포용 빌드. VITE_API_BASE_URL이 없으면 멈춤
```

## 환경변수 (`.env.example` 참고)

| 이름 | 설명 |
|---|---|
| `VITE_API_BASE_URL` | 백엔드 주소. `https://…` 또는 같은 서버 경로(`/api`). 개발(`npm run dev`)에서 비워 두면 가짜 API(mock)로 동작 |
| `VITE_USE_MOCK` | 개발에서 `true`면 주소가 있어도 가짜 API 사용. 켜 둔 채 빌드하면 멈춤 |

가짜 API는 개발 모드에서만 쓰입니다. 빌드 파일에는 들어가지 않으므로 가짜 알레르기 결과가 배포될 수 없습니다.
배포 주소는 `.env.deploy.local`에 `VITE_API_BASE_URL=/api`처럼 넣고 `npm run build:deploy`로 빌드합니다.

토큰 등 비밀값은 넣지 않습니다(사진 인식 서버를 앱이 직접 부르지 않음).

## 가짜 API 시나리오 (개발용)

주소에 `?mock=` 을 붙이면 분석 결과를 바꿀 수 있습니다.
`food`(기본) · `cosmetic`(일반 상품+우유 경고) · `product`(일반 상품) · `medicine`(약) · `unknown`(종류 모름+땅콩 경고) · `ocr_failed` · `timeout` · `not_found` · `empty`

가짜 가입은 만 13세 미만이면 `AGE_RESTRICTED`로 거절합니다.

가짜 회원 정보는 브라우저 localStorage(`coolpick.mock.*`)에 저장됩니다.

## 구조

```
src/
  api/        types.ts(API 타입) · client.ts(fetch/업로드) · index.ts(실제/가짜 선택) · mock.ts
  lib/        image.ts(1600px JPEG 변환) · recs.ts(Top/Used 분류·판매처 추출) · storage.ts · nav.ts(?result=, ?view=) · auth.tsx · consent.ts · validation.ts · allergens.ts
  components/ Layout(헤더·푸터) · Result(결과 화면) · ui(입력칸·체크박스·칩·배너·팝업) · icons
  pages/      Home(업로드→분석→결과) · Auth(로그인·가입) · MyPage · Recent
```

## 약관·처리방침

`legal/terms.md`(이용약관) · `legal/privacy.md`(개인정보처리방침) · `legal/health-data.md`(건강 정보 처리방침)을 화면 팝업에 그대로 보여 줍니다. 파일만 고치면 반영됩니다. `<!-- -->` 주석은 화면에 나오지 않습니다.
아직 법률 검토 전 초안이며 `[대괄호]` 항목을 채워야 합니다. 게시 후 내용을 바꾸면 `CONSENT_VERSION`을 올립니다.

## 백엔드와 남은 협의

API 주소·형식은 backend `main` `2bf0230` 명세에 맞췄습니다.

- 웹에서 부를 방식(프록시 또는 CORS 등록)과 서버 주소. CORS라면 개발용 `http://localhost:5173`과 배포 주소 등록
- 약관·처리방침의 `확인 필요` 항목(사진 삭제 시점, 로그·백업 보관 기간, 호스팅·외부 서비스, 서버 위치)
- 민감정보(알레르기) 동의 기록을 서버에 남기는 방법
