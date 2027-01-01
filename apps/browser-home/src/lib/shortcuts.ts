// 바로가기: 이 기기(localStorage)에만 저장하고 서버로 보내지 않는다.
// 아이콘은 이름 첫 글자로 그린다. 사이트 로고(favicon)를 외부에서 불러오면 저장한 사이트가 바깥으로 알려지므로 쓰지 않는다.
import { useCallback, useEffect, useState } from 'react'
import { toWebUrl } from './search'

export type Shortcut = { id: string; name: string; url: string }

export const MAX_SHORTCUTS = 12
export const NAME_MAX = 40
const KEY = 'coolpick.browser.shortcuts'

// 처음 방문했을 때의 기본 바로가기(미국 쇼핑몰)
const DEFAULTS: Omit<Shortcut, 'id'>[] = [
  { name: 'Amazon', url: 'https://www.amazon.com/' },
  { name: 'Walmart', url: 'https://www.walmart.com/' },
  { name: 'Target', url: 'https://www.target.com/' },
  { name: 'eBay', url: 'https://www.ebay.com/' },
  { name: 'Best Buy', url: 'https://www.bestbuy.com/' },
]

const newId = () => (typeof crypto.randomUUID === 'function' ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`)
const withIds = (list: Omit<Shortcut, 'id'>[]) => list.map((s) => ({ ...s, id: newId() }))

// 저장된 값이 망가졌거나 손으로 고쳐졌어도 안전한 항목만 쓴다
function parse(raw: string | null): Shortcut[] | null {
  if (raw === null) return null
  try {
    const data: unknown = JSON.parse(raw)
    if (!Array.isArray(data)) return null
    const list: Shortcut[] = []
    for (const item of data) {
      if (!item || typeof item !== 'object') continue
      const { id, name, url } = item as Record<string, unknown>
      const safe = typeof url === 'string' ? toWebUrl(url) : null
      if (typeof name !== 'string' || !safe) continue
      list.push({ id: typeof id === 'string' && id ? id : newId(), name: name.trim().slice(0, NAME_MAX) || siteName(safe), url: safe })
      if (list.length === MAX_SHORTCUTS) break
    }
    return list
  } catch {
    return null
  }
}

export function loadShortcuts(): Shortcut[] {
  try {
    return parse(localStorage.getItem(KEY)) ?? withIds(DEFAULTS)
  } catch {
    return withIds(DEFAULTS)
  }
}

function saveShortcuts(list: Shortcut[]) {
  try {
    localStorage.setItem(KEY, JSON.stringify(list))
  } catch {
    // 저장 공간이 없으면 이번 방문 동안만 유지
  }
}

// 주소에서 사이트 이름을 만든다. 예: https://www.bestbuy.com/ → Bestbuy
export function siteName(url: string): string {
  try {
    const parts = new URL(url).hostname.replace(/^www\./, '').split('.')
    const name = parts.length >= 2 ? parts[parts.length - 2] : parts[0]
    return name.charAt(0).toUpperCase() + name.slice(1)
  } catch {
    return url
  }
}

export function initial(name: string): string {
  const ch = Array.from(name.trim())[0] ?? '?'
  return ch.toUpperCase()
}

// 같은 사이트인지: www·끝의 /·http/https 차이는 무시
function siteKey(url: string): string {
  try {
    const u = new URL(url)
    return `${u.hostname.replace(/^www\./, '')}${u.port ? `:${u.port}` : ''}${u.pathname.replace(/\/+$/, '')}${u.search}`.toLowerCase()
  } catch {
    return url.toLowerCase()
  }
}

export function isDuplicate(list: Shortcut[], url: string, exceptId?: string): boolean {
  const key = siteKey(url)
  return list.some((s) => s.id !== exceptId && siteKey(s.url) === key)
}

export function move<T>(list: T[], from: number, to: number): T[] {
  if (from === to || from < 0 || to < 0 || from >= list.length || to >= list.length) return list
  const next = [...list]
  const [item] = next.splice(from, 1)
  next.splice(to, 0, item)
  return next
}

// 화면에서 쓰는 상태. 바뀔 때마다 저장하고, 다른 탭에서 바꾸면 따라간다
export function useShortcuts() {
  const [items, setItems] = useState<Shortcut[]>(loadShortcuts)

  const update = useCallback((fn: (list: Shortcut[]) => Shortcut[]) => {
    setItems((list) => {
      const next = fn(list)
      if (next !== list) saveShortcuts(next)
      return next
    })
  }, [])

  useEffect(() => {
    const onStorage = (e: StorageEvent) => {
      if (e.key === KEY) setItems(parse(e.newValue) ?? withIds(DEFAULTS))
    }
    window.addEventListener('storage', onStorage)
    return () => window.removeEventListener('storage', onStorage)
  }, [])

  return { items, update, newId }
}
