import type { Alternative, AlternativeProduct, Domain } from '../api/types'

export const MAX_PER_SECTION = 3

// 서버가 준 한 목록(최대 10개)을 Top recs / Used recs로 나눈다.
// - 품절·판매 종료는 숨김, 판매 상태 unknown은 표시
// - condition unknown은 Top recs
// - 식품만 중고를 보여 주지 않음
// - 순서는 서버 순서 그대로, 칸마다 최대 3개
export function splitRecommendations(alternatives: Alternative[], domain: Domain) {
  const visible = alternatives.map((a) => a.product).filter((p) => p.availability !== 'out_of_stock' && p.availability !== 'ended')
  const top = visible.filter((p) => p.condition !== 'used').slice(0, MAX_PER_SECTION)
  const showUsed = domain !== 'food'
  const used = showUsed ? visible.filter((p) => p.condition === 'used').slice(0, MAX_PER_SECTION) : null
  return { top, used }
}

const KNOWN_SELLERS: Record<string, string> = {
  'amazon.com': 'Amazon',
  'ebay.com': 'eBay',
  'walmart.com': 'Walmart',
  'target.com': 'Target',
  'bestbuy.com': 'Best Buy',
  'costco.com': 'Costco',
  'cvs.com': 'CVS',
  'walgreens.com': 'Walgreens',
  'sephora.com': 'Sephora',
  'ulta.com': 'Ulta Beauty',
  'wholefoodsmarket.com': 'Whole Foods Market',
  'kroger.com': 'Kroger',
  'iherb.com': 'iHerb',
  'etsy.com': 'Etsy',
  'mercari.com': 'Mercari',
  'poshmark.com': 'Poshmark',
}

// 판매처 필드가 없으면 링크 주소에서 이름을 뽑는다. 예: www.amazon.com → Amazon
export function sellerOf(p: AlternativeProduct): string | null {
  if (p.seller) return p.seller
  if (!p.url) return null
  let host: string
  try {
    host = new URL(p.url).hostname.toLowerCase().replace(/^www\./, '')
  } catch {
    return null
  }
  const known = Object.keys(KNOWN_SELLERS).find((d) => host === d || host.endsWith(`.${d}`))
  if (known) return KNOWN_SELLERS[known]
  const parts = host.split('.')
  const name = parts.length >= 2 ? parts[parts.length - 2] : parts[0]
  return name.charAt(0).toUpperCase() + name.slice(1)
}

export function formatPrice(price: string): string {
  const n = Number(price)
  return Number.isFinite(n) ? `$${n.toFixed(2)}` : `$${price}`
}

// http(s) 링크만 연다
export function safeUrl(url: string | null): string | null {
  if (!url) return null
  try {
    const u = new URL(url)
    return u.protocol === 'https:' || u.protocol === 'http:' ? u.toString() : null
  } catch {
    return null
  }
}
