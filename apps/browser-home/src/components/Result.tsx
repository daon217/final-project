import { useState } from 'react'
import type { AlternativeProduct, CompletedAnalysis, Domain, Evidence } from '../api/types'
import { allergenLabel } from '../lib/allergens'
import { navigate } from '../lib/nav'
import { formatPrice, safeUrl, sellerOf, splitRecommendations } from '../lib/recs'
import { ExternalIcon, InfoIcon, InfoOutlineIcon, LockIcon, QuestionIcon, WarningIcon } from './icons'
import { MEDICAL_DISCLAIMER } from './Layout'
import { Dialog } from './ui'

export const REFERENCE_ONLY = 'Results are for reference only and may be incomplete or inaccurate. Always check the product label.'
const PRICE_NOTE = 'Prices may have changed. Check the retailer for the current price.'

const DOMAIN_LABEL: Record<Domain, string> = {
  food: 'Food',
  product: 'General product',
  unknown: 'Product',
}

export const MEDICINE_NOTICE = "This looks like a medicine. CoolPick doesn't suggest alternatives for medicines. Please ask a pharmacist or doctor."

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

const isWarning = (e: Evidence) => e === 'contains' || e === 'may_contain'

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
  const { product, allergy } = analysis
  const medicine = product.medicine
  const warned = allergy.results.some((r) => isWarning(r.evidence))
  // 일반 상품은 경고가 있을 때만, 식품·종류 모름·약은 항상 알레르기 칸을 보여 준다
  // (식품을 알아보지 못해 unknown이 와도 서버가 보낸 경고를 숨기지 않기 위함)
  const showAllergy = allergy.ingredient_status !== 'not_applicable' || product.domain !== 'product' || medicine || warned
  const [medicineSeen, setMedicineSeen] = useState<string | null>(null)

  return (
    <div className="result">
      <ProductInfo analysis={analysis} photoUrl={photoUrl} showIngredients={showAllergy} />

      {!showAllergy && <p className="small-note">Allergens were not checked for this product.</p>}
      {showAllergy && (
        <>
          <AllergyBox analysis={analysis} isGuest={isGuest} onSignIn={onSignIn} />
          <p className="small-note">{REFERENCE_ONLY}</p>
          <p className="small-note">{MEDICAL_DISCLAIMER}</p>
        </>
      )}

      {medicine ? (
        // 약이면 추천이 항상 비어 있다. "추천 없음" 대신 약이라서 추천하지 않는다고 알린다
        <div className="card">
          <div className="note note--info">
            <InfoIcon size={20} />
            <span>{MEDICINE_NOTICE}</span>
          </div>
        </div>
      ) : (
        <Recommendations analysis={analysis} />
      )}

      {medicine && medicineSeen !== analysis.analysis_id && (
        <Dialog
          title="This looks like a medicine"
          icon={<WarningIcon size={40} className="danger" />}
          actions={
            <button type="button" className="btn btn--primary btn--block" onClick={() => setMedicineSeen(analysis.analysis_id)}>
              OK
            </button>
          }
        >
          <p>CoolPick doesn't suggest alternatives for medicines. Please ask a pharmacist or doctor.</p>
          {warned && <p className="strong">Check the allergy results on this page.</p>}
        </Dialog>
      )}
    </div>
  )
}

function ProductInfo({ analysis, photoUrl, showIngredients }: { analysis: CompletedAnalysis; photoUrl: string | null; showIngredients: boolean }) {
  const { product, allergy } = analysis
  const status = allergy.ingredient_status
  // 성분 목록 자체는 응답에 없다. 성분표를 못 찾았거나 읽지 못했을 때만 알린다
  const message = status === 'not_found' ? 'No ingredient list found.' : status === 'error' ? "Couldn't read the ingredients." : null
  return (
    <section className="card card--tint product-info" aria-label="Recognized product">
      <div className="product-info__head">
        {photoUrl ? <img className="thumb" src={photoUrl} alt="" /> : <div className="thumb" aria-hidden="true" />}
        <div>
          <h2 className="product-info__name">{product.name ?? 'Unknown product'}</h2>
          <p className="product-info__type">{product.medicine ? 'Medicine' : DOMAIN_LABEL[product.domain]}</p>
        </div>
      </div>
      {showIngredients && message && (
        <div className="product-info__ingredients">
          <h3>Ingredients</h3>
          <p className="muted">{message}</p>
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
  // 한 번도 설정하지 않은 회원: 비교하지 않은 결과이므로 설정을 안내한다
  if (!allergy.profile_saved) {
    return (
      <section className="card" aria-label="Allergy check">
        <div className="note note--muted note--stack">
          <p className="strong">Set your allergies to check this product.</p>
          <button type="button" className="btn btn--primary btn--sm" onClick={() => navigate({ view: 'mypage-allergies' })}>
            Set allergies
          </button>
        </div>
      </section>
    )
  }
  // "없음"으로 저장했거나 동의를 철회한 회원에게는 확인하지 않았다고 알린다
  const codes = [...new Set([...allergy.applied, ...allergy.unsupported, ...allergy.results.map((r) => r.allergen)])]
  if (codes.length === 0) {
    return (
      <section className="card" aria-label="Allergy check">
        <div className="note note--muted note--stack">
          <p className="strong">You have no saved allergies, so allergens were not checked.</p>
          <button type="button" className="btn btn--primary btn--sm" onClick={() => navigate({ view: 'mypage-allergies' })}>
            Set allergies
          </button>
        </div>
      </section>
    )
  }

  // 포함 + 포함 가능성은 한 그룹으로 합친다
  const evidence = (code: string) => allergy.results.filter((r) => r.allergen === code).map((r) => r.evidence)
  const found = codes.filter((c) => evidence(c).some(isWarning))
  const notDetected = codes.filter((c) => !allergy.unsupported.includes(c) && evidence(c).length > 0 && evidence(c).every((e) => e === 'not_detected'))
  // 위 둘이 아니면 모두 "확인 못 함"(모르는 값, 빠진 결과 포함)
  const unknown = codes.filter((c) => !found.includes(c) && !notDetected.includes(c))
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
      {unknown.length > 0 && (
        <p className="allergy__row allergy__row--muted">
          <QuestionIcon />
          <span>
            <strong>Couldn't confirm:</strong> {list(unknown)}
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
  const image = safeUrl(product.image_url)
  const seller = sellerOf(product)
  const body = (
    <>
      {image ? <img className="rec-card__img" src={image} alt="" loading="lazy" referrerPolicy="no-referrer" /> : <div className="rec-card__img" aria-hidden="true" />}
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
