import { useCallback, useEffect, useRef, useState, type DragEvent } from 'react'
import { api } from '../api'
import { ApiError, NETWORK_ERROR } from '../api/client'
import type { CompletedAnalysis } from '../api/types'
import { CloseIcon, HistoryIcon, UploadIcon, WarningIcon } from '../components/icons'
import { Page } from '../components/Layout'
import { SearchBar } from '../components/SearchBar'
import { Shortcuts } from '../components/Shortcuts'
import { ResultTitle, ResultView } from '../components/Result'
import { Banner, Dialog } from '../components/ui'
import { useAuth } from '../lib/auth'
import { ACCEPTED_TYPES, convertImage, formatBytes, MAX_ORIGINAL_BYTES, TooLargeImageError } from '../lib/image'
import { navigate } from '../lib/nav'
import { OPENS_SITE_RESULT, resultPageUrl } from '../lib/resultPage'
import { discardPhoto, hasPhoto, keepPhoto, loadPhoto, takeNotice, takeReanalyze } from '../lib/storage'

const POLL_MS = 1000
const POLL_LIMIT_MS = 120_000
const ACCEPT = 'image/jpeg,image/png,image/webp'
const STEPS = [
  { title: 'Snap', desc: 'Take a photo of the product or its label.' },
  { title: 'Check', desc: 'We read the label and check it for your allergens.' },
  { title: 'Pick', desc: 'See similar new and used items from other sellers.' },
]

type Selected = { name: string; size: number; blob: Blob | null; previewUrl: string | null; error: string | null }
type Phase =
  | { kind: 'idle' }
  | { kind: 'uploading'; progress: number }
  | { kind: 'opening' } // 접수 완료, 사이트의 결과 페이지로 이동 중
  | { kind: 'analyzing' }
  | { kind: 'result'; analysis: CompletedAnalysis }
  | { kind: 'not_found' }
type Failure = { title: string; message: string; retryAfter?: number }

