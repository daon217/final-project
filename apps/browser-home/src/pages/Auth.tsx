import { useState, type FormEvent } from 'react'
import { api } from '../api'
import { ApiError } from '../api/client'
import { AlertIcon } from '../components/icons'
import { Page } from '../components/Layout'
import { Banner, Checkbox, ChipGroup, Field } from '../components/ui'
import { FOOD_ALLERGENS } from '../lib/allergens'
import { useAuth } from '../lib/auth'
import { SENSITIVE_CONSENT_SUMMARY, writeConsent } from '../lib/consent'
import { navigate } from '../lib/nav'
import { markReanalyze } from '../lib/storage'
import {
  AGE_RESTRICTED_ERROR,
  BIRTH_INVALID_ERROR,
  birthDateError,
  bodyErrors,
  hasBodyErrors,
  ID_FORMAT_ERROR,
  ID_HINT,
  ID_RULE,
  ID_TAKEN_ERROR,
  MISMATCH_ERROR,
  PASSWORD_ERROR,
  todayLocal,
  validPassword,
  type BodyErrors,
} from '../lib/validation'

// ---------------- 로그인 ----------------
export function SignIn({ next, created }: { next: string | null; created?: boolean }) {
  const { signIn } = useAuth()
  const [id, setId] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      await signIn(id.trim(), password)
      if (next === 'recent') navigate({ view: 'recent' }, { replace: true })
      else {
        if (next === 'reanalyze') markReanalyze()
        navigate({ view: 'home' }, { replace: true })
      }
    } catch (err) {
      setError(err instanceof ApiError && err.code === 'INVALID_CREDENTIALS' ? 'Incorrect ID or password.' : 'Something went wrong. Please try again.')
      setBusy(false)
    }
  }

  return (
    <Page width="form">
      <form className="form" onSubmit={submit} noValidate>
        <h1>Sign in</h1>
        {created && !error && <Banner kind="info">Account created. Please sign in.</Banner>}
        {error && <Banner kind="error">{error}</Banner>}
        <Field label="ID" autoComplete="username" placeholder="Enter your ID" value={id} onChange={(e) => setId(e.target.value)} />
        <Field label="Password" type="password" autoComplete="current-password" placeholder="Enter your password" value={password} onChange={(e) => setPassword(e.target.value)} />
        <button type="submit" className="btn btn--primary btn--block" disabled={busy || !id || !password}>
          Sign in
        </button>
        <p className="form__switch">
          Don't have an account?{' '}
          <button type="button" className="link" onClick={() => navigate({ view: 'signup' })}>
            Sign up
          </button>
        </p>
      </form>
    </Page>
  )
}

// ---------------- 회원가입 ----------------
type IdCheck = { value: string; state: 'available' | 'taken' } | null

