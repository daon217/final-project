import { Fragment, useEffect, useId, useRef, type ReactNode } from 'react'
import healthData from '../../legal/health-data.md?raw'
import privacy from '../../legal/privacy.md?raw'
import terms from '../../legal/terms.md?raw'
import { LEGAL_DOCS, openLegal, useLegalDoc, type LegalDoc } from '../lib/legal'

// 문서 원본은 apps/web/legal/*.md. 수정하면 화면에 그대로 반영된다
const SOURCES: Record<LegalDoc, string> = { terms, privacy, 'health-data': healthData }

export function LegalHost() {
  const doc = useLegalDoc()
  if (!doc) return null
  return <LegalDialog key={doc} doc={doc} />
}

// 문서 팝업: 닫기 버튼으로만 닫힌다(다른 팝업과 같은 규칙). 본문은 팝업 안에서 스크롤
function LegalDialog({ doc }: { doc: LegalDoc }) {
  const ref = useRef<HTMLDivElement>(null)
  const bodyRef = useRef<HTMLDivElement>(null)
  const titleId = useId()
  const { title, blocks } = parseMarkdown(SOURCES[doc])

  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null
    const node = ref.current
    bodyRef.current?.focus()
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') e.preventDefault()
      if (e.key !== 'Tab' || !node) return
      const items = Array.from(node.querySelectorAll<HTMLElement>('button, [href], input, [tabindex="0"], [tabindex="-1"]'))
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
    const overflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.removeEventListener('keydown', onKey)
      document.body.style.overflow = overflow
      prev?.focus?.()
    }
  }, [])

  return (
    <div className="overlay">
      <div ref={ref} className="dialog dialog--doc" role="dialog" aria-modal="true" aria-labelledby={titleId}>
        <h2 id={titleId} className="dialog__title">
          {title}
        </h2>
        <div ref={bodyRef} className="legal" tabIndex={-1}>
          {blocks}
        </div>
        <div className="dialog__actions">
          <button type="button" className="btn btn--primary btn--block" onClick={() => openLegal(null)}>
            Close
          </button>
        </div>
      </div>
    </div>
  )
}

// ---- 문서에 쓰는 만큼만 지원하는 작은 마크다운 변환기 ----
// 제목(#), 문단, 목록(-), 표(|), **굵게**, [링크](#terms) / HTML 주석은 숨김
function parseMarkdown(src: string): { title: string; blocks: ReactNode[] } {
  const lines = src.replace(/<!--[\s\S]*?-->/g, '').split(/\r?\n/)
  let title = ''
  const blocks: ReactNode[] = []
  let i = 0
  while (i < lines.length) {
    const line = lines[i].trimEnd()
    if (!line.trim()) {
      i++
      continue
    }
    const key = blocks.length
    const h = /^(#{1,3}) (.*)$/.exec(line)
    if (h) {
      if (h[1] === '#' && !title) title = h[2]
      else blocks.push(h[1] === '##' ? <h3 key={key}>{inline(h[2])}</h3> : <h4 key={key}>{inline(h[2])}</h4>)
      i++
    } else if (line.startsWith('|')) {
      const rows: string[][] = []
      while (i < lines.length && lines[i].trim().startsWith('|')) {
        const cells = lines[i].trim().replace(/^\||\|$/g, '').split('|').map((c) => c.trim())
        if (!cells.every((c) => /^-+$/.test(c))) rows.push(cells)
        i++
      }
      const [head, ...body] = rows
      blocks.push(
        <div key={key} className="legal__table">
          <table>
            <thead>
              <tr>{head.map((c, j) => <th key={j} scope="col">{inline(c)}</th>)}</tr>
            </thead>
            <tbody>
              {body.map((r, j) => (
                <tr key={j}>{r.map((c, k) => <td key={k}>{inline(c)}</td>)}</tr>
              ))}
            </tbody>
          </table>
        </div>,
      )
    } else if (/^- /.test(line)) {
      const items: string[] = []
      while (i < lines.length && /^- /.test(lines[i])) items.push(lines[i++].slice(2))
      blocks.push(
        <ul key={key}>
          {items.map((t, j) => <li key={j}>{inline(t)}</li>)}
        </ul>,
      )
    } else {
      const para: string[] = []
      while (i < lines.length && lines[i].trim() && !/^(#{1,3} |- |\|)/.test(lines[i])) para.push(lines[i++].trim())
      // 주소처럼 줄을 나눈 문단은 줄바꿈을 살린다
      blocks.push(
        <p key={key}>
          {para.map((t, j) => (
            <Fragment key={j}>
              {j > 0 && <br />}
              {inline(t)}
            </Fragment>
          ))}
        </p>,
      )
    }
  }
  return { title, blocks }
}

function inline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*|\[[^\]]+\]\([^)]+\))/g).map((part, i) => {
    const bold = /^\*\*(.+)\*\*$/.exec(part)
    if (bold) return <strong key={i}>{inline(bold[1])}</strong>
    const link = /^\[([^\]]+)\]\(#([^)]+)\)$/.exec(part)
    if (link) {
      const target = link[2] as LegalDoc
      if (LEGAL_DOCS.includes(target))
        return (
          <button key={i} type="button" className="link" onClick={() => openLegal(target)}>
            {link[1]}
          </button>
        )
      return <Fragment key={i}>{link[1]}</Fragment>
    }
    return <Fragment key={i}>{part}</Fragment>
  })
}
