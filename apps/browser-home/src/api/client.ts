import type { Fail, Ok } from './types'
import { getGuestKey, getToken, sessionChanged } from '../lib/storage'

export const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '')

export class ApiError extends Error {
  status: number
  code: string
  retryable: boolean
  retryAfter: number | null

  constructor(status: number, code: string, message: string, retryable: boolean, retryAfter: number | null) {
    super(message)
    this.status = status
    this.code = code
    this.retryable = retryable
    this.retryAfter = retryAfter
  }
}

export const NETWORK_ERROR = 'NETWORK'

// 로그인 상태면 토큰만, 아니면 게스트 키만 붙인다(API 규칙).
export function authHeaders(): Record<string, string> {
  // 다른 탭이 계정을 바꿨으면 보내지 않는다(앞 사람 화면의 내용이 뒷사람 계정에 저장되는 것을 막음)
  if (sessionChanged()) throw new ApiError(401, 'AUTH_REQUIRED', 'Signed in as someone else in another tab.', false, null)
  const token = getToken()
  return token ? { Authorization: `Bearer ${token}` } : { 'X-Guest-Key': getGuestKey() }
}

function retryAfterOf(value: string | null): number | null {
  if (!value) return null
  const n = Number(value)
  return Number.isFinite(n) ? n : null
}

async function parse<T>(res: Response): Promise<T> {
  if (res.status === 204) return undefined as T
  let body: Ok<T> | Fail | null = null
  try {
    body = await res.json()
  } catch {
    body = null
  }
  if (res.ok && body && 'data' in body) return body.data
  const err = body && 'error' in body ? body.error : { code: 'INTERNAL', message: res.statusText, retryable: res.status >= 500 }
  throw new ApiError(res.status, err.code, err.message, err.retryable, retryAfterOf(res.headers.get('Retry-After')))
}

export async function request<T>(method: string, path: string, options: { json?: unknown; auth?: boolean } = {}): Promise<T> {
  const headers: Record<string, string> = options.auth === false ? {} : authHeaders()
  let body: BodyInit | undefined
  if (options.json !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(options.json)
  }
  let res: Response
  try {
    res = await fetch(`${API_BASE}${path}`, { method, headers, body })
  } catch {
    throw new ApiError(0, NETWORK_ERROR, 'Network error', true, null)
  }
  return parse<T>(res)
}

// 업로드 진행률이 필요해서 사진 접수만 XMLHttpRequest를 쓴다.
export function upload<T>(path: string, form: FormData, onProgress: (ratio: number) => void): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', `${API_BASE}${path}`)
    for (const [k, v] of Object.entries(authHeaders())) xhr.setRequestHeader(k, v)
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) onProgress(e.loaded / e.total)
    }
    xhr.onerror = () => reject(new ApiError(0, NETWORK_ERROR, 'Network error', true, null))
    xhr.onload = () => {
      const res = new Response(xhr.status === 204 ? null : xhr.responseText, {
        status: xhr.status,
        headers: { 'Retry-After': xhr.getResponseHeader('Retry-After') ?? '' },
      })
      parse<T>(res).then(resolve, reject)
    }
    xhr.send(form)
  })
}
