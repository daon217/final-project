import type { ReactNode } from 'react'
import logo from '../assets/coolpick-logo.svg'
import { useAuth } from '../lib/auth'
import { useBrowserTabs } from '../lib/browser'
import { TabsIcon } from './icons'
import { openLegal } from '../lib/legal'
import { navigate } from '../lib/nav'

export const MEDICAL_DISCLAIMER = 'CoolPick does not provide medical advice. If you have severe allergies, consult your doctor.'

// 탭 목록 버튼: CoolPick 모바일 브라우저 앱 안에서만 보인다(PC 브라우저는 자체 탭 줄). 누르면 브라우저 파트의 탭 목록 화면이 열린다
function TabsButton() {
  const tabs = useBrowserTabs()
  if (!tabs.available) return null
  const shown = tabs.count === null ? null : tabs.count > 99 ? '99+' : String(tabs.count)
  return (
    <button
      type="button"
      className="btn btn--outline btn--sm tabs-btn"
      aria-label={tabs.count === null ? 'Show tabs' : `Show tabs, ${tabs.count} open`}
      onClick={tabs.open}
    >
      <TabsIcon />
      {shown && <span aria-hidden="true">{shown}</span>}
    </button>
  )
}

export function Header() {
  const { loginId, signOut } = useAuth()
  return (
    <header className="header">
      <div className="header__inner">
        <a
          href="./"
          className="header__logo"
          onClick={(e) => {
            e.preventDefault()
            navigate({ view: 'home' })
          }}
        >
          <img src={logo} alt="CoolPick home" height={28} />
        </a>
        {loginId ? (
          <div className="header__actions">
            <TabsButton />
            <button type="button" className="header__hello" onClick={() => navigate({ view: 'mypage' })}>
              Hello, {loginId}!
            </button>
            {/* 모바일은 마이페이지 안에서 로그아웃, PC는 헤더에도 표시 */}
            <button type="button" className="btn btn--outline btn--sm desktop-only" onClick={() => void signOut()}>
              Sign out
            </button>
          </div>
        ) : (
          <div className="header__actions">
            <TabsButton />
            <button type="button" className="btn btn--outline btn--sm" onClick={() => navigate({ view: 'signin' })}>
              Sign in
            </button>
            <button type="button" className="btn btn--primary btn--sm" onClick={() => navigate({ view: 'signup' })}>
              Sign up
            </button>
          </div>
        )}
      </div>
    </header>
  )
}

export function Footer() {
  return (
    <footer className="footer">
      <div className="footer__inner">
        <p>{MEDICAL_DISCLAIMER}</p>
        <p className="footer__links">
          <button type="button" onClick={() => openLegal('terms')}>
            Terms
          </button>{' '}
          ·{' '}
          <button type="button" onClick={() => openLegal('privacy')}>
            Privacy
          </button>{' '}
          ·{' '}
          <button type="button" onClick={() => openLegal('health-data')}>
            Consumer Health Data
          </button>
        </p>
      </div>
    </footer>
  )
}

export function Page({ children, width = 'wide' }: { children: ReactNode; width?: 'wide' | 'narrow' | 'form' }) {
  return (
    <>
      <Header />
      <main className={`page page--${width}`}>{children}</main>
      <Footer />
    </>
  )
}

export function BackLink({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button type="button" className="back-link" onClick={onClick}>
      <span aria-hidden="true">‹</span> {label}
    </button>
  )
}
