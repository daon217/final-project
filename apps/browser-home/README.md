# CoolPick Browser Home (apps/browser-home)

CoolPick 브라우저 앱(PC: Electron, 모바일: 안드로이드 WebView, iOS: 미정)의 **홈 화면**입니다.
검색창·바로가기 아래에 사진 분석을 둡니다. 사진을 접수하면 결과는 CoolPick 사이트(apps/web)의 결과 페이지에서 봅니다.
영어 반응형, Vite + React + TypeScript, npm. 화면 설계는 Figma `coolpick` 파일의 **Browser Home** 페이지(BH-M01~M12, BH-D01~D08)를 따릅니다.

- 공모전용 웹은 `apps/web`이며 이 폴더와 별개입니다. 사진 분석·로그인 코드는 apps/web의 복사본이라, 한쪽을 고치면 다른 쪽도 맞춰야 합니다.
- 탭 목록 화면, 주소창, 브라우저 설정, 오프라인 오류 화면은 **브라우저 파트**가 만듭니다. 이 폴더는 홈 화면(웹 페이지)만 다룹니다.

---

## 1. 브라우저 파트가 할 일 (요약)

| # | 할 일 | PC (Electron) | 모바일 (Android WebView) |
|---|---|---|---|
| 1 | 빌드 파일을 앱에 넣기 | ✅ | ✅ |
| 2 | 홈 화면을 **사이트와 같은 주소**(`https://coolpickapp.com/home/`)로 띄우기 — 그 경로만 앱 안 파일로 응답 | ✅ | ✅ |
| 3 | 새 탭·홈 버튼이 `https://coolpickapp.com/home/`을 열게 하기 | ✅ | ✅ |
| 4 | 탭 목록 창구 `window.coolpickBrowser` 넣기 | ❌ (크롬식 탭 줄을 쓰므로 안 넣음) | ✅ |

`/home/` 경로는 예시입니다. 다른 경로로 정하면 이 문서와 사이트 nginx 설정만 맞추면 됩니다(빌드 파일은 상대 경로라 그대로 씀).

---

## 2. 빌드해서 앱에 넣기

```bash
cd apps/browser-home
npm ci
VITE_API_BASE_URL=/api VITE_RESULT_PATH=/ npm run build:deploy   # → dist/
```

- `dist/` 폴더 전체(`index.html`, `assets/`, `favicon.svg`)를 앱에 넣습니다. 파일 안의 경로는 모두 상대 경로(`./assets/…`)입니다.
- 두 값이 없거나 형식이 틀리면 빌드가 멈춥니다.
  - `VITE_API_BASE_URL`: 백엔드 주소. 같은 사이트의 `/api`(nginx 프록시)를 권장합니다. 같은 주소라 CORS가 필요 없습니다.
  - `VITE_RESULT_PATH`: 결과 페이지 경로. **같은 사이트 안의 경로(`/…`)만** 허용합니다(다른 주소로는 분석 번호를 보내지 않음).
- Windows Git Bash에서는 `/api`가 경로로 바뀌지 않게 앞에 `MSYS_NO_PATHCONV=1`을 붙입니다.
- 토큰·비밀값은 들어가지 않습니다. 앱 업데이트 때 이 폴더를 새로 빌드해 교체하면 됩니다.

---

## 3. 홈 화면을 사이트와 같은 주소로 띄우기 (가장 중요)

### 왜 같은 주소여야 하나
분석 결과는 올린 사람(비회원: 게스트 키, 회원: 로그인 토큰)만 열 수 있고, 이 값은 브라우저 저장소에 **주소(출처)별로** 따로 저장됩니다.
홈 화면이 `file://`나 `app://` 같은 다른 주소로 열리면, 사진을 올린 뒤 사이트 결과 페이지로 넘어갔을 때 사이트에는 그 키가 없어 **"Result not found"**가 됩니다.
그래서 앱 안의 파일을 `https://coolpickapp.com/home/` 주소인 것처럼 응답해, 홈과 사이트가 저장소(로그인·게스트 키)를 함께 쓰게 합니다.

### 오프라인에서도 열리는 이유
`https://coolpickapp.com/home/`은 인터넷에 접속하는 주소가 아니라 **앱 안에서 쓰는 이름표**입니다.

