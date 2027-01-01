// 사진을 접수하면 결과는 CoolPick 사이트의 결과 페이지(?result=<분석번호>)에서 본다.
// 브라우저 앱이 이 홈 화면을 사이트와 같은 주소(예: https://coolpickapp.com/home/)로 띄우므로
// 게스트 키·로그인이 사이트와 공유되어 사이트가 그 분석을 열 수 있다(방법 A).
//
// VITE_RESULT_PATH: 같은 사이트 안의 결과 페이지 경로(예: "/"). 반드시 "/"로 시작하는 경로만 받는다
//   - 다른 주소(https://다른곳)로는 보내지 않는다: 출처가 달라지면 결과를 열 수 없고, 분석번호가 바깥으로 나가기 때문
//   - 비워 두면(개발 기본값) 지금처럼 이 페이지 안에서 결과를 보여 준다
const RESULT_PATH: string = import.meta.env.VITE_RESULT_PATH ?? ''

export const OPENS_SITE_RESULT = /^\/(?!\/)[\w./-]*$/.test(RESULT_PATH)

export function resultPageUrl(analysisId: string): string {
  const url = new URL(RESULT_PATH, location.origin)
  url.search = ''
  url.hash = ''
  url.searchParams.set('result', analysisId)
  return url.toString()
}
