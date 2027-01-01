import { useEffect } from 'react'
import { LegalHost } from './components/Legal'
import { AuthProvider, useAuth } from './lib/auth'
import { navigate, useRoute } from './lib/nav'
import { discardPhoto } from './lib/storage'
import { SignIn, SignUp } from './pages/Auth'
import { Home } from './pages/Home'
import { ChangePassword, DeleteAccount, EditAllergies, EditBody, MyPage, WithdrawConsent } from './pages/MyPage'
import { Recent } from './pages/Recent'

function Screens() {
  const route = useRoute()
  const { loginId } = useAuth()
  const memberOnly = route.view === 'recent' || route.view.startsWith('mypage')
  const guestOnly = route.view === 'signin' || route.view === 'signup'

  // 홈(결과)과 "로그인 후 다시 분석"하러 가는 로그인 화면 밖으로 나가면 보관한 사진을 지운다
  const keepsPhoto = route.view === 'home' || (route.view === 'signin' && route.next === 'reanalyze')
  useEffect(() => {
    if (!keepsPhoto) discardPhoto()
  }, [keepsPhoto])

  useEffect(() => {
    if (memberOnly && !loginId) navigate({ view: 'signin', next: route.view === 'recent' ? 'recent' : null }, { replace: true })
  }, [memberOnly, loginId, route.view])

  if (memberOnly && !loginId) return null
  if (guestOnly && loginId && route.view === 'signin') return <Home resultId={null} />

  switch (route.view) {
    case 'signin':
      return <SignIn key={route.next ?? ''} next={route.next} created={route.next === 'created'} />
    case 'signup':
      return <SignUp />
    case 'recent':
      return <Recent />
    case 'mypage':
      return <MyPage />
    case 'mypage-allergies':
      return <EditAllergies />
    case 'mypage-body':
      return <EditBody />
    case 'mypage-consent':
      return <WithdrawConsent />
    case 'mypage-password':
      return <ChangePassword />
    case 'mypage-delete':
      return <DeleteAccount />
    default:
      return <Home resultId={route.result} />
  }
}

export default function App() {
  return (
    <AuthProvider>
      <Screens />
      <LegalHost />
    </AuthProvider>
  )
}
