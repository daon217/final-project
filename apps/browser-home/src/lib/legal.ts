// 약관·개인정보처리방침·건강 정보 처리방침을 가운데 팝업으로 연다.
// 어느 화면에서든 openLegal('terms')를 부르면 App의 LegalHost가 띄운다(입력 중인 값은 그대로 유지).
import { useEffect, useState } from 'react'

export type LegalDoc = 'terms' | 'privacy' | 'health-data'

export const LEGAL_DOCS: LegalDoc[] = ['terms', 'privacy', 'health-data']

let current: LegalDoc | null = null
const listeners = new Set<(d: LegalDoc | null) => void>()

export function openLegal(doc: LegalDoc | null) {
  current = doc
  listeners.forEach((l) => l(doc))
}

export function useLegalDoc() {
  const [doc, setDoc] = useState<LegalDoc | null>(current)
  useEffect(() => {
    listeners.add(setDoc)
    return () => {
      listeners.delete(setDoc)
    }
  }, [])
  return doc
}
