import type { AlternativeProduct, CompletedAnalysis, Domain } from '../api/types'
import { allergenLabel } from '../lib/allergens'
import { formatPrice, safeUrl, sellerOf, splitRecommendations } from '../lib/recs'
import { ExternalIcon, InfoIcon, InfoOutlineIcon, LockIcon, QuestionIcon, WarningIcon } from './icons'
import { MEDICAL_DISCLAIMER } from './Layout'

export const REFERENCE_ONLY = 'Results are for reference only and may be incomplete or inaccurate. Always check the product label.'
const PRICE_NOTE = 'Prices may have changed. Check the retailer for the current price.'

const DOMAIN_LABEL: Record<Domain, string> = {
  food: 'Food',
  cosmetic: 'General product', // api에서 product로 바뀌어 실제로는 쓰이지 않음
  product: 'General product',
  medication: 'Medication / Supplement',
  unknown: 'General product',
}

export function ResultTitle({ onNewUpload }: { onNewUpload: () => void }) {
  return (
    <div className="result-title">
      <h1>Result</h1>
      <button type="button" className="btn btn--outline btn--sm" onClick={onNewUpload}>
        New upload
      </button>
    </div>
  )
}

export function ResultView({
  analysis,
  photoUrl,
  isGuest,
  onSignIn,
}: {
  analysis: CompletedAnalysis
  photoUrl: string | null
  isGuest: boolean
  onSignIn: () => void
}) {
  const domain = analysis.product.domain
  const checksAllergy = domain === 'food' // 알레르기·성분은 식품만

  return (
    <div className="result">
      <ProductInfo analysis={analysis} photoUrl={photoUrl} />

      {domain === 'medication' ? (
        <>
          <div className="card">
            <div className="note note--info">
              <InfoIcon size={20} />
              <span>We can't recommend medications or supplements. Please consult a pharmacist or doctor.</span>
            </div>
          </div>
          <div className="center-notice">
            <WarningIcon size={44} />
            <p>{MEDICAL_DISCLAIMER}</p>
          </div>
        </>
      ) : (
        <>
          {checksAllergy && (
            <>
              <AllergyBox analysis={analysis} isGuest={isGuest} onSignIn={onSignIn} />
              <p className="small-note">{REFERENCE_ONLY}</p>
              <p className="small-note">{MEDICAL_DISCLAIMER}</p>
            </>
          )}
          <Recommendations analysis={analysis} />
        </>
      )}
    </div>
  )
}

function ProductInfo({ analysis, photoUrl }: { analysis: CompletedAnalysis; photoUrl: string | null }) {
  const { product, allergy } = analysis
  const showIngredients = product.domain === 'food'
  const status = allergy.ingredient_status
  const ingredients = product.ingredients ?? []
  return (
    <section className="card card--tint product-info" aria-label="Recognized product">
      <div className="product-info__head">
        {photoUrl ? <img className="thumb" src={photoUrl} alt="" /> : <div className="thumb" aria-hidden="true" />}
        <div>
          <h2 className="product-info__name">{product.name ?? 'Unknown product'}</h2>
          <p className="product-info__type">{DOMAIN_LABEL[product.domain]}</p>
        </div>
      </div>
      {showIngredients && (
        <div className="product-info__ingredients">
          <h3>Ingredients</h3>
          {status === 'not_found' ? (
            <p className="muted">No ingredient list found.</p>
          ) : status === 'error' ? (
            <p className="muted">Couldn't read the ingredients.</p>
          ) : ingredients.length > 0 ? (
            <p>{ingredients.join(', ')}.</p>
          ) : (
            <p className="muted">No ingredient list found.</p>
          )}
        </div>
      )}
    </section>
  )
}

