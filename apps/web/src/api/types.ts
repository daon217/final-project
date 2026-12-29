// 백엔드 API 명세(2026-12-29) 기준 타입. 화면에만 필요한 확장 필드는 optional로 둔다.

export type Evidence = 'contains' | 'may_contain' | 'unknown' | 'not_detected'
export type IngredientStatus = 'complete' | 'partial' | 'not_found' | 'error' | 'not_applicable'
// medication·cosmetic은 백엔드가 맞춰 주기로 한 값(아직 명세에 없음)
export type Domain = 'food' | 'cosmetic' | 'product' | 'medication' | 'unknown'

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
  seller?: string | null // 백엔드 추가 요청 중. 없으면 url에서 추출
}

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
        product: { name: string | null; domain: Domain; ingredients?: string[] | null }
        allergy: AllergyBlock
        alternatives: Alternative[]
        allergy_excluded: { allergen: number; unknown_ingredients: number } | null
        error: null
      }
  )

export type CompletedAnalysis = Extract<Analysis, { state: 'completed' }>

export type Accepted = { analysis_id: string; state: 'queued' | 'running' | 'completed' | 'failed'; status_url: string }

// 최근 추천 리스트(백엔드가 추가하기로 함). 형식은 임시
export type RecentItem = {
  analyzed_on: string // YYYY-MM-DD
  product: AlternativeProduct
}

// 마이페이지 신체 정보(백엔드가 맞춰 주기로 함). 형식은 임시
export type BodyInfo = {
  height_in: number | null
  weight_lb: number | null
  shoe_size_us: string | null
}
