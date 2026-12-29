// 알레르기 선택 항목: 미국 주요 9종(FDA Big-9). 화장품 알레르기 항목은 팀 논의로 제외(2026-12-29).

export type AllergenOption = { code: string; label: string }

export const FOOD_ALLERGENS: AllergenOption[] = [
  { code: 'milk', label: 'Milk' },
  { code: 'egg', label: 'Eggs' },
  { code: 'fish', label: 'Fish' },
  { code: 'shellfish', label: 'Crustacean shellfish' },
  { code: 'tree_nut', label: 'Tree nuts' },
  { code: 'peanut', label: 'Peanuts' },
  { code: 'wheat', label: 'Wheat' },
  { code: 'soybean', label: 'Soybeans' },
  { code: 'sesame', label: 'Sesame' },
]

const LABELS = new Map(FOOD_ALLERGENS.map((a) => [a.code, a.label]))

export function allergenLabel(code: string): string {
  return LABELS.get(code) ?? code.replace(/_/g, ' ').replace(/^\w/, (c) => c.toUpperCase())
}