export function SignUp() {
  const { signIn } = useAuth()
  const [step, setStep] = useState<1 | 2>(1)
  const [id, setId] = useState('')
  const [idCheck, setIdCheck] = useState<IdCheck>(null)
  const [idError, setIdError] = useState<string | null>(null)
  const [checking, setChecking] = useState(false)
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [touched, setTouched] = useState({ password: false, confirm: false, birth: false })
  const [birth, setBirth] = useState('')
  const [birthServerError, setBirthServerError] = useState<string | null>(null)
  const [terms, setTerms] = useState(false)
  const [privacy, setPrivacy] = useState(false)
  const [busy, setBusy] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)

  const passwordError = touched.password && !validPassword(password) ? PASSWORD_ERROR : null
  const confirmError = touched.confirm && confirm !== password ? MISMATCH_ERROR : null
  const birthError = birthServerError ?? (touched.birth ? birthDateError(birth) : null)
  const idOk = idCheck?.state === 'available' && idCheck.value === id
  const canNext = idOk && validPassword(password) && confirm === password && !birthDateError(birth) && terms && privacy && !busy

  async function checkId() {
    if (!ID_RULE.test(id)) {
      setIdError(ID_FORMAT_ERROR)
      setIdCheck(null)
      return
    }
    setChecking(true)
    setIdError(null)
    try {
      const { available } = await api.checkLoginId(id)
      setIdCheck({ value: id, state: available ? 'available' : 'taken' })
    } catch {
      setIdError('Something went wrong. Please try again.')
    } finally {
      setChecking(false)
    }
  }

  async function next(e: FormEvent) {
    e.preventDefault()
    if (!canNext) return
    setBusy(true)
    setFormError(null)
    try {
      await api.signup(id, password, birth)
    } catch (err) {
      if (err instanceof ApiError && err.code === 'LOGIN_ID_TAKEN') setIdCheck({ value: id, state: 'taken' })
      else if (err instanceof ApiError && err.code === 'AGE_RESTRICTED') setBirthServerError(AGE_RESTRICTED_ERROR)
      else if (err instanceof ApiError && err.status === 422) setBirthServerError(BIRTH_INVALID_ERROR) // 화면 검사를 통과한 422는 생년월일뿐
      else setFormError('Something went wrong. Please try again.')
      setBusy(false)
      return
    }
    try {
      await signIn(id, password) // 가입 직후 자동 로그인
      setStep(2)
    } catch {
      navigate({ view: 'signin', next: 'created' }, { replace: true })
    } finally {
      setBusy(false)
    }
  }

  if (step === 2) return <SignUpStep2 />

  const idMessage =
    idError ?? (idCheck && idCheck.value === id ? (idCheck.state === 'taken' ? ID_TAKEN_ERROR : null) : null)

  return (
    <Page width="form">
      <form className="form" onSubmit={next} noValidate>
        <p className="form__step">Step 1 of 2</p>
        <h1>Create your account</h1>
        {formError && <Banner kind="error">{formError}</Banner>}
        <Field
          label="ID"
          autoComplete="username"
          placeholder="Letters and numbers only"
          value={id}
          maxLength={16}
          onChange={(e) => {
            setId(e.target.value.replace(/[^A-Za-z0-9]/g, '')) // 영문·숫자만 입력
            setIdError(null)
          }}
          error={idMessage}
          success={idOk ? 'This ID is available.' : null}
          hint={ID_HINT}
          trailing={
            <button type="button" className="btn btn--outline btn--check" onClick={() => void checkId()} disabled={checking || !id}>
              Check
            </button>
          }
        />
        <Field
          label="Password"
          type="password"
          autoComplete="new-password"
          placeholder="Enter a password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          onBlur={() => setTouched((t) => ({ ...t, password: true }))}
          error={passwordError}
        />
        <Field
          label="Confirm password"
          type="password"
          autoComplete="new-password"
          placeholder="Re-enter password"
          value={confirm}
          onChange={(e) => setConfirm(e.target.value)}
          onBlur={() => setTouched((t) => ({ ...t, confirm: true }))}
          error={confirmError}
        />
        <Field
          label="Date of birth"
          type="date"
          required
          value={birth}
          onChange={(e) => {
            setBirth(e.target.value)
            setBirthServerError(null)
          }}
          onBlur={() => setTouched((t) => ({ ...t, birth: true }))}
          min="1900-01-01"
          max={todayLocal()}
          error={birthError}
        />
        <Checkbox checked={terms} onChange={setTerms} link={{ label: 'View', doc: 'terms' }}>
          I agree to the Terms of Service (Required)
        </Checkbox>
        <Checkbox checked={privacy} onChange={setPrivacy} link={{ label: 'View', doc: 'privacy' }}>
          I agree to the Privacy Policy (Required)
        </Checkbox>
        <button type="submit" className="btn btn--primary btn--block" disabled={!canNext}>
          Next
        </button>
      </form>
    </Page>
  )
}

