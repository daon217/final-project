import { useEffect, useId, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { displayUrl, ENGINES, loadEngine, openUrl, resolveInput, saveEngine, toWebUrl, type Engine } from '../lib/search'
import { CheckIcon, ChevronDownIcon, GlobeIcon, SearchIcon } from './icons'

type Suggestion = { kind: 'url' | 'search'; label: string; href: string }

// 검색엔진 표시: 실제 로고 대신 글자 배지(상표 로고를 쓰지 않음)
function EngineBadge({ engine }: { engine: Engine }) {
  return (
    <span className={`engine-badge engine-badge--${engine.id}`} aria-hidden="true">
      {engine.letter}
    </span>
  )
}

export function SearchBar() {
  const [engine, setEngine] = useState<Engine>(loadEngine)
  const [menuOpen, setMenuOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [focused, setFocused] = useState(false)
  const [active, setActive] = useState(0)
  const rootRef = useRef<HTMLDivElement>(null)
  const engineBtnRef = useRef<HTMLButtonElement>(null)
  const menuRef = useRef<HTMLUListElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const listId = useId()
  const menuId = useId()

  const q = query.trim()
  const url = toWebUrl(q)
  const suggestions: Suggestion[] = q
    ? [
        ...(url ? [{ kind: 'url' as const, label: `Go to ${displayUrl(url)}`, href: url }] : []),
        { kind: 'search' as const, label: `Search ${engine.name} for “${q}”`, href: engine.search(q) },
      ]
    : []
  const showList = focused && suggestions.length > 0 && !menuOpen
  const current = Math.min(active, Math.max(0, suggestions.length - 1))

  // 메뉴 밖을 누르면 닫는다(메뉴는 팝업이 아니라 목록이라 바깥 클릭·Esc로 닫힘)
  useEffect(() => {
    if (!menuOpen) return
    const onDown = (e: PointerEvent) => {
      if (!rootRef.current?.contains(e.target as Node)) setMenuOpen(false)
    }
    document.addEventListener('pointerdown', onDown)
    menuRef.current?.querySelector<HTMLElement>('[aria-checked="true"]')?.focus()
    return () => document.removeEventListener('pointerdown', onDown)
  }, [menuOpen])

  function chooseEngine(next: Engine) {
    setEngine(next)
    saveEngine(next.id)
    setMenuOpen(false)
    inputRef.current?.focus()
  }

  function onMenuKey(e: KeyboardEvent<HTMLUListElement>) {
    const items = Array.from(menuRef.current?.querySelectorAll<HTMLElement>('[role="menuitemradio"]') ?? [])
    const i = items.indexOf(document.activeElement as HTMLElement)
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      const n = e.key === 'ArrowDown' ? (i + 1) % items.length : (i - 1 + items.length) % items.length
      items[n]?.focus()
    } else if (e.key === 'Escape' || e.key === 'Tab') {
      if (e.key === 'Escape') e.preventDefault()
      setMenuOpen(false)
      engineBtnRef.current?.focus()
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault()
    const pick = showList ? suggestions[current] : null
    const dest = pick ?? resolveInput(query, engine)
    if (dest) openUrl(dest.href)
  }

  function onInputKey(e: KeyboardEvent<HTMLInputElement>) {
    if (!showList) return
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      setActive((current + 1) % suggestions.length)
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setActive((current - 1 + suggestions.length) % suggestions.length)
    } else if (e.key === 'Escape') {
      setFocused(false)
    }
  }

  return (
    <div className="searchbar" ref={rootRef}>
      <form className={`searchbar__box${q ? ' has-text' : ''}`} role="search" onSubmit={submit}>
        <button
          ref={engineBtnRef}
          type="button"
          className={`searchbar__engine${menuOpen ? ' is-open' : ''}`}
          aria-haspopup="menu"
          aria-expanded={menuOpen}
          aria-controls={menuOpen ? menuId : undefined}
          aria-label={`Search engine: ${engine.name}`}
          onClick={() => setMenuOpen((o) => !o)}
        >
          <EngineBadge engine={engine} />
          <span className="searchbar__engine-name">{engine.name}</span>
          <ChevronDownIcon />
        </button>
        <input
          ref={inputRef}
          className="searchbar__input"
          type="text"
          inputMode="url"
          enterKeyHint="go"
          autoComplete="off"
          autoCapitalize="off"
          spellCheck={false}
          maxLength={2048}
          placeholder={`Search ${engine.name} or type a URL`}
          aria-label="Search or type a URL"
          role="combobox"
          aria-expanded={showList}
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={showList ? `${listId}-${current}` : undefined}
          value={query}
          onChange={(e) => {
            setQuery(e.target.value)
            setActive(0)
          }}
          onFocus={() => setFocused(true)}
          onBlur={() => setFocused(false)}
          onKeyDown={onInputKey}
        />
        <button type="submit" className="searchbar__go" aria-label="Search" disabled={!q}>
          <SearchIcon />
        </button>
      </form>

      {menuOpen && (
        <ul id={menuId} ref={menuRef} className="menu-panel searchbar__menu" role="menu" aria-label="Search engine" onKeyDown={onMenuKey}>
          {ENGINES.map((e) => (
            <li key={e.id} role="none">
              <button type="button" role="menuitemradio" aria-checked={e.id === engine.id} className="menu-panel__item" onClick={() => chooseEngine(e)}>
                <EngineBadge engine={e} />
                <span className="menu-panel__label">{e.name}</span>
                {e.id === engine.id && <CheckIcon className="menu-panel__check" />}
              </button>
            </li>
          ))}
        </ul>
      )}

      {/* 입력 중 제안: 주소면 "이동"이 먼저, 그다음 "검색" */}
      <ul id={listId} className="menu-panel searchbar__suggest" role="listbox" aria-label="Suggestions" hidden={!showList}>
        {suggestions.map((s, i) => (
          <li
            key={s.kind}
            id={`${listId}-${i}`}
            role="option"
            aria-selected={i === current}
            className={`menu-panel__item${i === current ? ' is-active' : ''}`}
            // 입력칸의 blur보다 먼저 처리해야 눌린다
            onPointerDown={(e) => {
              e.preventDefault()
              openUrl(s.href)
            }}
            onPointerEnter={() => setActive(i)}
          >
            {s.kind === 'url' ? <GlobeIcon /> : <SearchIcon size={18} />}
            <span className="menu-panel__label">{s.label}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}