1. 새 탭이 `https://coolpickapp.com/home/`을 열려고 하면
2. 앱이 인터넷에 나가기 **전에** 요청을 먼저 받습니다(Android `shouldInterceptRequest` / Electron `protocol.handle`).
3. 주소가 `/home/`으로 시작하면 앱 안 파일을 바로 돌려줍니다 → DNS 조회·서버 접속·인증서 확인이 없어 **인터넷 없이 뜹니다**.
4. `/home/` 밖(검색, 바로가기로 간 사이트, `/api`)만 실제 인터넷으로 나갑니다. 오프라인이면 이것들만 실패합니다.

주의:
- 가로채기는 **첫 탭을 열기 전에** 등록해야 합니다(Android: WebView를 만들 때 `webViewClient` 설정, Electron: `app.whenReady()` 안에서 창을 띄우기 전).
- `/home/`을 가로채지 않고 인터넷에서 받아오게 만들면(아래 Electron ⚠️의 대안) 오프라인에서는 홈이 열리지 않습니다.
- 이 동작은 테스트 도구로 흉내 내어(`/home/`만 빌드 파일로 응답, 나머지 인터넷 차단) 확인했고, 실제 앱에서는 아직 확인 전입니다.

### 흐름
```
[새 탭] https://coolpickapp.com/home/        ← 앱 안 파일로 응답(인터넷 불필요)
   │  사진 접수: POST https://coolpickapp.com/api/analyses   ← 실제 인터넷
   ▼  분석 번호를 받으면 같은 탭에서 이동
https://coolpickapp.com/?result=an_xxx        ← 실제 사이트(apps/web)가 결과 표시
   │  뒤로 가기
   ▼
https://coolpickapp.com/home/                 ← 업로드 칸은 비워진 상태로 돌아옴
```

### Android (WebView) — `androidx.webkit`
```kotlin
// dist/ 내용을 app/src/main/assets/home/ 에 복사
val home = WebViewAssetLoader.AssetsPathHandler(context)
val assetLoader = WebViewAssetLoader.Builder()
    .setDomain("coolpickapp.com")                // 우리 도메인만
    .addPathHandler("/home/") { path ->          // /home/ 아래만 앱 파일, 나머지는 인터넷
        home.handle("home/" + (if (path.isEmpty() || path.endsWith("/")) path + "index.html" else path))
    }
    .build()

webView.settings.javaScriptEnabled = true
webView.settings.domStorageEnabled = true        // localStorage·sessionStorage 필요
webView.webViewClient = object : WebViewClientCompat() {
    override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? =
        assetLoader.shouldInterceptRequest(request.url)   // /home/ 밖이면 null → 인터넷
}
webView.loadUrl("https://coolpickapp.com/home/")
```

### PC (Electron)
```js
// main.js — dist/ 를 앱의 browser-home/ 폴더에 넣는다
const { app, protocol, net } = require('electron')
const path = require('node:path')
const { pathToFileURL } = require('node:url')
const HOME_DIR = path.join(__dirname, 'browser-home')

app.whenReady().then(() => {
  // 탭이 별도 session(partition)을 쓰면 그 session.protocol.handle 에도 똑같이 등록
  protocol.handle('https', (request) => {
    const url = new URL(request.url)
    if (url.origin === 'https://coolpickapp.com' && url.pathname.startsWith('/home/')) {
      const rel = decodeURIComponent(url.pathname.slice('/home/'.length)) || 'index.html'
      const file = path.normalize(path.join(HOME_DIR, rel))
      if (!file.startsWith(HOME_DIR + path.sep)) return new Response('Not found', { status: 404 })
      return net.fetch(pathToFileURL(file).toString())
    }
    return net.fetch(request, { bypassCustomProtocolHandlers: true })   // 나머지는 그대로 인터넷
  })
})
```
> ⚠️ Electron은 `https`를 가로채면 **모든 사이트의 요청**이 이 함수를 거칩니다. 실제 앱에서 ① 일반 사이트 속도, ② 사진 업로드(`POST /api/analyses`, 업로드 진행률)가 정상인지 꼭 확인해 주세요. 문제가 있으면 PC는 "사이트가 `/home/`도 직접 제공"하는 방식으로 바꾸는 것을 같이 검토합니다(이 경우 PC 오프라인에서는 홈이 안 뜸).

