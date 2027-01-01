// 개발용 가짜 브라우저 창구. npm run dev에서 주소에 ?browser 를 붙이면 켜진다(빌드에는 들어가지 않음).
// 탭 목록 버튼을 누를 때마다 탭 수를 1 늘려 이벤트가 화면에 반영되는지 확인할 수 있다.
import { TAB_COUNT_EVENT } from './browser'

export function installMockBrowserBridge() {
  let tabs = 4
  window.coolpickBrowser = {
    getTabCount: () => Promise.resolve(tabs),
    openTabList: () => {
      console.info('[mock browser] openTabList')
      tabs += 1
      window.dispatchEvent(new CustomEvent(TAB_COUNT_EVENT, { detail: tabs }))
    },
  }
}
