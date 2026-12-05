// API v1 types. Keep the frontend aligned with backend TripResult.

export type Party = 'solo' | 'couple' | 'family' | 'elderly'
export type Pace = 'relaxed' | 'normal' | 'packed'
export type MealType = 'breakfast' | 'lunch' | 'dinner'

export interface TripFormData {
  city: string
  start_date: string
  end_date: string
  travel_days: number
  transportation: string
  accommodation: string
  preferences: string[]
  free_text_input: string
  budget_limit?: number | null
  party: Party
  pace: Pace
  must_see_ids?: string[]
}

export interface AttractionView {
  id: string
  name: string
  area: string
  ticket_price: number
  duration_min: number
  description: string
  must_see: boolean
  indoor: boolean
  walking_level: number
  lat: number
  lng: number
  // 高德实景图直链；空表示没有照片，用渐变占位
  photo_url?: string
}

export interface HotelView {
  id: string
  name: string
  tier: string
  area: string
  price_per_night: number
  lat: number
  lng: number
}

export interface MealView {
  type: MealType | string
  restaurant_id: string
  name: string
  avg_price: number
  area: string
}

export interface WeatherView {
  date: string
  day_weather: string
  night_weather: string
  day_temp: number
  night_temp: number
  precipitation_prob: number
  source: string
}

export interface DayView {
  date: string
  day_index: number
  theme: string
  transport_mode: string
  attractions: AttractionView[]
  hotel?: HotelView | null
  meals: MealView[]
}

export type BudgetCategory = 'attraction' | 'hotel' | 'meal' | 'transport'

export interface BudgetLine {
  category: BudgetCategory
  ref_id: string
  name: string
  amount: number
  source: string
  detail: string
}

export interface BudgetReport {
  lines: BudgetLine[]
  total: number
  budget_limit?: number | null
  over_budget: number
}

export interface TraceEvent {
  node_id: string
  status: 'ok' | 'degraded' | 'failed' | 'skipped'
  duration_ms: number
  cache?: string | null
  tokens_in: number
  tokens_out: number
  cost: number
  error?: string | null
  meta: Record<string, unknown>
}

export interface ValidationIssue {
  code: string
  severity: 'blocking' | 'warning' | 'info'
  target: string
  message: string
  suggestion: string
}

export interface ValidationResult {
  issues: ValidationIssue[]
  repaired: boolean
  passed: boolean
}

// 预算修复的一步：换了什么、省了多少
export interface RepairStep {
  lever: 'hotel' | 'restaurant' | 'attraction'
  detail: string
  saved: number
}

// 修复报告：applied=false 表示本来就没超预算（或用户关掉了修复）
export interface RepairReport {
  applied: boolean
  before: number
  after: number
  // >0 表示已经压到最低仍超出的金额
  gap: number
  steps: RepairStep[]
}

export interface TripResult {
  request: TripFormData & { budget_limit?: number | null }
  days: DayView[]
  budget: BudgetReport
  validation: ValidationResult
  // 编辑后重算不会自动降档，所以这里可能是 null
  repair?: RepairReport | null
  weather: WeatherView[]
  trace: TraceEvent[]
  degraded: boolean
  notes: string[]
}

export interface TripPlanResponse {
  success: boolean
  message: string
  data: TripResult
  trip_id: string
  request_id: string
  cached: boolean
}

export interface RecalculatePlan {
  days: Array<{
    date: string
    attraction_ids: string[]
    // 1 天行程没有住宿，允许为 null；多日行程缺酒店会被后端拦下
    hotel_id: string | null
    meals: Array<{ type: string; restaurant_id: string }>
    transport_mode: string
    theme: string
  }>
  notes: string[]
}

export interface SaveTripResponse {
  success: boolean
  trip_id: string
  saved: boolean
  data_version: string
}

export interface ShareLinkResponse {
  success: boolean
  trip_id: string
  share_token: string
  // 相对路径，前端用 location.origin 拼成完整链接（后端不知道对外域名）
  share_path: string
}

export interface SharedTripResponse {
  success: boolean
  trip_id: string
  data: TripResult
}
