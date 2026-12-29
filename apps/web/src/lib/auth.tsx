import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from 'react'
import { api } from '../api'
import { ApiError } from '../api/client'
import { clearSession, discardPhoto, getLoginId, getToken, setNotice, setSession } from './storage'
import { navigate } from './nav'

type Auth = {
  loginId: string | null
  signIn: (loginId: string, password: string) => Promise<void>
  signOut: () => Promise<void>
  // API 호출 실패를 넘기면 로그인 만료(AUTH_REQUIRED)일 때 정리하고 홈으로 보낸다. 처리했으면 true
  handleAuthError: (err: unknown) => boolean
  forget: () => void
}

const AuthContext = createContext<Auth | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [loginId, setLoginId] = useState<string | null>(() => (getToken() ? getLoginId() : null))

  const forget = useCallback(() => {
    clearSession()
    discardPhoto()
    setLoginId(null)
  }, [])

  const signIn = useCallback(async (id: string, password: string) => {
    const { token } = await api.login(id, password)
    setSession(token, id)
    setLoginId(id)
  }, [])

  const signOut = useCallback(async () => {
    try {
      await api.logout()
    } catch {
      // 서버 로그아웃이 실패해도 기기에서는 지운다
    }
    forget()
    navigate({ view: 'home' })
  }, [forget])

  const handleAuthError = useCallback(
    (err: unknown) => {
      if (err instanceof ApiError && err.status === 401 && err.code === 'AUTH_REQUIRED' && getToken()) {
        forget()
        setNotice('session_expired')
        navigate({ view: 'home' }, { replace: true })
        return true
      }
      return false
    },
    [forget],
  )

  const value = useMemo(() => ({ loginId, signIn, signOut, handleAuthError, forget }), [loginId, signIn, signOut, handleAuthError, forget])
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth(): Auth {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider')
  return ctx
}
