import { useEffect, useState, type FormEvent } from 'react'
import { api } from '../api'
import { ApiError } from '../api/client'
import type { Allergies } from '../api/types'
import { BackLink, Page } from '../components/Layout'
import { Banner, Checkbox, ChipGroup, Dialog, Field } from '../components/ui'
import { FOOD_ALLERGENS } from '../lib/allergens'
import { useAuth } from '../lib/auth'
import { clearConsent, readConsent, SENSITIVE_CONSENT_SUMMARY, writeConsent, type ConsentState } from '../lib/consent'
import { navigate, type View } from '../lib/nav'
import { BodyFields } from './Auth'
import { bodyErrors, hasBodyErrors, MISMATCH_ERROR, PASSWORD_ERROR, validPassword, type BodyErrors } from '../lib/validation'

const back = () => navigate({ view: 'mypage' })

function useConsent(): { consent: ConsentState | null; allergies: Allergies | null; reload: () => void } {
  const { loginId, handleAuthError } = useAuth()
  const [allergies, setAllergies] = useState<Allergies | null>(null)
  const [consent, setConsent] = useState<ConsentState | null>(null)
  const [tick, setTick] = useState(0)
  useEffect(() => {
    if (!loginId) return
    let alive = true
    api.getMyAllergies().then(
      (a) => {
        if (!alive) return
        setAllergies(a)
        setConsent(readConsent(loginId, a))
      },
      (err) => {
        if (!handleAuthError(err) && alive) setConsent(readConsent(loginId, null))
      },
    )
    return () => {
      alive = false
    }
  }, [loginId, handleAuthError, tick])
  return { consent, allergies, reload: () => setTick((t) => t + 1) }
}

// ---------------- 마이페이지 목록 ----------------
export function MyPage() {
  const { signOut } = useAuth()
  const { consent } = useConsent()
  const [confirmSignOut, setConfirmSignOut] = useState(false)

  const items: { label: string; view?: View; action?: () => void; danger?: boolean; hidden?: boolean }[] = [
    { label: 'Edit allergies', view: 'mypage-allergies' },
    { label: 'Edit body info', view: 'mypage-body' },
    { label: 'Withdraw sensitive-info consent', view: 'mypage-consent', hidden: consent !== 'granted' }, // 동의한 회원에게만
    { label: 'Change password', view: 'mypage-password' },
    { label: 'Sign out', action: () => setConfirmSignOut(true) },
    { label: 'Delete account', view: 'mypage-delete', danger: true },
  ]

  return (
    <Page width="form">
      <h1 className="page-title">My Page</h1>
      <ul className="menu">
        {items
          .filter((i) => !i.hidden)
          .map((i) => (
            <li key={i.label}>
              <button type="button" className={`menu__item${i.danger ? ' danger' : ''}`} onClick={() => (i.view ? navigate({ view: i.view }) : i.action?.())}>
                <span>{i.label}</span>
                <span aria-hidden="true">›</span>
              </button>
            </li>
          ))}
      </ul>
      {confirmSignOut && (
        <Dialog
          title="Sign out of CoolPick?"
          actions={
            <div className="dialog__row">
              <button type="button" className="btn btn--outline btn--block" onClick={() => setConfirmSignOut(false)}>
                Cancel
              </button>
              <button type="button" className="btn btn--primary btn--block" onClick={() => void signOut()}>
                Sign out
              </button>
            </div>
          }
        >
          <p>You can sign back in anytime.</p>
        </Dialog>
      )}
    </Page>
  )
}

// 동의하지 않은 회원이 수정 화면에 들어오면 동의 박스를 보여 주고, 체크 전에는 저장 비활성
function ConsentGate({ consent, checked, onChange }: { consent: ConsentState | null; checked: boolean; onChange: (v: boolean) => void }) {
  if (consent === 'granted' || consent === null) return null
  return (
    <div className="consent-box">
      <Checkbox checked={checked} onChange={onChange} link={{ label: 'View details', doc: 'health-data' }}>
        {SENSITIVE_CONSENT_SUMMARY} (Required to save this info)
      </Checkbox>
    </div>
  )
}

