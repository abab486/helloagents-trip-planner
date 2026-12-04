import axios from 'axios'
import type {
  RecalculatePlan,
  SaveTripResponse,
  ShareLinkResponse,
  SharedTripResponse,
  TripFormData,
  TripPlanResponse
} from '@/types'

const configuredBase = import.meta.env.VITE_API_BASE_URL
export const API_BASE_URL =
  configuredBase === '/' ? '' : configuredBase || 'http://localhost:8000'

const apiClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: 180000,
  headers: {
    'Content-Type': 'application/json'
  }
})

function errorMessage(error: any): string {
  const detail = error?.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (detail?.message) return detail.message
  if (Array.isArray(detail)) {
    return detail.map((item: any) => item?.msg || JSON.stringify(item)).join('；')
  }
  return error?.message || '请求失败'
}

export async function generateTripPlan(
  formData: TripFormData,
  idempotencyKey?: string
): Promise<TripPlanResponse> {
  try {
    const response = await apiClient.post<TripPlanResponse>('/api/v1/trips', formData, {
      headers: idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : undefined
    })
    return response.data
  } catch (error: any) {
    throw new Error(errorMessage(error))
  }
}

export async function recalculateTrip(
  tripId: string,
  plan: RecalculatePlan
): Promise<TripPlanResponse> {
  try {
    const response = await apiClient.post<TripPlanResponse>(
      `/api/v1/trips/${encodeURIComponent(tripId)}/recalculate`,
      { plan }
    )
    return response.data
  } catch (error: any) {
    throw new Error(errorMessage(error))
  }
}

export async function healthCheck(): Promise<any> {
  try {
    const response = await apiClient.get('/health')
    return response.data
  } catch (error: any) {
    throw new Error(errorMessage(error))
  }
}

// 保存到「我的行程」。快照过期（1h）后保存会失败，提示语要能指导用户重生成
export async function saveTrip(tripId: string): Promise<SaveTripResponse> {
  try {
    const response = await apiClient.post<SaveTripResponse>(
      `/api/v1/trips/${encodeURIComponent(tripId)}/save`
    )
    return response.data
  } catch (error: any) {
    throw new Error(errorMessage(error))
  }
}

// 生成（或复用）只读分享链接
export async function createShareLink(tripId: string): Promise<ShareLinkResponse> {
  try {
    const response = await apiClient.post<ShareLinkResponse>(
      `/api/v1/trips/${encodeURIComponent(tripId)}/share`
    )
    return response.data
  } catch (error: any) {
    throw new Error(errorMessage(error))
  }
}

// 凭令牌读取分享行程：不需要登录、不带 cookie
export async function fetchSharedTrip(
  tripId: string,
  token: string
): Promise<SharedTripResponse> {
  try {
    const response = await apiClient.get<SharedTripResponse>(
      `/api/v1/shared/trips/${encodeURIComponent(tripId)}`,
      { params: { token } }
    )
    return response.data
  } catch (error: any) {
    throw new Error(errorMessage(error))
  }
}

export default apiClient