function SignUpStep2() {
  const { loginId, handleAuthError } = useAuth()
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [height, setHeight] = useState({ ft: '', inch: '' })
  const [weight, setWeight] = useState('')
  const [shoe, setShoe] = useState('')
  const [consent, setConsent] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [bodyErr, setBodyErr] = useState<BodyErrors>({})

  const toggle = (code: string) =>
    setSelected((s) => {
      const n = new Set(s)
      if (n.has(code)) n.delete(code)
      else n.add(code)
      return n
    })

  async function save(e: FormEvent) {
    e.preventDefault()
    if (!consent || busy) return
    const errs = bodyErrors({ height, weight, shoe })
    setBodyErr(errs)
    if (hasBodyErrors(errs)) return
    setBusy(true)
    setError(null)
    try {
      await api.putMyAllergies([...selected])
      const ft = Number(height.ft) || 0
      const inch = Number(height.inch) || 0
      await api.putBodyInfo({
        height_in: ft || inch ? ft * 12 + inch : null,
        weight_lb: weight ? Number(weight) : null,
        shoe_size_us: shoe || null,
      })
      if (loginId) writeConsent(loginId, 'granted')
      navigate({ view: 'home' }, { replace: true })
    } catch (err) {
      if (handleAuthError(err)) return
      setError('Something went wrong. Please try again.')
      setBusy(false)
    }
  }

  return (
    <Page width="form">
      <form className="form" onSubmit={save} noValidate>
        <p className="form__step">Step 2 of 2 · Optional</p>
        <h1>Personalize your checks</h1>
        {error && <Banner kind="error">{error}</Banner>}
        <ChipGroup label="Food allergies" options={FOOD_ALLERGENS} selected={selected} onToggle={toggle} />
        <BodyFields height={height} setHeight={setHeight} weight={weight} setWeight={setWeight} shoe={shoe} setShoe={setShoe} errors={bodyErr} />
        <Checkbox checked={consent} onChange={setConsent} link={{ label: 'View details', doc: 'health-data' }}>
          {SENSITIVE_CONSENT_SUMMARY} (Required to save this info)
        </Checkbox>
        <div className="form__row">
          <button type="button" className="btn btn--outline btn--block" onClick={() => navigate({ view: 'home' }, { replace: true })}>
            Skip
          </button>
          <button type="submit" className="btn btn--primary btn--block" disabled={!consent || busy}>
            Save
          </button>
        </div>
      </form>
    </Page>
  )
}

export function BodyFields({
  height,
  setHeight,
  weight,
  setWeight,
  shoe,
  setShoe,
  errors = {},
}: {
  height: { ft: string; inch: string }
  setHeight: (h: { ft: string; inch: string }) => void
  weight: string
  setWeight: (w: string) => void
  shoe: string
  setShoe: (s: string) => void
  errors?: BodyErrors
}) {
  const digits = (v: string) => v.replace(/[^0-9.]/g, '')
  return (
    <>
      <div className="form__row">
        <Field label="Height (ft)" inputMode="numeric" placeholder="5" value={height.ft} onChange={(e) => setHeight({ ...height, ft: digits(e.target.value) })} aria-invalid={errors.height ? true : undefined} />
        <Field label="Height (in)" inputMode="numeric" placeholder="7" value={height.inch} onChange={(e) => setHeight({ ...height, inch: digits(e.target.value) })} aria-invalid={errors.height ? true : undefined} />
        <Field label="Weight (lb)" inputMode="decimal" placeholder="150" value={weight} onChange={(e) => setWeight(digits(e.target.value))} error={errors.weight} />
      </div>
      {errors.height && (
        <p className="field__msg field__msg--error" role="alert">
          <AlertIcon /> {errors.height}
        </p>
      )}
      <Field label="Shoe size (US)" inputMode="decimal" placeholder="8.5" value={shoe} onChange={(e) => setShoe(digits(e.target.value))} error={errors.shoe} />
    </>
  )
}
