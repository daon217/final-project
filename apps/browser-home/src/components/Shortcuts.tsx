import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent, type PointerEvent as ReactPointerEvent } from 'react'
import { toWebUrl } from '../lib/search'
import { initial, isDuplicate, MAX_SHORTCUTS, move, NAME_MAX, siteName, useShortcuts, type Shortcut } from '../lib/shortcuts'
import { CloseIcon, PencilIcon, PlusIcon, TrashIcon } from './icons'
import { Dialog, Field } from './ui'

type DialogState = { mode: 'add' } | { mode: 'edit'; item: Shortcut } | null
type Removed = { item: Shortcut; index: number }

const UNDO_MS = 5000
const SLIDE = 'transform 200ms cubic-bezier(0.2, 0, 0, 1)'
const reducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches

type Drag = {
  id: string
  pointerId: number
  startX: number // 누른 지점
  startY: number
  slotX: number // 누를 때 그 타일 칸의 위치(격자 안 좌표)
  slotY: number
  x: number // 지금 포인터 위치
  y: number
}
type Slot = { x: number; y: number }

export function Shortcuts() {
  const { items, update, newId } = useShortcuts()
  const [editing, setEditing] = useState(false)
  const [dialog, setDialog] = useState<DialogState>(null)
  const [removed, setRemoved] = useState<Removed | null>(null)
  const [draggingId, setDraggingId] = useState<string | null>(null)
  const [announce, setAnnounce] = useState('')
  const drag = useRef<Drag | null>(null)
  const gridRef = useRef<HTMLUListElement>(null)
  const slots = useRef(new Map<string, Slot>()) // 지난번 그린 각 칸의 위치(미끄러짐 계산용)
  const full = items.length >= MAX_SHORTCUTS
  // 바로가기를 모두 지우면 편집 모드도 끝낸다(화면에서 바로 판단)
  const isEditing = editing && items.length > 0

  // 되돌리기 알림은 5초 뒤 사라진다
  useEffect(() => {
    if (!removed) return
    const t = setTimeout(() => setRemoved(null), UNDO_MS)
    return () => clearTimeout(t)
  }, [removed])

  function remove(item: Shortcut) {
    const index = items.findIndex((s) => s.id === item.id)
    if (index < 0) return
    update((list) => list.filter((s) => s.id !== item.id))
    setRemoved({ item, index })
    setDialog(null)
  }

  function undo() {
    if (!removed) return
    const { item, index } = removed
    update((list) => (list.length >= MAX_SHORTCUTS || list.some((s) => s.id === item.id) ? list : [...list.slice(0, index), item, ...list.slice(index)]))
    setRemoved(null)
  }

  function save(values: { name: string; url: string }) {
    if (dialog?.mode === 'edit') {
      const id = dialog.item.id
      update((list) => list.map((s) => (s.id === id ? { ...s, ...values } : s)))
    } else {
      update((list) => (list.length >= MAX_SHORTCUTS ? list : [...list, { id: newId(), ...values }]))
    }
    setDialog(null)
  }

  // ---- 칸 위치 도우미: li의 격자 안 위치(타일에 준 transform의 영향을 받지 않음) ----
  const liOf = (id: string) => gridRef.current?.querySelector<HTMLElement>(`li[data-id="${CSS.escape(id)}"]`) ?? null
  const tileOf = (li: HTMLElement | null) => (li?.firstElementChild as HTMLElement | null) ?? null

  // 끄는 타일을 포인터 밑에 둔다: 포인터가 움직인 만큼 - 칸이 옮겨 간 만큼
  function placeDragged() {
    const d = drag.current
    const li = d && liOf(d.id)
    const tile = tileOf(li)
    if (!d || !li || !tile) return
    const dx = d.x - d.startX - (li.offsetLeft - d.slotX)
    const dy = d.y - d.startY - (li.offsetTop - d.slotY)
    tile.style.transition = 'box-shadow 150ms'
    tile.style.transform = `translate3d(${dx}px, ${dy}px, 0) scale(1.06)`
  }

  // 순서가 바뀐 뒤: 다른 타일은 옛 자리에서 새 자리로 미끄러지고(FLIP), 끄는 타일은 포인터 밑에 그대로
  useLayoutEffect(() => {
    const grid = gridRef.current
    if (!grid) return
    const next = new Map<string, Slot>()
    const animate = !reducedMotion()
    grid.querySelectorAll<HTMLElement>('li[data-id]').forEach((li) => {
      const id = li.dataset.id!
      const now = { x: li.offsetLeft, y: li.offsetTop }
      next.set(id, now)
      const before = slots.current.get(id)
      const tile = tileOf(li)
      if (!before || !tile || id === drag.current?.id || !animate) return
      const dx = before.x - now.x
      const dy = before.y - now.y
      if (!dx && !dy) return
      tile.style.transition = 'none'
      tile.style.transform = `translate3d(${dx}px, ${dy}px, 0)`
      requestAnimationFrame(() => {
        tile.style.transition = SLIDE
        tile.style.transform = ''
      })
    })
    slots.current = next
    placeDragged()
  })

  // ---- 편집 모드에서 순서 바꾸기: 손가락·마우스로 끌기 ----
  function onPointerDown(e: ReactPointerEvent<HTMLElement>, id: string) {
    if (!isEditing || e.button !== 0) return
    if ((e.target as HTMLElement).closest('button')) return // 연필·× 버튼은 끌기가 아님
    const li = liOf(id)
    if (!li) return
    e.currentTarget.setPointerCapture(e.pointerId)
    drag.current = { id, pointerId: e.pointerId, startX: e.clientX, startY: e.clientY, slotX: li.offsetLeft, slotY: li.offsetTop, x: e.clientX, y: e.clientY }
    setDraggingId(id)
  }

  function onPointerMove(e: ReactPointerEvent<HTMLElement>) {
    const d = drag.current
    const grid = gridRef.current
    if (!d || d.pointerId !== e.pointerId || !grid) return
    d.x = e.clientX
    d.y = e.clientY
    placeDragged()
    // 포인터에서 가장 가까운 칸으로 옮긴다(칸 사이 빈틈에서도 자연스럽게)
    const box = grid.getBoundingClientRect()
    let target: string | null = null
    let best = Infinity
    grid.querySelectorAll<HTMLElement>('li[data-id]').forEach((li) => {
      const cx = box.left + li.offsetLeft + li.offsetWidth / 2
      const cy = box.top + li.offsetTop + li.offsetHeight / 2
      const dist = (cx - e.clientX) ** 2 + (cy - e.clientY) ** 2
      if (dist < best) {
        best = dist
        target = li.dataset.id!
      }
    })
    if (!target || target === d.id) return
    const to: string = target
    update((list) => move(list, list.findIndex((s) => s.id === d.id), list.findIndex((s) => s.id === to)))
  }

  function onPointerEnd(e: ReactPointerEvent<HTMLElement>) {
    const d = drag.current
    if (!d || d.pointerId !== e.pointerId) return
    drag.current = null
    setDraggingId(null)
    // 놓으면 빈 칸으로 스르르 들어간다
    const tile = tileOf(liOf(d.id))
    if (tile) {
      tile.style.transition = reducedMotion() ? 'none' : `${SLIDE}, box-shadow 150ms`
      tile.style.transform = ''
    }
    const index = items.findIndex((s) => s.id === d.id)
    const item = items[index]
    if (item) setAnnounce(`${item.name} moved to position ${index + 1} of ${items.length}.`)
  }

  // ---- 키보드로 순서 바꾸기(끌기만이 유일한 방법이 되지 않게) ----
  function onTileKey(e: KeyboardEvent<HTMLElement>, item: Shortcut) {
    if (!isEditing) return
    const cols = gridRef.current ? getComputedStyle(gridRef.current).gridTemplateColumns.split(' ').length : 4
    const delta = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -cols, ArrowDown: cols }[e.key]
    if (delta === undefined) return
    e.preventDefault()
    const from = items.findIndex((s) => s.id === item.id)
    const to = Math.max(0, Math.min(items.length - 1, from + delta))
    if (to === from) return
    update((list) => move(list, from, to))
    setAnnounce(`${item.name} moved to position ${to + 1} of ${items.length}.`)
    // 옮긴 타일에 초점을 유지한다
    requestAnimationFrame(() => tileOf(liOf(item.id))?.focus())
  }

  return (
    <section className="shortcuts" aria-labelledby="shortcuts-title">
      <div className="shortcuts__head">
        <h2 id="shortcuts-title" className="shortcuts__title">
          Shortcuts
        </h2>
        {isEditing && <p className="shortcuts__hint desktop-only">Drag a shortcut to move it. Pencil to edit, × to remove.</p>}
        {items.length > 0 &&
          (isEditing ? (
            <button type="button" className="btn btn--primary btn--sm shortcuts__done" onClick={() => setEditing(false)}>
              Done
            </button>
          ) : (
            <button type="button" className="link shortcuts__edit" onClick={() => setEditing(true)}>
              Edit
            </button>
          ))}
      </div>

      {isEditing && <p className="shortcuts__hint shortcuts__hint--box mobile-only">Drag a shortcut to move it. Tap the pencil to edit or × to remove.</p>}

      {items.length === 0 && (
        <div className="shortcuts__empty">
          <p className="strong">No shortcuts yet</p>
          <p className="muted">Add the sites you visit often.</p>
        </div>
      )}

      <ul ref={gridRef} className={`shortcuts__grid${isEditing ? ' is-editing' : ''}`}>
        {items.map((s, i) => (
          <li key={s.id} data-id={s.id} className={draggingId === s.id ? 'is-drop-slot' : undefined}>
            {isEditing ? (
              <div
                className={`tile tile--edit${draggingId === s.id ? ' is-dragging' : ''}`}
                tabIndex={0}
                role="group"
                aria-label={`${s.name}, position ${i + 1} of ${items.length}. Use arrow keys to move.`}
                aria-roledescription="movable shortcut"
                onPointerDown={(e) => onPointerDown(e, s.id)}
                onPointerMove={onPointerMove}
                onPointerUp={onPointerEnd}
                onPointerCancel={onPointerEnd}
                onKeyDown={(e) => onTileKey(e, s)}
              >
                <span className="tile__icon" aria-hidden="true">
                  {initial(s.name)}
                </span>
                <span className="tile__name">{s.name}</span>
                <button type="button" className="tile__badge tile__badge--remove" aria-label={`Remove ${s.name}`} onClick={() => remove(s)}>
                  <CloseIcon size={14} />
                </button>
                <button type="button" className="tile__badge tile__badge--edit" aria-label={`Edit ${s.name}`} onClick={() => setDialog({ mode: 'edit', item: s })}>
                  <PencilIcon />
                </button>
              </div>
            ) : (
              // 같은 탭에서 그 사이트로 이동
              <a className="tile" href={s.url} title={s.url}>
                <span className="tile__icon" aria-hidden="true">
                  {initial(s.name)}
                </span>
                <span className="tile__name">{s.name}</span>
              </a>
            )}
          </li>
        ))}
        {!full && (
          <li>
            <button type="button" className="tile tile--add" onClick={() => setDialog({ mode: 'add' })}>
              <span className="tile__icon" aria-hidden="true">
                <PlusIcon />
              </span>
              <span className="tile__name">Add shortcut</span>
            </button>
          </li>
        )}
      </ul>
      {full && <p className="small-note">You can add up to {MAX_SHORTCUTS} shortcuts. Remove one to add another.</p>}

      <p className="visually-hidden" aria-live="polite">
        {announce}
      </p>

      {removed && (
        <div className="toast" role="status">
          <span>{removed.item.name} removed from shortcuts.</span>
          <button type="button" className="toast__action" onClick={undo}>
            Undo
          </button>
        </div>
      )}

      {dialog && (
        <ShortcutDialog
          key={dialog.mode === 'edit' ? dialog.item.id : 'add'}
          item={dialog.mode === 'edit' ? dialog.item : null}
          items={items}
          onCancel={() => setDialog(null)}
          onSave={save}
          onRemove={dialog.mode === 'edit' ? () => remove(dialog.item) : undefined}
        />
      )}
    </section>
  )
}

