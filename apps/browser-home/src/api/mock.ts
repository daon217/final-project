// 서버 주소가 생기기 전까지 쓰는 가짜 API. 실제 API와 같은 모양으로 응답한다.
// 개발용 시나리오: 주소에 ?mock=food|cosmetic|product|medicine|unknown|ocr_failed|timeout|not_found|empty
//   cosmetic: 일반 상품 + 우유 경고 / product: 일반 상품, 경고 없음 / medicine: 약(food) + 우유 경고 / unknown: 종류 모름 + 땅콩 경고
import { ApiError } from './client'
import type { Accepted, Allergies, Alternative, Analysis, BodyInfo, Domain, IngredientStatus, RecentItem } from './types'
import { getToken } from '../lib/storage'

const USERS = 'coolpick.mock.users'
const ANALYSES = 'coolpick.mock.analyses'
const RUN_MS = 2500

type MockUser = { password: string; allergies: string[] | null; body: BodyInfo }
type MockAnalysis = { id: string; owner: string; scenario: string; created: number; allergies: string[] | null }

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))
const read = <T,>(key: string, fallback: T): T => JSON.parse(localStorage.getItem(key) ?? 'null') ?? fallback
const write = (key: string, value: unknown) => localStorage.setItem(key, JSON.stringify(value))
const users = () => read<Record<string, MockUser>>(USERS, {})
const fail = (status: number, code: string, message: string): never => {
  throw new ApiError(status, code, message, status >= 500, null)
}

function currentUser(): string | null {
  const token = getToken()
  return token?.startsWith('mock-') ? token.slice(5) : null
}

function requireUser(): string {
  const id = currentUser()
  if (!id || !users()[id]) fail(401, 'AUTH_REQUIRED', 'Sign in again.')
  return id as string
}

function scenario(): string {
  return new URLSearchParams(location.search).get('mock') ?? 'food'
}

export async function submitAnalysis(_image: Blob, onProgress: (r: number) => void): Promise<Accepted> {
  for (let i = 1; i <= 5; i++) {
    await sleep(150)
    onProgress(i / 5)
  }
  const uid = currentUser()
  const owner = uid ?? 'guest'
  const all = read<Record<string, MockAnalysis>>(ANALYSES, {})
  const id = `an_${crypto.randomUUID().replace(/-/g, '').slice(0, 22)}`
  all[id] = { id, owner, scenario: scenario(), created: Date.now(), allergies: uid ? users()[uid]?.allergies ?? null : null }
  write(ANALYSES, all)
  return { analysis_id: id, state: 'queued', status_url: `/analyses/${id}` }
}

const product = (n: number, condition: 'new' | 'used', domain: Domain, url: string | null = 'https://www.amazon.com/dp/B0EXAMPLE'): Alternative => ({
  product: {
    product_id: `p_${condition}_${n}`,
    name: `Product name goes here, up to two lines ${n}`,
    domain,
    price: (9.99 + n * 3).toFixed(2),
    currency: 'USD',
    condition,
    availability: n === 4 ? 'out_of_stock' : 'available',
    url: n === 3 && condition === 'used' ? null : url,
    image_url: null,
    price_observed_at: '2026-12-28T08:00:00Z',
  },
  reason: 'not shown',
  allergy: { profile_saved: true, ingredient_status: 'complete', applied: [], unsupported: [], results: [] },
})

export async function getAnalysis(id: string): Promise<Analysis> {
  await sleep(120)
  const a = read<Record<string, MockAnalysis>>(ANALYSES, {})[id]
  const owner = currentUser() ?? 'guest'
  if (!a || a.owner !== owner || a.scenario === 'not_found') return fail(404, 'NOT_FOUND', 'Not found.')
  const base = { analysis_id: id, owner_type: owner === 'guest' ? 'guest' : 'member', created_at: new Date(a.created).toISOString() } as const
  const none = { product: null, allergy: null, alternatives: [] as [], allergy_excluded: null }
  if (Date.now() - a.created < RUN_MS) return { ...base, state: 'running', error: null, ...none }
  if (a.scenario === 'ocr_failed' || a.scenario === 'timeout') {
    const code = a.scenario === 'ocr_failed' ? 'OCR_FAILED' : 'TIMEOUT'
    return { ...base, state: 'failed', error: { code, message: 'Analysis failed. Allergens were not checked.', retryable: code === 'TIMEOUT' }, ...none }
  }

  type Spec = { name: string; domain: Domain; medicine: boolean; hits: string[]; status: IngredientStatus }
  const specs: Record<string, Spec> = {
    food: { name: 'Organic Peanut Bar', domain: 'food', medicine: false, hits: ['milk', 'peanut', 'soybean'], status: 'complete' },
    cosmetic: { name: 'Daily Moisturizing Lotion', domain: 'product', medicine: false, hits: ['milk'], status: 'complete' },
    product: { name: 'Wireless Earbuds X2', domain: 'product', medicine: false, hits: [], status: 'not_applicable' },
    medicine: { name: 'Cold & Flu Relief Tablets', domain: 'food', medicine: true, hits: ['milk'], status: 'partial' },
    unknown: { name: 'Creamy Peanut Butter', domain: 'unknown', medicine: false, hits: ['peanut'], status: 'partial' },
  }
  const spec = specs[a.scenario] ?? specs.food
  const { domain, medicine } = spec
  const applied = a.allergies ?? []
  const hits = new Set(spec.hits)
  // 저장한 알레르기마다 결과가 하나씩 온다
  const results = applied
    .map((code) => ({
      allergen: code,
      evidence: hits.has(code) ? ('contains' as const) : spec.status === 'complete' ? ('not_detected' as const) : ('unknown' as const),
      basis: [],
      message: '',
    }))
  const alternatives =
    a.scenario === 'empty' || medicine
      ? []
      : [1, 2, 3, 4].map((n) => product(n, 'new', domain)).concat([1, 2, 3].map((n) => product(n, 'used', domain, 'https://www.ebay.com/itm/123')))

  return {
    ...base,
    state: 'completed',
    product: { name: spec.name, domain, medicine },
    allergy: {
      profile_saved: a.allergies !== null,
      ingredient_status: spec.status,
      applied,
      unsupported: [],
      results,
    },
    alternatives,
    allergy_excluded: null,
    error: null,
  }
}

