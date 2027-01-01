// URL 하나로 도는 앱의 간단한 화면 이동. 주소의 쿼리만 바꾼다.
//   ?result=<분석번호>  결과 화면(새로고침하면 복원)
//   ?view=signin|signup|recent|mypage|mypage-allergies|mypage-body|mypage-consent|mypage-password|mypage-delete
//   &next=recent|reanalyze  로그인 후 이동할 곳
import { useEffect, useState } from 'react'

export type View =
  | 'home'
  | 'signin'
  | 'signup'
  | 'recent'
  | 'mypage'
  | 'mypage-allergies'
  | 'mypage-body'
  | 'mypage-consent'
  | 'mypage-password'
  | 'mypage-delete'

export type Route = { view: View; result: string | null; next: string | null; mock: string | null }

const VIEWS: View[] = ['signin', 'signup', 'recent', 'mypage', 'mypage-allergies', 'mypage-body', 'mypage-consent', 'mypage-password', 'mypage-delete']

export function readRoute(): Route {
  const q = new URLSearchParams(location.search)
  const v = q.get('view') as View | null
  return {
    view: v && VIEWS.includes(v) ? v : 'home',
    result: q.get('result'),
    next: q.get('next'),
    mock: q.get('mock'),
  }
}

const listeners = new Set<() => void>()

export function navigate(to: { view?: View; result?: string | null; next?: string | null }, opts: { replace?: boolean } = {}) {
  const q = new URLSearchParams()
  const mock = new URLSearchParams(location.search).get('mock') // 개발용 시나리오 유지
  if (to.view && to.view !== 'home') q.set('view', to.view)
  if (to.result) q.set('result', to.result)
  if (to.next) q.set('next', to.next)
  if (mock) q.set('mock', mock)
  const search = q.toString()
  const url = `${location.pathname}${search ? `?${search}` : ''}`
  if (opts.replace) history.replaceState(null, '', url)
  else history.pushState(null, '', url)
  window.scrollTo(0, 0)
  listeners.forEach((l) => l())
}

export function useRoute(): Route {
  const [route, setRoute] = useState(readRoute)
  useEffect(() => {
    const update = () => setRoute(readRoute())
    listeners.add(update)
    window.addEventListener('popstate', update)
    return () => {
      listeners.delete(update)
      window.removeEventListener('popstate', update)
    }
  }, [])
  return route
}
