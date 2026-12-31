import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { api } from '../api'
import { ApiError } from '../api/client'
import { clearSession, discardPhoto, getLoginId, getToken, sessionChanged, setNotice, setSession } from './storage'

// 홈을 새로 불러와서 고른 사진과 진행 중인 업로드까지 비운다
const reloadHome = () => location.replace(import.meta.env.BASE_URL)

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
    reloadHome()
  }, [forget])

  // 다른 탭에서 로그인·로그아웃했으면 이 탭도 새로 불러온다. 잠들었던 탭은 다시 보일 때 확인한다
  useEffect(() => {
    const sync = () => {
      if (!sessionChanged()) return
      discardPhoto()
      reloadHome()
    }
    const events = ['storage', 'pageshow', 'focus', 'visibilitychange']
    events.forEach((e) => window.addEventListener(e, sync))
    return () => events.forEach((e) => window.removeEventListener(e, sync))
  }, [])

  const handleAuthError = useCallback(
    (err: unknown) => {
      if (err instanceof ApiError && err.status === 401 && err.code === 'AUTH_REQUIRED') {
        if (!sessionChanged()) setNotice('session_expired')
        forget()
        reloadHome()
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