export async function checkLoginId(loginId: string): Promise<{ available: boolean }> {
  await sleep(300)
  return { available: !users()[loginId.toLowerCase()] && loginId.toLowerCase() !== 'coolpick' }
}

export async function signup(loginId: string, password: string, birthDate: string): Promise<{ user_id: string }> {
  await sleep(300)
  const all = users()
  const id = loginId.toLowerCase()
  if (all[id]) fail(409, 'LOGIN_ID_TAKEN', 'This ID is already taken.')
  const [y, m, d] = birthDate.split('-').map(Number)
  const now = new Date()
  const age = now.getFullYear() - y - (now.getMonth() + 1 < m || (now.getMonth() + 1 === m && now.getDate() < d) ? 1 : 0)
  if (age < 13) fail(403, 'AGE_RESTRICTED', 'You must be at least 13 to sign up.')
  all[id] = { password, allergies: null, body: { height_in: null, weight_lb: null, shoe_size_us: null } }
  write(USERS, all)
  return { user_id: `m_${id}` }
}

export async function login(loginId: string, password: string): Promise<{ token: string }> {
  await sleep(300)
  const id = loginId.toLowerCase()
  const u = users()[id]
  if (!u || u.password !== password) fail(401, 'INVALID_CREDENTIALS', 'Incorrect ID or password.')
  return { token: `mock-${id}` }
}

export async function logout(): Promise<void> {
  await sleep(100)
}

export async function deleteMe(currentPassword: string): Promise<void> {
  await sleep(300)
  const id = requireUser()
  const all = users()
  if (all[id].password !== currentPassword) fail(403, 'INVALID_CREDENTIALS', 'Incorrect password.')
  delete all[id]
  write(USERS, all)
}

export async function changePassword(currentPassword: string, newPassword: string): Promise<void> {
  await sleep(300)
  const id = requireUser()
  const all = users()
  if (all[id].password !== currentPassword) fail(403, 'INVALID_CREDENTIALS', 'Incorrect password.')
  if (newPassword === currentPassword) fail(422, 'VALIDATION_FAILED', 'New password must be different.')
  all[id].password = newPassword
  write(USERS, all)
}

export async function getMyAllergies(): Promise<Allergies> {
  await sleep(150)
  const u = users()[requireUser()]
  return { owner_type: 'member', saved: u.allergies !== null, allergies: u.allergies ?? [], unsupported: [], updated_at: null }
}

export async function putMyAllergies(allergies: string[] | null): Promise<Allergies> {
  await sleep(200)
  const id = requireUser()
  const all = users()
  all[id].allergies = allergies
  write(USERS, all)
  return { owner_type: 'member', saved: allergies !== null, allergies: allergies ?? [], unsupported: [], updated_at: new Date().toISOString() }
}

export async function getBodyInfo(): Promise<BodyInfo> {
  await sleep(150)
  return users()[requireUser()].body
}

export async function putBodyInfo(body: BodyInfo): Promise<BodyInfo> {
  await sleep(200)
  const id = requireUser()
  const all = users()
  all[id].body = body
  write(USERS, all)
  return body
}

export async function deleteHistory(): Promise<void> {
  await sleep(200)
  requireUser() // 가짜 최근 추천은 고정 예시라 지울 것이 없다
}

export async function getRecent(): Promise<RecentItem[]> {
  await sleep(200)
  requireUser()
  const at = (days: number) => new Date(Date.now() - days * 86400000).toISOString()
  const scanned = (name: string, domain: Domain) => ({ name, domain, medicine: false })
  return [
    { analysis_id: 'an_r1', created_at: at(0), product: scanned('Organic Peanut Bar', 'food'), alternative: product(1, 'new', 'food'), allergies_changed: false },
    { analysis_id: 'an_r2', created_at: at(0), product: scanned('Wireless Earbuds X2', 'product'), alternative: product(2, 'used', 'product', 'https://www.ebay.com/itm/1'), allergies_changed: false },
    { analysis_id: 'an_r3', created_at: at(1), product: scanned('Chocolate Cookies', 'food'), alternative: null, allergies_changed: true },
    { analysis_id: 'an_r4', created_at: at(2), product: scanned('Daily Moisturizing Lotion', 'product'), alternative: product(3, 'new', 'product', 'https://www.target.com/p/1'), allergies_changed: false },
  ]
}
