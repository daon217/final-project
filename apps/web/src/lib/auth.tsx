import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { api } from '../api'
import { ApiError } from '../api/client'
import { clearSession, discardPhoto, getLoginId, getToken, setNotice, setSession, TOKEN } from './storage'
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
    location.replace('/') // 새로 불러와서 고른 사진과 진행 중인 업로드까지 비운다
  }, [forget])

  // 다른 탭에서 로그인·로그아웃하면 이 탭도 새로 불러온다(앞 사람 정보로 저장하는 것을 막음)
  useEffect(() => {
    const onStorage = (e: StorageEvent) => {
      if (e.key !== TOKEN && e.key !== null) return
      discardPhoto()
      location.replace('/')
    }
    window.addEventListener('storage', onStorage)
    return () => window.removeEventListener('storage', onStorage)
  }, [])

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