function AllergyBox({ analysis, isGuest, onSignIn }: { analysis: CompletedAnalysis; isGuest: boolean; onSignIn: () => void }) {
  if (isGuest) {
    return (
      <section className="card" aria-label="Allergy check">
        <div className="note note--muted note--stack">
          <p className="strong">
            <LockIcon /> Sign in to check for your allergens.
          </p>
          <button type="button" className="btn btn--primary btn--sm" onClick={onSignIn}>
            Sign in
          </button>
        </div>
      </section>
    )
  }

  const { allergy } = analysis
  // 알레르기를 설정하지 않았거나 "없음"으로 저장한 회원은 경고 칸을 숨긴다(사용자 결정)
  if (!allergy.profile_saved || allergy.applied.length === 0) return null

  // 포함 + 포함 가능성은 한 그룹으로 합친다
  const found = allergy.results.filter((r) => r.evidence === 'contains' || r.evidence === 'may_contain').map((r) => r.allergen)
  const unknown = allergy.results.filter((r) => r.evidence === 'unknown').map((r) => r.allergen)
  const notChecked = allergy.unsupported.filter((c) => !unknown.includes(c))
  const notDetected = allergy.results.filter((r) => r.evidence === 'not_detected').map((r) => r.allergen)
  const list = (codes: string[]) => codes.map(allergenLabel).join(', ')
  const notice =
    allergy.ingredient_status === 'not_found'
      ? "We couldn't find an ingredient list in this photo. Try a photo of the ingredient label."
      : allergy.ingredient_status === 'error'
        ? 'We had trouble reading the ingredients.'
        : null

  return (
    <section className="card allergy" aria-label="Allergy check">
      {notice && <p className="allergy__notice">{notice}</p>}
      {found.length > 0 && (
        <p className="allergy__row allergy__row--danger">
          <WarningIcon size={16} />
          <span>
            <strong>Allergens found:</strong> {list(found)}
          </span>
        </p>
      )}
      {unknown.length + notChecked.length > 0 && (
        <p className="allergy__row allergy__row--muted">
          <QuestionIcon />
          <span>
            <strong>Couldn't confirm:</strong> {list([...unknown, ...notChecked])}
          </span>
        </p>
      )}
      {notDetected.length > 0 && (
        <p className="allergy__row allergy__row--plain">
          <span>
            <strong>Not detected:</strong> {list(notDetected)}
          </span>
        </p>
      )}
    </section>
  )
}

function Recommendations({ analysis }: { analysis: CompletedAnalysis }) {
  const { top, used } = splitRecommendations(analysis.alternatives, analysis.product.domain)
  return (
    <div className="recs">
      <div className={`recs__grid${used ? ' recs__grid--two' : ''}`}>
        <RecSection title="Top recs" items={top} />
        {used && <RecSection title="Used recs" items={used} />}
      </div>
      {(top.length > 0 || (used && used.length > 0)) && <p className="small-note">{PRICE_NOTE}</p>}
    </div>
  )
}

function RecSection({ title, items }: { title: string; items: AlternativeProduct[] }) {
  return (
    <section className="rec-section" aria-label={title}>
      <h2 className="rec-section__title">{title}</h2>
      {items.length === 0 ? (
        <div className="rec-empty">
          <InfoOutlineIcon size={24} />
          <p>No recommendations found</p>
        </div>
      ) : (
        <ul className="rec-list">
          {items.map((p) => (
            <li key={p.product_id}>
              <RecCard product={p} />
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

export function RecCard({ product }: { product: AlternativeProduct }) {
  const url = safeUrl(product.url)
  const seller = sellerOf(product)
  const body = (
    <>
      {product.image_url ? <img className="rec-card__img" src={product.image_url} alt="" loading="lazy" /> : <div className="rec-card__img" aria-hidden="true" />}
      <div className="rec-card__text">
        <p className="rec-card__name">{product.name}</p>
        <p className="rec-card__price">{formatPrice(product.price)}</p>
        {seller && <p className="rec-card__seller">{seller}</p>}
      </div>
      {url && <ExternalIcon className="rec-card__arrow" />}
    </>
  )
  // 링크가 없으면 누를 수 없는 카드
  return url ? (
    <a className="rec-card rec-card--link" href={url} target="_blank" rel="noopener noreferrer">
      {body}
      <span className="visually-hidden"> (opens in a new tab)</span>
    </a>
  ) : (
    <div className="rec-card">{body}</div>
  )
}