export function Home({ resultId }: { resultId: string | null }) {
  const { loginId, handleAuthError } = useAuth()
  const [selected, setSelected] = useState<Selected | null>(null)
  const [phase, setPhase] = useState<Phase>({ kind: 'idle' })
  const [failure, setFailure] = useState<Failure | null>(null)
  const [cooldownUntil, setCooldownUntil] = useState(0)
  const [now, setNow] = useState(Date.now())
  const [notice, setNotice] = useState<string | null>(null)
  const [dragging, setDragging] = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)
  const pollToken = useRef(0)
  const currentId = useRef<string | null>(null)
  const pickToken = useRef(0) // 사진을 고를 때마다 바뀜. 변환이 끝났을 때 이미 지운 사진이면 버린다

  // 화면을 떠나면 진행 중이던 변환 결과를 버린다
  useEffect(() => () => void pickToken.current++, [])

  // 사진 미리보기 URL 정리
  useEffect(() => () => {
    if (selected?.previewUrl) URL.revokeObjectURL(selected.previewUrl)
  }, [selected?.previewUrl])

  // 429 남은 시간 표시용
  useEffect(() => {
    if (cooldownUntil <= Date.now()) return
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [cooldownUntil])
  const cooldown = Math.max(0, Math.ceil((cooldownUntil - now) / 1000))

  // 비회원이 결과 없이 홈에 오면(로그인 화면에서 뒤로 가기·로고) 재분석용으로 보관한 사진을 지운다
  useEffect(() => {
    if (!loginId && !resultId) discardPhoto()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // 홈에 한 번 띄우는 안내
  useEffect(() => {
    if (takeNotice() === 'session_expired') setNotice('Your session expired. Please sign in again.')
  }, [])

  const reset = useCallback(() => {
    pollToken.current++
    pickToken.current++
    currentId.current = null
    setSelected(null)
    setPhase({ kind: 'idle' })
  }, [])

  // 결과 페이지에서 뒤로 가기로 돌아오면(브라우저가 이전 화면을 그대로 되살린 경우) 업로드 화면을 비운다
  useEffect(() => {
    const onShow = (e: PageTransitionEvent) => {
      if (!e.persisted) return
      discardPhoto()
      reset()
    }
    window.addEventListener('pageshow', onShow)
    return () => window.removeEventListener('pageshow', onShow)
  }, [reset])

  const fail = useCallback((f: Failure) => {
    pollToken.current++
    discardPhoto() // 실패하면 사진은 바로 삭제
    setFailure(f)
  }, [])

  const errorToFailure = (err: unknown): Failure => {
    if (err instanceof ApiError) {
      if (err.status === 429) {
        const s = err.retryAfter ?? 30
        return { title: 'Too many requests', message: `Allergens were not checked.\nTry again in ${s}s.`, retryAfter: s }
      }
      if (err.code === NETWORK_ERROR) return { title: "You're offline", message: 'Allergens were not checked.\nCheck your connection and upload the photo again.' }
      if (err.status === 413) return { title: 'This photo is too large', message: 'Allergens were not checked.\nTry a smaller photo or crop it to the label.' }
      if (err.code === 'OCR_FAILED') return { title: "We couldn't read this photo", message: 'Allergens were not checked.\nTry a clearer, well-lit photo of the product.' }
    }
    return { title: "We couldn't analyze this photo", message: 'Allergens were not checked.\nPlease upload the photo again.' }
  }

  // 결과 확인: 1초마다, 최대 120초
  const poll = useCallback(
    async (id: string) => {
      const token = ++pollToken.current
      currentId.current = id
      setPhase({ kind: 'analyzing' })
      const started = Date.now()
      while (token === pollToken.current) {
        try {
          const a = await api.getAnalysis(id)
          if (token !== pollToken.current) return
          if (a.state === 'completed') {
            if (loginId) discardPhoto() // 회원은 완료되면 바로 삭제, 비회원은 로그인 후 재분석을 위해 보관
            setPhase({ kind: 'result', analysis: a })
            return
          }
          if (a.state === 'failed') {
            fail(errorToFailure(new ApiError(200, a.error.code, a.error.message, a.error.retryable, null)))
            return
          }
        } catch (err) {
          if (token !== pollToken.current) return
          if (handleAuthError(err)) return
          if (err instanceof ApiError && err.status === 404) {
            discardPhoto() // 결과가 없으면 다시 분석할 수 없으므로 사진도 지운다
            setPhase({ kind: 'not_found' })
            return
          }
          fail(errorToFailure(err))
          return
        }
        if (Date.now() - started > POLL_LIMIT_MS) {
          fail({ title: 'This is taking too long', message: 'Allergens were not checked.\nPlease upload the photo again.' })
          return
        }
        await new Promise((r) => setTimeout(r, POLL_MS))
      }
    },
    [fail, handleAuthError, loginId],
  )

  const submitBlob = useCallback(
    async (blob: Blob, replace: boolean) => {
      setPhase({ kind: 'uploading', progress: 0 })
      // 회원은 로그인 뒤 재분석이 필요 없으므로 사진을 남기지 않는다
      if (loginId) discardPhoto()
      else await keepPhoto(blob)
      try {
        const accepted = await api.submitAnalysis(blob, (p) => setPhase({ kind: 'uploading', progress: p }))
        // 결과는 사이트의 결과 페이지에서 본다(같은 탭 이동, 뒤로 가기로 이 홈에 돌아옴).
        // 비회원 사진은 sessionStorage에 남아 있어 사이트에서 로그인 후 다시 분석할 때 쓴다(같은 주소라 공유됨)
        if (OPENS_SITE_RESULT) {
          setPhase({ kind: 'opening' })
          window.location.assign(resultPageUrl(accepted.analysis_id))
          return
        }
        // 접수 직후 주소에 결과 번호를 붙여 분석 중 새로고침에도 이어서 기다린다
        navigate({ result: accepted.analysis_id }, { replace })
        void poll(accepted.analysis_id)
      } catch (err) {
        if (handleAuthError(err)) return
        const f = errorToFailure(err)
        if (f.retryAfter) setCooldownUntil(Date.now() + f.retryAfter * 1000)
        fail(f)
      }
    },
    [fail, handleAuthError, loginId, poll],
  )

  // 주소의 result가 바뀌면(새로고침·뒤로 가기·앞으로 가기) 그에 맞춰 화면을 맞춘다
  useEffect(() => {
    if (!resultId) {
      if (currentId.current || phase.kind === 'result' || phase.kind === 'not_found' || phase.kind === 'analyzing') {
        discardPhoto() // 결과에서 나가면(뒤로 가기·로고) 비회원이 보관한 사진도 지운다
        reset()
      }
      return
    }
    if (resultId === currentId.current) return
    if (!/^[A-Za-z0-9_-]{1,128}$/.test(resultId)) {
      discardPhoto()
      currentId.current = resultId
      setPhase({ kind: 'not_found' })
      return
    }
    // 다른 결과로 들어왔으면 고르던 사진을 비운다. 남의 결과 옆에 이 사진이 보이면 안 된다
    pickToken.current++
    setSelected(null)
    void poll(resultId)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [resultId])

  // 비회원 결과에서 로그인했으면 보관한 사진으로 다시 분석
  useEffect(() => {
    if (!loginId || !takeReanalyze()) return
    void (async () => {
      const blob = hasPhoto() ? await loadPhoto() : null
      if (!blob) {
        reset()
        navigate({ view: 'home' }, { replace: true })
        setNotice('Upload the photo again to see allergy checks.')
        return
      }
      setSelected({ name: 'photo.jpg', size: blob.size, blob, previewUrl: URL.createObjectURL(blob), error: null })
      void submitBlob(blob, true) // 이전(비회원) 결과로 돌아가지 않도록 주소를 덮어씀
    })()
  }, [loginId, reset, submitBlob])

  async function choose(file: File | undefined) {
    if (!file) return
    const token = ++pickToken.current
    discardPhoto() // 새 사진을 고르면 이전 보관 사진 삭제
    setNotice(null)
    // 변환 전에 형식과 크기를 먼저 확인한다
    const precheck = !ACCEPTED_TYPES.includes(file.type)
      ? 'Please choose a JPG, PNG, or WebP image.'
      : file.size > MAX_ORIGINAL_BYTES
        ? `This file is too large. Please choose a photo under ${formatBytes(MAX_ORIGINAL_BYTES)}.`
        : null
    if (precheck) {
      setSelected({ name: file.name, size: file.size, blob: null, previewUrl: null, error: precheck })
      return
    }
    setSelected({ name: file.name, size: file.size, blob: null, previewUrl: null, error: null })
    try {
      const blob = await convertImage(file)
      if (token !== pickToken.current) return
      setSelected({ name: file.name, size: file.size, blob, previewUrl: URL.createObjectURL(blob), error: null })
    } catch (err) {
      if (token !== pickToken.current) return
      const msg =
        err instanceof TooLargeImageError
          ? 'This photo is too large. Try a smaller photo or crop it to the label.'
          : "This file can't be opened. Please choose a JPG, PNG, or WebP image."
      setSelected({ name: file.name, size: file.size, blob: null, previewUrl: null, error: msg })
    }
  }

  function onDrop(e: DragEvent) {
    e.preventDefault()
    setDragging(false)
    void choose(e.dataTransfer.files[0])
  }

  function newUpload() {
    discardPhoto()
    reset()
    navigate({ view: 'home' })
  }

  function closeFailure() {
    const wasRateLimited = failure?.retryAfter
    setFailure(null)
    reset()
    if (resultId) navigate({ view: 'home' }, { replace: true })
    if (!wasRateLimited) setCooldownUntil(0)
  }

  const busy = phase.kind === 'uploading' || phase.kind === 'analyzing' || phase.kind === 'opening'
  const converting = selected !== null && !selected.blob && !selected.error
  const canSubmit = !!selected?.blob && !busy && cooldown === 0

  // ---- 결과 / 분석 중 / 결과 없음 ----
  if (phase.kind === 'analyzing' || phase.kind === 'result' || phase.kind === 'not_found') {
    return (
      <Page width="wide">
        <ResultTitle onNewUpload={newUpload} />
        {phase.kind === 'analyzing' && (
          <div className="analyzing" role="status" aria-live="polite">
            <div className="card card--tint analyzing__box">
              <span className="spinner" aria-hidden="true" />
              <p>Analyzing ingredients…</p>
            </div>
            <div className="skeletons" aria-hidden="true">
              <div className="skeleton" />
              <div className="skeleton" />
              <div className="skeleton" />
            </div>
          </div>
        )}
        {phase.kind === 'not_found' && (
          <div className="center-notice center-notice--spaced">
            <WarningIcon size={44} />
            <h2>Result not found</h2>
            <p>This result isn't available. Please upload a new photo.</p>
          </div>
        )}
        {phase.kind === 'result' && (
          <ResultView
            analysis={phase.analysis}
            photoUrl={selected?.previewUrl ?? null}
            isGuest={!loginId}
            onSignIn={() => {
              // 로그인 후 뒤로 가기로 볼 수 없는 비회원 결과에 돌아가지 않도록 현재 기록을 홈으로 바꿔 둔다
              navigate({ view: 'home' }, { replace: true })
              navigate({ view: 'signin', next: 'reanalyze' })
            }}
          />
        )}
        {failure && <FailureDialog failure={failure} onClose={closeFailure} />}
      </Page>
    )
  }

  // ---- 메인: 브라우저(검색창·바로가기) + 아래 사진 분석(웹과 같은 로직) ----
  return (
    <Page width="wide">
      <section className="browser" aria-label="Browse">
        <SearchBar />
        <Shortcuts />
      </section>
      <hr className="browser__divider" />
      <div className="home">
        <div className="home__intro">
          <h1 className="home__title">
            Snap a product.
            <br />
            Find similar picks.
          </h1>
          <p className="home__lead">Take a photo in the store. We'll show similar products and check them for your allergens.</p>
        </div>

        <div className="home__upload">
          {notice && <Banner kind="info">{notice}</Banner>}

          {!selected ? (
            <div
              className={`dropzone${dragging ? ' is-dragging' : ''}`}
              onDragOver={(e) => {
                e.preventDefault()
                setDragging(true)
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={onDrop}
            >
              <UploadIcon />
              <p className="dropzone__title">Take or upload a photo of a product</p>
              <p className="dropzone__hint">Include the ingredient label for allergy checks</p>
              <button type="button" className="btn btn--outline btn--sm" onClick={() => inputRef.current?.click()}>
                Browse
              </button>
            </div>
          ) : (
            <div className={`dropzone dropzone--selected${selected.error ? ' is-error' : ''}`}>
              <div className="file-row">
                {selected.previewUrl ? <img className="thumb" src={selected.previewUrl} alt="" /> : <div className="thumb" aria-hidden="true" />}
                <div className="file-row__info">
                  <p className="file-row__name">{selected.name}</p>
                  <p className="file-row__size">{formatBytes(selected.size)}</p>
                </div>
                <button
                  type="button"
                  className="icon-btn"
                  aria-label="Remove photo"
                  disabled={phase.kind === 'uploading' || phase.kind === 'opening'}
                  onClick={() => {
                    pickToken.current++
                    discardPhoto()
                    setSelected(null)
                  }}
                >
                  <CloseIcon />
                </button>
              </div>
              {phase.kind === 'uploading' && (
                <div className="progress">
                  <div className="progress__label">
                    <span>Uploading…</span>
                    <span>{Math.round(phase.progress * 100)}%</span>
                  </div>
                  <div className="progress__track" role="progressbar" aria-label="Upload progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(phase.progress * 100)}>
                    <div className="progress__fill" style={{ width: `${phase.progress * 100}%` }} />
                  </div>
                </div>
              )}
            </div>
          )}
          {selected?.error && (
            <p className="field__msg field__msg--error" role="alert">
              {selected.error}
            </p>
          )}
          <input
            ref={inputRef}
            type="file"
            accept={ACCEPT}
            hidden
            onChange={(e) => {
              void choose(e.target.files?.[0])
              e.target.value = ''
            }}
          />

          <button type="button" className="btn btn--primary btn--block" disabled={!canSubmit} onClick={() => selected?.blob && void submitBlob(selected.blob, false)}>
            {phase.kind === 'opening' ? 'Opening results…' : phase.kind === 'uploading' ? 'Uploading…' : converting ? 'Preparing photo…' : cooldown > 0 ? `Try again in ${cooldown}s` : 'Submit'}
          </button>
          <button type="button" className="btn btn--outline btn--block" disabled={busy} onClick={() => navigate(loginId ? { view: 'recent' } : { view: 'signin', next: 'recent' })}>
            <HistoryIcon /> Recent recommendations
          </button>
        </div>

        <section className="home__how" aria-labelledby="how-it-works">
          <h2 id="how-it-works">How it works</h2>
          <ol className="steps">
            {STEPS.map((step, i) => (
              <li key={step.title} className="step">
                <span className="step__num" aria-hidden="true">
                  {i + 1}
                </span>
                <div>
                  <p className="step__title">{step.title}</p>
                  <p className="step__desc">{step.desc}</p>
                </div>
              </li>
            ))}
          </ol>
          {!loginId && (
            <p className="home__hint">
              <button type="button" className="link" disabled={busy} onClick={() => navigate({ view: 'signin' })}>
                Sign in
              </button>{' '}
              to check for your allergens.
            </p>
          )}
        </section>
      </div>
      {failure && <FailureDialog failure={failure} onClose={closeFailure} />}
    </Page>
  )
}

function FailureDialog({ failure, onClose }: { failure: Failure; onClose: () => void }) {
  return (
    <Dialog
      title={failure.title}
      icon={<WarningIcon size={40} className="danger" />}
      actions={
        <button type="button" className="btn btn--primary btn--block" onClick={onClose}>
          Upload again
        </button>
      }
    >
      {failure.message.split('\n').map((line) => (
        <p key={line}>{line}</p>
      ))}
    </Dialog>
  )
}