// 바로가기 추가·수정 팝업: 버튼으로만 닫힌다(다른 팝업과 같은 규칙)
function ShortcutDialog({
  item,
  items,
  onCancel,
  onSave,
  onRemove,
}: {
  item: Shortcut | null
  items: Shortcut[]
  onCancel: () => void
  onSave: (v: { name: string; url: string }) => void
  onRemove?: () => void
}) {
  const formId = useId()
  const [name, setName] = useState(item?.name ?? '')
  const [url, setUrl] = useState(item ? item.url.replace(/^https:\/\//, '').replace(/\/$/, '') : '')
  const [touched, setTouched] = useState(false)
  const safe = toWebUrl(url)
  const duplicate = safe ? isDuplicate(items, safe, item?.id) : false
  const urlError = !url.trim() ? null : !safe ? 'Enter a valid URL, like example.com.' : duplicate ? 'This site is already in your shortcuts.' : null
  const canSave = !!safe && !duplicate

  return (
    <Dialog
      title={item ? 'Edit shortcut' : 'Add shortcut'}
      actions={
        <>
          <div className="dialog__row">
            <button type="button" className="btn btn--outline btn--block" onClick={onCancel}>
              Cancel
            </button>
            <button type="submit" form={formId} className="btn btn--primary btn--block" disabled={!canSave}>
              Save
            </button>
          </div>
          {onRemove && (
            <button type="button" className="text-btn text-btn--danger" onClick={onRemove}>
              <TrashIcon /> Remove shortcut
            </button>
          )}
        </>
      }
    >
      <form
        id={formId}
        className="shortcut-form"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          setTouched(true)
          if (!canSave || !safe) return
          onSave({ name: name.trim().slice(0, NAME_MAX) || siteName(safe), url: safe })
        }}
      >
        <Field label="Name" placeholder="Site name" maxLength={NAME_MAX} value={name} onChange={(e) => setName(e.target.value)} data-autofocus="" autoComplete="off" />
        <Field
          label="URL"
          placeholder="example.com"
          inputMode="url"
          autoCapitalize="off"
          autoComplete="off"
          spellCheck={false}
          maxLength={2048}
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          onBlur={() => setTouched(true)}
          error={touched || duplicate ? urlError : null}
        />
        <p className="small-note">Shortcuts are saved on this device only.</p>
      </form>
    </Dialog>
  )
}
