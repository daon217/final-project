import { useEffect, useState } from 'react'
import { api } from '../api'
import type { RecentItem } from '../api/types'
import { InfoOutlineIcon } from '../components/icons'
import { BackLink, Page } from '../components/Layout'
import { RecCard } from '../components/Result'
import { Banner } from '../components/ui'
import { useAuth } from '../lib/auth'
import { navigate } from '../lib/nav'

// 상품 단위, 같은 상품은 최신 한 번만, 날짜별로 묶기(시간은 표시하지 않음)
function groupByDate(items: RecentItem[]) {
  const sorted = [...items].sort((a, b) => b.analyzed_on.localeCompare(a.analyzed_on))
  const seen = new Set<string>()
  const groups = new Map<string, RecentItem[]>()
  for (const item of sorted) {
    if (seen.has(item.product.product_id)) continue
    if (item.product.availability === 'out_of_stock' || item.product.availability === 'ended') continue
    seen.add(item.product.product_id)
    const list = groups.get(item.analyzed_on) ?? []
    list.push(item)
    groups.set(item.analyzed_on, list)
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

  return (
    <Page width="form">
      <BackLink label="Home" onClick={() => navigate({ view: 'home' })} />
      <h1 className="page-title">Recent recommendations</h1>
      {error && <Banner kind="error">Something went wrong. Please try again.</Banner>}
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
            {list.map((item) => (
              <li key={item.product.product_id}>
                <RecCard product={item.product} />
              </li>
            ))}
          </ul>
        </section>
      ))}
    </Page>
  )
}
