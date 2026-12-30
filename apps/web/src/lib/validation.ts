// 입력 규칙과 오류 문구(확정안)
export const ID_RULE = /^[A-Za-z0-9]{4,16}$/
export const ID_HINT = '4–16 letters (A–Z) and numbers (0–9) only.'
export const ID_FORMAT_ERROR = 'Use 4–16 letters (A–Z) and numbers (0–9) only.'
export const ID_TAKEN_ERROR = 'This ID is already taken. Try another one.'
export const PASSWORD_ERROR = 'Use at least 8 characters.'
export const MISMATCH_ERROR = "Passwords don't match."

export function validPassword(p: string) {
  return p.length >= 8 && p.length <= 128
}

// 생년월일: 서버는 없는 날짜·미래·1900년 이전이면 422, 만 13세 미만이면 403 AGE_RESTRICTED
export const BIRTH_REQUIRED_ERROR = 'Enter your date of birth.'
export const BIRTH_INVALID_ERROR = 'Enter a valid date of birth.'
export const AGE_RESTRICTED_ERROR = 'You must be at least 13 to sign up.'

export function todayLocal() {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

export function birthDateError(value: string): string | null {
  if (!value) return BIRTH_REQUIRED_ERROR
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value)
  if (!m) return BIRTH_INVALID_ERROR
  const [y, mo, d] = [Number(m[1]), Number(m[2]), Number(m[3])]
  const date = new Date(y, mo - 1, d)
  if (date.getFullYear() !== y || date.getMonth() !== mo - 1 || date.getDate() !== d) return BIRTH_INVALID_ERROR
  if (y < 1900 || value > todayLocal()) return BIRTH_INVALID_ERROR
  return null
}

// 신체 정보: 키 1~120 in, 몸무게 1~1500 lb, 신발 크기 "9"·"8.5" 형식(소수 한 자리까지)
export type BodyInput = { height: { ft: string; inch: string }; weight: string; shoe: string }
export type BodyErrors = { height?: string; weight?: string; shoe?: string }

export function bodyErrors({ height, weight, shoe }: BodyInput): BodyErrors {
  const errors: BodyErrors = {}
  const num = /^\d+(\.\d+)?$/
  if (height.ft || height.inch) {
    const ok = (!height.ft || num.test(height.ft)) && (!height.inch || num.test(height.inch))
    const total = (Number(height.ft) || 0) * 12 + (Number(height.inch) || 0)
    if (!ok || total < 1 || total > 120) errors.height = 'Enter a height between 1 and 120 inches (10 ft).'
  }
  if (weight && (!num.test(weight) || Number(weight) < 1 || Number(weight) > 1500)) errors.weight = 'Enter a weight between 1 and 1500 lb.'
  if (shoe && !/^\d{1,2}(\.\d)?$/.test(shoe)) errors.shoe = 'Use a size like 9 or 8.5.'
  return errors
}

export function hasBodyErrors(e: BodyErrors) {
  return Boolean(e.height || e.weight || e.shoe)
}