// ---------------- 알레르기 수정 ----------------
export function EditAllergies() {
  const { loginId, handleAuthError } = useAuth()
  const { consent, allergies } = useConsent()
  const [selected, setSelected] = useState<Set<string> | null>(null)
  const [agree, setAgree] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (allergies && selected === null) setSelected(new Set(allergies.allergies))
  }, [allergies, selected])

  const toggle = (code: string) => {
    setSaved(false)
    setSelected((s) => {
      const n = new Set(s)
      if (n.has(code)) n.delete(code)
      else n.add(code)
      return n
    })
  }
  const needsConsent = consent !== 'granted'

  async function save() {
    if (!selected || busy || (needsConsent && !agree)) return
    setBusy(true)
    setError(null)
    try {
      await api.putMyAllergies([...selected])
      if (loginId && needsConsent) writeConsent(loginId, 'granted')
      setSaved(true)
    } catch (err) {
      if (!handleAuthError(err)) setError('Something went wrong. Please try again.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Page width="form">
      <BackLink label="My Page" onClick={back} />
      <h1 className="page-title">Edit allergies</h1>
      <p className="muted">We use these to warn you and filter recommendations.</p>
      {saved && <Banner kind="info">Saved.</Banner>}
      {error && <Banner kind="error">{error}</Banner>}
      {selected && (
        <>
          <ChipGroup label="Food allergies" options={FOOD_ALLERGENS} selected={selected} onToggle={toggle} />
        </>
      )}
      <ConsentGate consent={consent} checked={agree} onChange={setAgree} />
      <button type="button" className="btn btn--primary btn--block" disabled={!selected || busy || (needsConsent && !agree)} onClick={() => void save()}>
        Save changes
      </button>
    </Page>
  )
}

// ---------------- 신체 정보 수정 ----------------
export function EditBody() {
  const { loginId, handleAuthError } = useAuth()
  const { consent } = useConsent()
  const [height, setHeight] = useState({ ft: '', inch: '' })
  const [weight, setWeight] = useState('')
  const [shoe, setShoe] = useState('')
  const [agree, setAgree] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [bodyErr, setBodyErr] = useState<BodyErrors>({})
  const needsConsent = consent !== 'granted'

  useEffect(() => {
    api.getBodyInfo().then(
      (b) => {
        if (b.height_in) setHeight({ ft: String(Math.floor(b.height_in / 12)), inch: String(b.height_in % 12) })
        if (b.weight_lb) setWeight(String(b.weight_lb))
        if (b.shoe_size_us) setShoe(b.shoe_size_us)
      },
      (err) => {
        handleAuthError(err)
      },
    )
  }, [handleAuthError])

  async function save(e: FormEvent) {
    e.preventDefault()
    if (busy || (needsConsent && !agree)) return
    const errs = bodyErrors({ height, weight, shoe })
    setBodyErr(errs)
    if (hasBodyErrors(errs)) return
    setBusy(true)
    setError(null)
    try {
      const ft = Number(height.ft) || 0
      const inch = Number(height.inch) || 0
      await api.putBodyInfo({ height_in: ft || inch ? ft * 12 + inch : null, weight_lb: weight ? Number(weight) : null, shoe_size_us: shoe || null })
      if (loginId && needsConsent) writeConsent(loginId, 'granted')
      setSaved(true)
    } catch (err) {
      if (!handleAuthError(err)) setError('Something went wrong. Please try again.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Page width="form">
      <form className="form" onSubmit={save} noValidate>
        <BackLink label="My Page" onClick={back} />
        <h1 className="page-title">Edit body info</h1>
        {saved && <Banner kind="info">Saved.</Banner>}
        {error && <Banner kind="error">{error}</Banner>}
        <BodyFields height={height} setHeight={(h) => { setHeight(h); setSaved(false) }} weight={weight} setWeight={(w) => { setWeight(w); setSaved(false) }} shoe={shoe} setShoe={(s) => { setShoe(s); setSaved(false) }} errors={bodyErr} />
        <ConsentGate consent={consent} checked={agree} onChange={setAgree} />
        <button type="submit" className="btn btn--primary btn--block" disabled={busy || (needsConsent && !agree)}>
          Save changes
        </button>
      </form>
    </Page>
  )
}

// ---------------- 민감정보 동의 철회 ----------------
export function WithdrawConsent() {
  const { loginId, handleAuthError } = useAuth()
  const [agree, setAgree] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function withdraw() {
    if (!agree || busy || !loginId) return
    setBusy(true)
    setError(null)
    try {
      // 철회 = 저장된 민감정보와 그것으로 만든 분석 기록 삭제
      // 알레르기를 마지막에 지운다. 먼저 지우면 중간에 실패했을 때 다른 기기에서 철회 메뉴가 사라진다
      await api.deleteHistory()
      await api.putBodyInfo({ height_in: null, weight_lb: null, shoe_size_us: null })
      await api.putMyAllergies([])
      writeConsent(loginId, 'withdrawn')
      navigate({ view: 'mypage' }, { replace: true })
    } catch (err) {
      if (!handleAuthError(err)) setError('Something went wrong. Please try again.')
      setBusy(false)
    }
  }

  return (
    <Page width="form">
      <BackLink label="My Page" onClick={back} />
      <h1 className="page-title">Withdraw consent</h1>
      {error && <Banner kind="error">{error}</Banner>}
      <div className="card card--danger-tint">
        <p className="strong">If you withdraw consent</p>
        <ul className="bullets">
          <li>Your saved allergies, body info, and recommendation history are deleted.</li>
          <li>We stop checking products for allergens.</li>
          <li>You can give consent again when you edit your info.</li>
        </ul>
      </div>
      <Checkbox checked={agree} onChange={setAgree}>
        I understand my allergies, body info, and history will be deleted.
      </Checkbox>
      <button type="button" className="btn btn--danger btn--block" disabled={!agree || busy} onClick={() => void withdraw()}>
        Withdraw consent
      </button>
      <button type="button" className="btn btn--outline btn--block" onClick={back}>
        Cancel
      </button>
    </Page>
  )
}

// 틀린 비밀번호는 비밀번호 변경·탈퇴 합쳐 1분에 5번까지(넘으면 429)
const TOO_MANY = 'Too many attempts. Please wait a minute and try again.'

// ---------------- 비밀번호 변경 ----------------
export function ChangePassword() {
  const { handleAuthError } = useAuth()
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [confirm, setConfirm] = useState('')
  const [touched, setTouched] = useState({ next: false, confirm: false })
  const [currentError, setCurrentError] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState(false)
  const [busy, setBusy] = useState(false)
  const nextError = touched.next && !validPassword(next) ? PASSWORD_ERROR : null
  const confirmError = touched.confirm && confirm !== next ? MISMATCH_ERROR : null
  const can = current && validPassword(next) && confirm === next && !busy

  async function save(e: FormEvent) {
    e.preventDefault()
    if (!can) return
    setBusy(true)
    setCurrentError(null)
    setError(null)
    try {
      await api.changePassword(current, next)
      setDone(true)
      setCurrent('')
      setNext('')
      setConfirm('')
      setTouched({ next: false, confirm: false })
    } catch (err) {
      if (handleAuthError(err)) return
      if (err instanceof ApiError && err.code === 'INVALID_CREDENTIALS') setCurrentError('Incorrect password.')
      // 화면에서 길이·확인을 검사하므로 남는 422는 지금 비밀번호와 같은 경우
      else if (err instanceof ApiError && err.status === 422) setError('Use a password different from your current one.')
      else if (err instanceof ApiError && err.status === 429) setError(TOO_MANY)
      else setError('Something went wrong. Please try again.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Page width="form">
      <form className="form" onSubmit={save} noValidate>
        <BackLink label="My Page" onClick={back} />
        <h1 className="page-title">Change password</h1>
        {done && <Banner kind="info">Password changed.</Banner>}
        {error && <Banner kind="error">{error}</Banner>}
        <Field label="Current password" type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} error={currentError} />
        <Field label="New password" type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} onBlur={() => setTouched((t) => ({ ...t, next: true }))} error={nextError} />
        <Field label="Confirm new password" type="password" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} onBlur={() => setTouched((t) => ({ ...t, confirm: true }))} error={confirmError} />
        <button type="submit" className="btn btn--primary btn--block" disabled={!can}>
          Change password
        </button>
      </form>
    </Page>
  )
}

// ---------------- 회원 탈퇴 ----------------
export function DeleteAccount() {
  const { loginId, forget, handleAuthError } = useAuth()
  const [password, setPassword] = useState('')
  const [agree, setAgree] = useState(false)
  const [pwError, setPwError] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function remove(e: FormEvent) {
    e.preventDefault()
    if (!agree || !password || busy) return
    setBusy(true)
    setPwError(null)
    setError(null)
    try {
      await api.deleteMe(password)
      if (loginId) clearConsent(loginId)
      forget()
      navigate({ view: 'home' }, { replace: true })
    } catch (err) {
      if (handleAuthError(err)) return
      // 비밀번호가 틀려도 로그아웃시키지 않고 다시 입력받는다
      if (err instanceof ApiError && err.status === 403) setPwError('Incorrect password.')
      else if (err instanceof ApiError && err.status === 429) setError(TOO_MANY)
      else setError('Something went wrong. Please try again.')
      setBusy(false)
    }
  }

  return (
    <Page width="form">
      <form className="form" onSubmit={remove} noValidate>
        <BackLink label="My Page" onClick={back} />
        <h1 className="page-title">Delete account</h1>
        {error && <Banner kind="error">{error}</Banner>}
        <div className="card card--danger-tint">
          <p className="strong">This permanently deletes</p>
          <ul className="bullets">
            <li>Your account</li>
            <li>Allergies and body info</li>
            <li>All recommendation history</li>
          </ul>
        </div>
        <p className="danger strong">This can't be undone.</p>
        <Field label="Password" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} error={pwError} />
        <Checkbox checked={agree} onChange={setAgree}>
          I understand my account will be deleted permanently.
        </Checkbox>
        <button type="submit" className="btn btn--danger btn--block" disabled={!agree || !password || busy}>
          Delete account
        </button>
        <button type="button" className="btn btn--outline btn--block" onClick={back}>
          Cancel
        </button>
      </form>
    </Page>
  )
}
