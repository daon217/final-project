// 검색창: 주소면 그 사이트로, 아니면 고른 검색엔진으로 검색한다.
// http·https 주소만 연다. javascript:, data:, file: 같은 주소는 열지 않고 검색어로 다룬다.

export type EngineId = 'google' | 'bing' | 'duckduckgo'
export type Engine = { id: EngineId; name: string; letter: string; search: (q: string) => string }

export const ENGINES: Engine[] = [
  { id: 'google', name: 'Google', letter: 'G', search: (q) => `https://www.google.com/search?q=${encodeURIComponent(q)}` },
  { id: 'bing', name: 'Bing', letter: 'B', search: (q) => `https://www.bing.com/search?q=${encodeURIComponent(q)}` },
  { id: 'duckduckgo', name: 'DuckDuckGo', letter: 'D', search: (q) => `https://duckduckgo.com/?q=${encodeURIComponent(q)}` },
]

const ENGINE_KEY = 'coolpick.browser.engine'

export function engineById(id: string | null): Engine {
  return ENGINES.find((e) => e.id === id) ?? ENGINES[0]
}

// 고른 검색엔진은 이 기기에 저장한다(기본 Google)
export function loadEngine(): Engine {
  try {
    return engineById(localStorage.getItem(ENGINE_KEY))
  } catch {
    return ENGINES[0]
  }
}

export function saveEngine(id: EngineId) {
  try {
    localStorage.setItem(ENGINE_KEY, id)
  } catch {
    // 저장하지 못해도 이번 방문 동안은 바뀐 엔진을 쓴다
  }
}

const MAX_URL = 2048
// 점으로 나뉜 이름(예: amazon.com, shop.example.co.uk). 끝은 글자 2자 이상 또는 xn-- 국제 도메인
const DOMAIN = /^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:[a-z]{2,63}|xn--[a-z0-9-]{2,59})$/i
const IPV4 = /^(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)$/

// 입력이 웹 주소이면 열 수 있는 주소를, 아니면 null(= 검색)을 돌려준다
export function toWebUrl(input: string): string | null {
  const s = input.trim()
  if (!s || s.length > MAX_URL || /\s/.test(s)) return null
  const hasScheme = /^[a-z][a-z0-9+.-]*:\/\//i.test(s)
  if (hasScheme && !/^https?:\/\//i.test(s)) return null
  if (!hasScheme) {
    // 주소창에 흔히 치는 형태만 주소로 본다: 도메인 또는 IPv4, 뒤에 포트·경로 가능
    const host = s.split(/[/?#]/)[0].replace(/:\d{1,5}$/, '')
    if (!DOMAIN.test(host) && !IPV4.test(host)) return null
    if (/^[a-z][a-z0-9+.-]*:/i.test(s) && !/^[^/?#]+:\d{1,5}([/?#]|$)/.test(s)) return null // javascript:… 등
  }
  let url: URL
  try {
    url = new URL(hasScheme ? s : `https://${s}`)
  } catch {
    return null
  }
  if (url.protocol !== 'https:' && url.protocol !== 'http:') return null
  if (!url.hostname || url.username || url.password) return null // user@evil.com 같은 속임수 주소는 열지 않음
  return url.toString()
}

export type Destination = { kind: 'url' | 'search'; href: string }

export function resolveInput(input: string, engine: Engine): Destination | null {
  const q = input.trim()
  if (!q) return null
  const url = toWebUrl(q)
  return url ? { kind: 'url', href: url } : { kind: 'search', href: engine.search(q) }
}

// 화면에 보여 줄 짧은 주소: https://www. 와 끝의 / 를 뺀다
export function displayUrl(href: string): string {
  try {
    const u = new URL(href)
    const path = u.pathname === '/' ? '' : u.pathname
    return `${u.host.replace(/^www\./, '')}${path}${u.search}`
  } catch {
    return href
  }
}

// 브라우저 앱의 같은 탭에서 연다(홈 화면이 그 사이트로 바뀜)
export function openUrl(href: string) {
  window.location.assign(href)
}
