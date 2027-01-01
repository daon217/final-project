// CoolPick 브라우저 앱 안에서 열렸을 때만 쓰는 창구(탭 목록 버튼용).
// 탭 목록 화면은 브라우저 파트가 띄운다. 웹은 "탭 수 표시"와 "탭 목록 열어 달라는 요청"만 한다.
//
// 브라우저 파트와의 약속(v1) — 모바일(안드로이드 WebView, 이후 iOS)만 쓴다
//   window.coolpickBrowser.openTabList(): void              탭 목록 화면 열기(필수)
//   window.coolpickBrowser.getTabCount(): number | Promise<number>   열린 탭 수(선택)
//   탭 수가 바뀌면: window.dispatchEvent(new CustomEvent('coolpick:tab-count', { detail: 4 }))
//     - Android: webView.addJavascriptInterface(obj, "coolpickBrowser") (@JavascriptInterface 메서드),
//       탭 수 변경은 evaluateJavascript로 위 이벤트를 보낸다
// 일반 브라우저(크롬·사파리 등)에는 창구가 없으므로 버튼을 숨긴다.
// PC(Electron) 브라우저는 크롬처럼 탭 줄이 있으므로 탭 버튼을 쓰지 않는다(2027-01-01 결정).
//   → Electron은 openTabList를 넣지 않는다. 혹시 넣더라도 Electron에서는 버튼을 숨긴다.
// 탭 제목·주소는 받지 않는다(방문 기록이 웹으로 넘어오지 않게).
import { useEffect, useState } from 'react'

export type BrowserBridge = {
  openTabList: () => void
  getTabCount?: () => number | Promise<number>
}

declare global {
  interface Window {
    coolpickBrowser?: BrowserBridge
  }
}

export const TAB_COUNT_EVENT = 'coolpick:tab-count'

// 창구는 페이지 스크립트보다 먼저 들어온다(preload·addJavascriptInterface). 그래서 처음 한 번만 확인한다
export function getBrowserBridge(): BrowserBridge | null {
  if (/\bElectron\//.test(navigator.userAgent)) return null // PC 브라우저는 자체 탭 줄을 쓴다
  const bridge = window.coolpickBrowser
  return bridge && typeof bridge.openTabList === 'function' ? bridge : null
}

// 믿을 수 없는 값이 와도 화면이 깨지지 않게 0 이상의 정수만 받는다
function toCount(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 ? Math.floor(value) : null
}

export function useBrowserTabs(): { available: boolean; count: number | null; open: () => void } {
  const [bridge] = useState(getBrowserBridge)
  const [count, setCount] = useState<number | null>(null)

  useEffect(() => {
    if (!bridge) return
    let alive = true
    const read = async () => {
      if (typeof bridge.getTabCount !== 'function') return
      try {
        const n = toCount(await bridge.getTabCount())
        if (alive && n !== null) setCount(n)
      } catch {
        // 탭 수를 못 읽어도 버튼은 그대로 쓴다
      }
    }
    const onCount = (e: Event) => {
      const n = toCount((e as CustomEvent).detail)
      if (n !== null) setCount(n)
    }
    // 탭 목록에서 돌아오면(탭을 닫았을 수 있음) 다시 읽는다
    const onVisible = () => {
      if (document.visibilityState === 'visible') void read()
    }
    void read()
    window.addEventListener(TAB_COUNT_EVENT, onCount)
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      alive = false
      window.removeEventListener(TAB_COUNT_EVENT, onCount)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [bridge])

  const open = () => {
    try {
      bridge?.openTabList()
    } catch {
      // 브라우저 쪽 오류는 화면에 영향을 주지 않는다
    }
  }

  return { available: bridge !== null, count, open }
}
