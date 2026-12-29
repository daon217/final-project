// 화면은 이 파일의 함수만 부른다. VITE_API_BASE_URL이 없거나 VITE_USE_MOCK=true면 가짜 API를 쓴다.
import { API_BASE, request, upload } from './client'
import * as mock from './mock'
import type { Accepted, Allergies, Analysis, BodyInfo, RecentItem } from './types'

export const USE_MOCK = import.meta.env.VITE_USE_MOCK === 'true' || !API_BASE

const real = {
  submitAnalysis(image: Blob, onProgress: (r: number) => void) {
    const form = new FormData()
    form.append('request_key', crypto.randomUUID())
    form.append('image', image, 'photo.jpg')
    return upload<Accepted>('/analyses', form, onProgress)
  },
  getAnalysis: (id: string) => request<Analysis>('GET', `/analyses/${encodeURIComponent(id)}`),
  // TODO(backend): 중복 확인 API는 새 명세에 없음. 경로는 백엔드와 확정 필요
  checkLoginId: (loginId: string) =>
    request<{ available: boolean }>('GET', `/v2/auth/login-id-availability?login_id=${encodeURIComponent(loginId)}`, { auth: false }),
  signup: (loginId: string, password: string) =>
    request<{ user_id: string }>('POST', '/v2/auth/signup', {
      auth: false,
      json: { login_id: loginId, password, consent_version: CONSENT_VERSION, consent_accepted: true },
    }),
  login: (loginId: string, password: string) =>
    request<{ token: string }>('POST', '/v2/auth/login', { auth: false, json: { login_id: loginId, password } }),
  logout: () => request<void>('POST', '/v2/auth/logout'),
  deleteMe: (currentPassword: string) => request<void>('DELETE', '/me', { json: { current_password: currentPassword } }),
  // TODO(backend): 비밀번호 변경·신체 정보·최근 추천 API는 백엔드가 추가 예정. 경로는 임시
  changePassword: (currentPassword: string, newPassword: string) =>
    request<void>('PATCH', '/me/password', { json: { current_password: currentPassword, new_password: newPassword } }),
  getMyAllergies: () => request<Allergies>('GET', '/me/allergies'),
  putMyAllergies: (allergies: string[] | null) => request<Allergies>('PUT', '/me/allergies', { json: { allergies: allergies ?? [] } }),
  getBodyInfo: () => request<BodyInfo>('GET', '/me/body'),
  putBodyInfo: (body: BodyInfo) => request<BodyInfo>('PUT', '/me/body', { json: body }),
  getRecent: () => request<RecentItem[]>('GET', '/me/recommendations'),
}

export const CONSENT_VERSION = '2026-12-28'

const base: typeof real = USE_MOCK ? mock : real

// 화장품은 일반 상품으로 본다(2026-12-29 팀 결정). 서버가 cosmetic을 주더라도 화면에서는 product로 처리
function asProduct<T extends { domain: string }>(x: T): T {
  return x.domain === 'cosmetic' ? { ...x, domain: 'product' } : x
}

function normalize(a: Analysis): Analysis {
  if (a.state !== 'completed') return a
  return {
    ...a,
    product: asProduct(a.product),
    alternatives: a.alternatives.map((alt) => ({ ...alt, product: asProduct(alt.product) })),
  }
}

export const api: typeof real = {
  ...base,
  getAnalysis: async (id: string) => normalize(await base.getAnalysis(id)),
}
