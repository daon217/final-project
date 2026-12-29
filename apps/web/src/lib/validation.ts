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
