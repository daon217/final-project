// 화면은 이 파일의 함수만 부른다. VITE_API_BASE_URL이 없거나 VITE_USE_MOCK=true면 가짜 API를 쓴다.
import { API_BASE, request, upload } from './client'
import * as mock from './mock'
import type { Accepted, Allergies, Analysis, BodyInfo, RecentItem } from './types'

export const USE_MOCK = import.meta.env.DEV && (import.meta.env.VITE_USE_MOCK === 'true' || !API_BASE)

export const CONSENT_VERSION = '2026-12-30'

const real = {
  submitAnalysis(image: Blob, onProgress: (r: number) => void) {
    const form = new FormData()
    form.append('request_key', crypto.randomUUID())
    form.append('image', image, 'photo.jpg')
    return upload<Accepted>('/analyses', form, onProgress)
  },
  getAnalysis: (id: string) => request<Analysis>('GET', `/analyses/${encodeURIComponent(id)}`),
  checkLoginId: (loginId: string) =>
    request<{ available: boolean }>('GET', `/v2/auth/login-id-availability?login_id=${encodeURIComponent(loginId)}`, { auth: false }),
  // birthDate: "YYYY-MM-DD". 만 13세 미만이면 403 AGE_RESTRICTED
  signup: (loginId: string, password: string, birthDate: string) =>
    request<{ user_id: string }>('POST', '/v2/auth/signup', {
      auth: false,
      json: { login_id: loginId, password, consent_version: CONSENT_VERSION, consent_accepted: true, birth_date: birthDate },
    }),
  login: (loginId: string, password: string) =>
    request<{ token: string }>('POST', '/v2/auth/login', { auth: false, json: { login_id: loginId, password } }),
  logout: () => request<void>('POST', '/v2/auth/logout'),
  deleteMe: (currentPassword: string) => request<void>('DELETE', '/me', { json: { current_password: currentPassword } }),
  changePassword: (currentPassword: string, newPassword: string) =>
    request<void>('PATCH', '/v2/me/password', {
      json: { current_password: currentPassword, new_password: newPassword, new_password_confirmation: newPassword },
    }),
  getMyAllergies: () => request<Allergies>('GET', '/me/allergies'),
  putMyAllergies: (allergies: string[] | null) => request<Allergies>('PUT', '/me/allergies', { json: { allergies: allergies ?? [] } }),
  getBodyInfo: () => request<BodyInfo>('GET', '/me/body'),
  putBodyInfo: (body: BodyInfo) => request<BodyInfo>('PUT', '/me/body', { json: body }),
  deleteHistory: () => request<void>('POST', '/v2/me/data-deletions', { json: { scope: 'history' } }),
  getRecent: () => request<RecentItem[]>('GET', '/v2/me/analyses?limit=20'),
}

export const api: typeof real = USE_MOCK ? mock : real
