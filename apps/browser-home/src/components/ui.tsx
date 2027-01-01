import { useEffect, useId, useRef, type InputHTMLAttributes, type ReactNode } from 'react'
import { openLegal, type LegalDoc } from '../lib/legal'
import { AlertIcon, CheckCircleIcon, InfoIcon } from './icons'

// ---- 입력칸 ----
type FieldProps = InputHTMLAttributes<HTMLInputElement> & {
  label: string
  error?: string | null
  hint?: ReactNode
  success?: string | null
  trailing?: ReactNode
}

export function Field({ label, error, hint, success, trailing, id, ...input }: FieldProps) {
  const autoId = useId()
  const inputId = id ?? autoId
  const msgId = `${inputId}-msg`
  const message = error ?? success ?? null
  return (
    <div className="field">
      <label htmlFor={inputId} className="field__label">
        {label}
      </label>
      <div className="field__row">
        <input
          id={inputId}
          className={`field__input${error ? ' is-error' : ''}`}
          aria-invalid={error ? true : undefined}
          aria-describedby={message || hint ? msgId : undefined}
          {...input}
        />
        {trailing}
      </div>
      {error ? (
        <p id={msgId} className="field__msg field__msg--error" role="alert">
          <AlertIcon /> {error}
        </p>
      ) : success ? (
        <p id={msgId} className="field__msg field__msg--success" role="status">
          <CheckCircleIcon /> {success}
        </p>
      ) : hint ? (
        <p id={msgId} className="field__msg">
          {hint}
        </p>
      ) : null}
    </div>
  )
}

// ---- 체크박스(기본은 빈 상자) ----
export function Checkbox({
  checked,
  onChange,
  children,
  link,
}: {
  checked: boolean
  onChange: (v: boolean) => void
  children: ReactNode
  link?: { label: string; doc: LegalDoc }
}) {
  return (
    <div className="checkbox">
      <label className="checkbox__label">
        <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
        <span>{children}</span>
      </label>
      {link && (
        <button type="button" className="checkbox__link" onClick={() => openLegal(link.doc)}>
          {link.label}
        </button>
      )}
    </div>
  )
}

// ---- 알레르기 칩 ----
export function ChipGroup({
  label,
  options,
  selected,
  onToggle,
  disabled,
}: {
  label: string
  options: { code: string; label: string }[]
  selected: Set<string>
  onToggle: (code: string) => void
  disabled?: boolean
}) {
  return (
    <fieldset className="chips" disabled={disabled}>
      <legend className="chips__legend">{label}</legend>
      <div className="chips__list">
        {options.map((o) => {
          const on = selected.has(o.code)
          return (
            <button key={o.code} type="button" className={`chip${on ? ' is-on' : ''}`} aria-pressed={on} onClick={() => onToggle(o.code)}>
              {on && <span aria-hidden="true">✓ </span>}
              {o.label}
            </button>
          )
        })}
      </div>
    </fieldset>
  )
}

// ---- 배너 ----
export function Banner({ kind, children }: { kind: 'error' | 'info'; children: ReactNode }) {
  return (
    <div className={`banner banner--${kind}`} role={kind === 'error' ? 'alert' : 'status'}>
      {kind === 'error' ? <AlertIcon /> : <InfoIcon />}
      <span>{children}</span>
    </div>
  )
}

// ---- 가운데 팝업: 버튼으로만 닫힘(바깥 클릭·Esc로 닫히지 않음) ----
export function Dialog({
  title,
  icon,
  children,
  actions,
}: {
  title: string
  icon?: ReactNode
  children?: ReactNode
  actions: ReactNode
}) {
  const ref = useRef<HTMLDivElement>(null)
  const titleId = useId()
  const bodyId = useId()

  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null
    const node = ref.current
    // 입력칸이 있는 팝업은 data-autofocus 칸부터, 아니면 첫 버튼부터
    const initial = node?.querySelector<HTMLElement>('[data-autofocus]') ?? node?.querySelector<HTMLElement>('button')
    initial?.focus()
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') e.preventDefault()
      if (e.key !== 'Tab' || !node) return
      const items = Array.from(node.querySelectorAll<HTMLElement>('button, [href], input'))
      if (items.length === 0) return
      const first = items[0]
      const last = items[items.length - 1]
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault()
        last.focus()
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault()
        first.focus()
      }
    }
    document.addEventListener('keydown', onKey)
    document.body.style.overflow = 'hidden'
    return () => {
      document.removeEventListener('keydown', onKey)
      document.body.style.overflow = ''
      prev?.focus?.()
    }
  }, [])

  return (
    <div className="overlay">
      <div ref={ref} className="dialog" role="alertdialog" aria-modal="true" aria-labelledby={titleId} aria-describedby={children ? bodyId : undefined}>
        {icon && <div className="dialog__icon">{icon}</div>}
        <h2 id={titleId} className="dialog__title">
          {title}
        </h2>
        {children && (
          <div id={bodyId} className="dialog__body">
            {children}
          </div>
        )}
        <div className="dialog__actions">{actions}</div>
      </div>
    </div>
  )
}
