// 민감정보(알레르기·신체 정보) 동의는 프론트에서 관리한다(서버에 따로 기록하지 않음).
// 기기를 바꾸면 기록이 없으므로, 서버에 알레르기가 저장돼 있으면 동의한 것으로 본다.
import type { Allergies } from '../api/types'

const key = (loginId: string) => `coolpick.consent.${loginId.toLowerCase()}`

export type ConsentState = 'granted' | 'withdrawn' | 'none'

export function readConsent(loginId: string, allergies: Allergies | null): ConsentState {
  const stored = localStorage.getItem(key(loginId)) as ConsentState | null
  if (stored === 'granted' || stored === 'withdrawn') return stored
  return allergies?.saved && allergies.allergies.length > 0 ? 'granted' : 'none'
}

export function writeConsent(loginId: string, state: Exclude<ConsentState, 'none'>) {
  localStorage.setItem(key(loginId), state)
}

export function clearConsent(loginId: string) {
  localStorage.removeItem(key(loginId))
}

export const SENSITIVE_CONSENT_SUMMARY = 'Save my allergy and body info, and use my allergies to check products and choose recommendations'
