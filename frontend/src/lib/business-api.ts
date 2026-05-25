import { apiClient, normalizeAxiosError, type AdminConnectionConfig } from './http'
import type { RequestLogRecord } from './request-log-api'

export type { AdminConnectionConfig }

export type BusinessGroupBy = 'day' | 'week' | 'month' | 'year'

export interface BusinessSummary {
  start_time: number
  end_time: number
  sales_amount_usd: number
  recharged_credits: number
  charged_credits: number
  recognized_revenue_usd: number
  cost_usd: number
  gross_profit_usd: number
  gross_margin: number
  requests: number
  success: number
}

export interface BusinessTimeseriesPoint {
  bucket: string
  sales_amount_usd: number
  recharged_credits: number
  charged_credits: number
  recognized_revenue_usd: number
  cost_usd: number
  gross_profit_usd: number
  gross_margin: number
  requests: number
}

export interface BusinessTimeseriesResponse {
  start_time: number
  end_time: number
  group_by: BusinessGroupBy
  items: BusinessTimeseriesPoint[]
}

export interface BusinessUsageResponse {
  total: number
  page: number
  page_size: number
  items: RequestLogRecord[]
}

export interface RevenueRecord {
  id: string
  user_id: string
  username: string | null
  type: string
  amount: string
  payment_amount: string
  payment_currency: string
  base_amount_usd: string
  exchange_rate: string
  payment_provider: string | null
  payment_status: string | null
  description: string | null
  created_at: number | null
}

export interface RevenueRecordResponse {
  total: number
  page: number
  page_size: number
  items: RevenueRecord[]
}

export interface BusinessQuery {
  start_time?: number
  end_time?: number
  group_by?: BusinessGroupBy
  page?: number
  page_size?: number
  model?: string
  provider_id?: string
  user_id?: string
  app_type?: string
  charge_mode?: string
  loss_only?: boolean
}

export async function getBusinessSummary(config: AdminConnectionConfig, params: BusinessQuery): Promise<BusinessSummary> {
  try {
    const r = await apiClient(config).get<BusinessSummary>('/admin/business/summary', { params })
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function getBusinessTimeseries(config: AdminConnectionConfig, params: BusinessQuery): Promise<BusinessTimeseriesResponse> {
  try {
    const r = await apiClient(config).get<BusinessTimeseriesResponse>('/admin/business/timeseries', { params })
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function listBusinessUsage(config: AdminConnectionConfig, params: BusinessQuery): Promise<BusinessUsageResponse> {
  try {
    const r = await apiClient(config).get<BusinessUsageResponse>('/admin/business/usage-records', { params })
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function listBusinessRevenue(config: AdminConnectionConfig, params: BusinessQuery): Promise<RevenueRecordResponse> {
  try {
    const r = await apiClient(config).get<RevenueRecordResponse>('/admin/business/revenue-records', { params })
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}
