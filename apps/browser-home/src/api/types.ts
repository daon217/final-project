// 백엔드 API 명세(backend main 2bf0230, 2026-12-30) 기준 타입.

export type Evidence = 'contains' | 'may_contain' | 'unknown' | 'not_detected'
export type IngredientStatus = 'complete' | 'partial' | 'not_found' | 'error' | 'not_applicable'
// 화장품은 product로 온다. 약 여부는 domain이 아니라 product.medicine으로 판단
export type Domain = 'food' | 'product' | 'unknown'

export type Ok<T> = { data: T; request_id: string }
export type Fail = { error: { code: string; message: string; retryable: boolean }; request_id: string }

export type Allergies = {
  owner_type: 'guest' | 'member'
  saved: boolean
  allergies: string[]
  unsupported: string[]
  updated_at: string | null
}

export type AllergyBlock = {
  profile_saved: boolean
  ingredient_status: IngredientStatus
  applied: string[]
  unsupported: string[]
  results: {
    allergen: string
    evidence: Evidence
    basis: { source: string; text: string }[]
    message: string
  }[]
}

export type AlternativeProduct = {
  product_id: string
  name: string
  domain: Domain
  price: string
  currency: 'USD'
  condition: 'new' | 'used' | 'unknown'
  availability: 'available' | 'out_of_stock' | 'ended' | 'unknown'
  url: string | null
  image_url: string | null
  price_observed_at: string | null
}

// 찍은 상품. medicine: true면 약(진통제·감기약 등). false가 "약이 아님"을 보장하지는 않는다
export type AnalyzedProduct = { name: string | null; domain: Domain; medicine: boolean }

export type Alternative = {
  product: AlternativeProduct
  reason: string // 화면에 표시하지 않음
  allergy: AllergyBlock
}

export type AnalysisErrorCode = 'OCR_FAILED' | 'NOT_IN_CATALOG' | 'DEPENDENCY_FAILED' | 'TIMEOUT'

type AnalysisBase = { analysis_id: string; owner_type: 'guest' | 'member'; created_at: string }
type NoResult = { product: null; allergy: null; alternatives: []; allergy_excluded: null }

export type Analysis = AnalysisBase &
  (
    | ({ state: 'queued' | 'running'; error: null } & NoResult)
    | ({ state: 'failed'; error: { code: AnalysisErrorCode; message: string; retryable: boolean } } & NoResult)
    | {
        state: 'completed'
        product: AnalyzedProduct
        allergy: AllergyBlock
        alternatives: Alternative[]
        allergy_excluded: { allergen: number; unknown_ingredients: number } | null
        error: null
      }
  )

export type CompletedAnalysis = Extract<Analysis, { state: 'completed' }>

export type Accepted = { analysis_id: string; state: 'queued' | 'running' | 'completed' | 'failed'; status_url: string }

// 최근 추천 목록 GET /v2/me/analyses
export type RecentItem = {
  analysis_id: string
  created_at: string // ISO 시각. 날짜는 화면의 시간대로 만든다
  product: AnalyzedProduct // 찍은 상품
  alternative: Alternative | null // 추천 상품. null이면 카드를 만들지 않음("안전"이라는 뜻 아님)
  allergies_changed: boolean // 분석 뒤 알레르기를 바꿈 → 다시 분석 안내
}

// 마이페이지 신체 정보 GET·PUT /me/body
export type BodyInfo = {
  height_in: number | null
  weight_lb: number | null
  shoe_size_us: string | null
}
