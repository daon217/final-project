// 브라우저 저장소. 토큰·로그인 아이디는 localStorage,
// 게스트 키와 재분석용 사진은 sessionStorage(탭을 닫으면 자동 삭제, 같은 컴퓨터의 다음 사람에게 남지 않음).

const TOKEN = 'coolpick.token'
const LOGIN_ID = 'coolpick.login_id'
const GUEST_KEY = 'coolpick.guest_key'
const PHOTO = 'coolpick.pending_photo'
const NOTICE = 'coolpick.notice'

export function getToken(): string | null {
  return localStorage.getItem(TOKEN)
}

// 이 탭이 화면을 그린 계정의 토큰. 다른 탭이 계정을 바꾸면 저장소의 값과 달라진다
let tabToken = getToken()

export function sessionChanged(): boolean {
  return getToken() !== tabToken
}

export function getLoginId(): string | null {
  return localStorage.getItem(LOGIN_ID)
}

export function setSession(token: string, loginId: string) {
  localStorage.setItem(LOGIN_ID, loginId)
  localStorage.setItem(TOKEN, token)
  sessionStorage.removeItem(GUEST_KEY)
  tabToken = token
}

export function clearSession() {
  // 다른 탭이 이미 다른 계정으로 로그인했으면 그 로그인은 건드리지 않는다
  if (!sessionChanged()) {
    localStorage.removeItem(TOKEN)
    localStorage.removeItem(LOGIN_ID)
  }
  sessionStorage.removeItem(GUEST_KEY)
  tabToken = null
}

export function getGuestKey(): string {
  let key = sessionStorage.getItem(GUEST_KEY)
  if (!key) {
    key = crypto.randomUUID()
    sessionStorage.setItem(GUEST_KEY, key)
  }
  return key
}

// 홈 화면에 한 번 띄울 안내(로그인 만료 등)
export type Notice = 'session_expired'

export function setNotice(notice: Notice) {
  sessionStorage.setItem(NOTICE, notice)
}

export function takeNotice(): Notice | null {
  const value = sessionStorage.getItem(NOTICE) as Notice | null
  sessionStorage.removeItem(NOTICE)
  return value
}

// 비회원 결과에서 로그인했을 때 다시 분석할지 표시
const REANALYZE = 'coolpick.reanalyze'

export function markReanalyze() {
  sessionStorage.setItem(REANALYZE, '1')
}

export function takeReanalyze(): boolean {
  const on = sessionStorage.getItem(REANALYZE) === '1'
  sessionStorage.removeItem(REANALYZE)
  return on
}

// ---- 재분석용 사진 보관 ----

let memoryPhoto: Blob | null = null

export async function keepPhoto(blob: Blob) {
  memoryPhoto = blob
  try {
    sessionStorage.setItem(PHOTO, await blobToDataUrl(blob))
  } catch {
    // 저장 공간이 부족하면 메모리에만 둔다
    sessionStorage.removeItem(PHOTO)
  }
}

export async function loadPhoto(): Promise<Blob | null> {
  if (memoryPhoto) return memoryPhoto
  const dataUrl = sessionStorage.getItem(PHOTO)
  if (!dataUrl) return null
  const res = await fetch(dataUrl)
  memoryPhoto = await res.blob()
  return memoryPhoto
}

export function hasPhoto(): boolean {
  return memoryPhoto !== null || sessionStorage.getItem(PHOTO) !== null
}

export function discardPhoto() {
  memoryPhoto = null
  sessionStorage.removeItem(PHOTO)
  sessionStorage.removeItem(REANALYZE)
}

function blobToDataUrl(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(reader.result as string)
    reader.onerror = () => reject(reader.error)
    reader.readAsDataURL(blob)
  })
}