### 사이트(서버) 쪽
- `https://coolpickapp.com/` → apps/web(결과 페이지 포함), `/api` → 백엔드(nginx 프록시).
- 앱이 `/home/`을 가로채므로 서버에 `/home/`이 꼭 있을 필요는 없지만, 일반 브라우저로 열었을 때를 위해 같은 빌드를 `/home/`에 올려 두는 것을 권장합니다.

---

## 4. 탭 목록 버튼 연결 (모바일만)

헤더의 탭 버튼(⧉ + 탭 수)은 **창구가 있을 때만** 보입니다. 일반 브라우저에는 창구가 없어 숨겨지고, Electron(사용자 에이전트에 `Electron/`)에서는 창구가 있어도 숨깁니다.
탭 목록 화면은 브라우저 파트가 띄웁니다. 웹은 **탭 수만** 받고 탭 제목·주소는 받지 않습니다.

약속(v1, `src/lib/browser.ts`):

| 이름 | 종류 | 설명 |
|---|---|---|
| `window.coolpickBrowser.openTabList()` | 필수 | 탭 목록 화면 열기 |
| `window.coolpickBrowser.getTabCount()` | 선택 | 열린 탭 수(숫자 또는 Promise). 0 이상의 정수만 반영, 99 초과는 `99+` |
| `coolpick:tab-count` 이벤트 | 선택 | 탭 수가 바뀌면 `window.dispatchEvent(new CustomEvent('coolpick:tab-count', { detail: 4 }))` |

웹은 처음 열 때, 화면이 다시 보일 때(탭 목록에서 돌아올 때), 이벤트를 받을 때 탭 수를 새로 읽습니다.

```kotlin
class CoolPickBridge(private val tabs: TabManager, private val main: Handler) {
    @Volatile var onHome = false   // onPageStarted에서 url이 https://coolpickapp.com/home/ 로 시작하면 true

    @JavascriptInterface fun openTabList() { if (onHome) main.post { tabs.showTabList() } }
    @JavascriptInterface fun getTabCount(): Int = if (onHome) tabs.count else 0
}
webView.addJavascriptInterface(bridge, "coolpickBrowser")

// 탭 수가 바뀌면(홈 화면이 떠 있을 때만)
webView.evaluateJavascript("window.dispatchEvent(new CustomEvent('coolpick:tab-count',{detail:${tabs.count}}))", null)
```
> ⚠️ 보안: `addJavascriptInterface`는 그 WebView에 뜨는 **모든 사이트**에서 부를 수 있습니다. 위처럼 현재 주소가 CoolPick 홈(`https://coolpickapp.com/home/`)일 때만 동작하게 해 주세요.

---

## 5. 오프라인

- 홈 화면은 앱 안 파일이라 **인터넷 없이도 뜹니다**. 바로가기·검색엔진·로그인 상태는 기기 저장소에서 읽습니다.
- 사진 접수 중 연결이 없으면 "You're offline" 팝업이 뜹니다(다른 실패처럼 사진은 삭제).
- 검색·바로가기를 누르면 브라우저의 오프라인 오류 화면이 뜹니다 → **브라우저 파트 담당**.
- Figma BH-M11/D07의 "오프라인 안내 배너 + Submit 끄기"는 **아직 코드에 없습니다**(확정 후 추가).

---

## 6. 저장소 키 (apps/web과 공유)

| 키 | 저장소 | 용도 |
|---|---|---|
| `coolpick.token`, `coolpick.login_id` | localStorage | 로그인(사이트와 공유) |
| `coolpick.guest_key` | sessionStorage | 비회원 분석 주인 확인(탭을 닫으면 삭제) |
| `coolpick.pending_photo` | sessionStorage | 비회원이 결과 화면에서 로그인하면 같은 사진으로 다시 분석 |
| `coolpick.browser.shortcuts` | localStorage | 바로가기(최대 12개, 서버로 보내지 않음) |
| `coolpick.browser.engine` | localStorage | 고른 검색엔진 |

앞의 네 키는 apps/web과 같은 이름이어야 합니다. 브라우저 설정에서 "CoolPick 로그아웃"을 만들 경우 어떻게 지울지는 아래 '남은 협의'를 봐 주세요.

