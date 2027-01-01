import { useEffect, useState } from 'react'
import { api } from '../api'
import type { AlternativeProduct, RecentItem } from '../api/types'
import { InfoOutlineIcon } from '../components/icons'
import { BackLink, Page } from '../components/Layout'
import { RecCard } from '../components/Result'
import { Banner } from '../components/ui'
import { useAuth } from '../lib/auth'
import { navigate } from '../lib/nav'

// 추천 상품 단위, 같은 상품은 최신 한 번만, 날짜별로 묶기(시간은 표시하지 않음)
// alternative가 null이면 카드를 만들지 않는다. 품절·판매 종료는 숨긴다
function localDay(iso: string) {
  const d = new Date(iso)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

function groupByDate(items: RecentItem[]) {
  const sorted = [...items].sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))
  const seen = new Set<string>()
  const groups = new Map<string, AlternativeProduct[]>()
  for (const item of sorted) {
    const p = item.alternative?.product
    if (!p || seen.has(p.product_id)) continue
    if (p.availability === 'out_of_stock' || p.availability === 'ended') continue
    seen.add(p.product_id)
    const day = localDay(item.created_at)
    const list = groups.get(day) ?? []
    list.push(p)
    groups.set(day, list)
  }
  return [...groups.entries()]
}

function formatDate(day: string) {
  const [y, m, d] = day.split('-').map(Number)
  return new Date(y, m - 1, d).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })
}

export function Recent() {
  const { handleAuthError } = useAuth()
  const [items, setItems] = useState<RecentItem[] | null>(null)
  const [error, setError] = useState(false)

  useEffect(() => {
    api.getRecent().then(setItems, (err) => {
      if (!handleAuthError(err)) setError(true)
    })
  }, [handleAuthError])

  const groups = items ? groupByDate(items) : []
  const allergiesChanged = items?.some((i) => i.allergies_changed) ?? false

  return (
    <Page width="form">
      <BackLink label="Home" onClick={() => navigate({ view: 'home' })} />
      <h1 className="page-title">Recent recommendations</h1>
      {error && <Banner kind="error">Something went wrong. Please try again.</Banner>}
      {allergiesChanged && <Banner kind="info">Your allergies changed. Analyze again.</Banner>}
      {items === null && !error && <p className="muted">Loading…</p>}
      {items && groups.length === 0 && (
        <div className="rec-empty">
          <InfoOutlineIcon size={24} />
          <p>No recommendations found</p>
        </div>
      )}
      {groups.map(([day, list]) => (
        <section key={day} className="recent-group" aria-label={formatDate(day)}>
          <h2 className="recent-group__date">{formatDate(day)}</h2>
          <ul className="rec-list">
            {list.map((p) => (
              <li key={p.product_id}>
                <RecCard product={p} />
              </li>
            ))}
          </ul>
        </section>
      ))}
    </Page>
  )
}