---

## 7. 화면 기능

- **검색창**: 주소(도메인·IPv4, http/https)면 같은 탭에서 그 사이트로, 아니면 고른 검색엔진(Google·Bing·DuckDuckGo)으로 검색. `javascript:`·`data:`·`file:`·`user@host` 같은 주소는 열지 않고 검색어로 다룹니다. 입력 중에는 "Go to …" / "Search … for …" 제안을 보여 줍니다.
- **바로가기**: 처음엔 Amazon·Walmart·Target·eBay·Best Buy. 아이콘은 이름 첫 글자(외부 favicon을 불러오지 않음 — 저장한 사이트가 바깥으로 알려지지 않게).
  - 추가·수정 팝업(버튼으로만 닫힘): 주소 형식·중복 검사, 이름을 비우면 주소에서 만듦.
  - 편집 모드: 끌어서 순서 이동(타일이 포인터를 따라오고 나머지는 미끄러지며 비켜 줌), 키보드 화살표로도 이동, × 삭제 후 5초 되돌리기.
- **헤더**: 모바일은 [탭 버튼] + 비회원 [Sign in][Sign up] / 회원 "Hello, 아이디!"(누르면 마이페이지, 헤더에 로그아웃 없음). PC는 탭 버튼 없음, 회원은 Sign out 표시.
- **사진 분석**: apps/web과 같음(1600px JPEG 변환 후 접수). 접수되면 사이트 결과 페이지로 이동.

---

## 8. 개발

```bash
cd apps/browser-home
npm install
npm run dev        # http://localhost:5174/home/
npm run typecheck
npm run build      # 검사용(CI). 주소 없이도 통과, 가짜 API는 들어가지 않음
```

| 주소 | 설명 |
|---|---|
| `http://localhost:5174/home/` | 기본. 백엔드 주소가 없으면 가짜 API(mock), 결과는 이 페이지 안에서 표시 |
| `…/home/?browser` | 가짜 탭 창구(탭 4개, 누를 때마다 1 증가)로 탭 버튼 확인 |
| `…/home/?mock=food` | 가짜 분석 시나리오: `food`·`cosmetic`·`product`·`medicine`·`unknown`·`ocr_failed`·`timeout`·`not_found`·`empty` |

환경변수(`.env.example`): `VITE_API_BASE_URL`, `VITE_USE_MOCK`(개발 전용, 켠 채 빌드하면 멈춤), `VITE_RESULT_PATH`(비우면 결과를 이 페이지 안에서 표시).

구조:
```
src/
  api/        types · client(fetch/업로드) · index(실제/가짜 선택) · mock
  lib/        search(주소 판별·검색엔진) · shortcuts(바로가기 저장) · browser(탭 창구) · browserMock(개발용)
              resultPage(결과 페이지 주소) · image · recs · storage · nav · auth · consent · validation · allergens
  components/ SearchBar · Shortcuts · Layout(헤더·푸터·탭 버튼) · Result · ui · icons · Legal
  pages/      Home(브라우저 + 업로드) · Auth · MyPage · Recent
legal/        terms · privacy · health-data (팝업 원문, 법률 검토 전 초안)
```

---

## 9. 남은 협의

- **브라우저 파트**
  - `/home/` 경로 확정, 새 탭·홈 버튼 연결
  - Electron `https` 가로채기의 속도·업로드 확인(3장 ⚠️)
  - 브라우저 설정의 "CoolPick 로그아웃": WebView 저장소를 비울지, 웹에 로그아웃 신호를 보내는 약속을 추가할지(후자면 서버 로그아웃까지 처리)
  - iOS 방식(같은 주소로 띄우기 가능 여부)
- **웹(apps/web)**: 결과 화면의 "New upload"·로고가 브라우저 홈이 아니라 사이트 홈으로 감(뒤로 가기는 브라우저 홈) — 바꿀지 결정
- **백엔드**: 같은 주소에서 `/api` 프록시 제공, 약관·처리방침의 `확인 필요` 항목, 민감정보 동의 기록 방법
- 실제 Electron·안드로이드 앱에서는 아직 확인하지 않았습니다(같은 주소로 띄우는 동작은 테스트 도구로 흉내 내어 확인).
