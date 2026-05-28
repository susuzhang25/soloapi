import { apiClient, normalizeAxiosError, type AdminConnectionConfig } from './http'

export type { AdminConnectionConfig }

export interface RequestLogRecord {
  id: number
  request_id: string | null
  provider_id: string | null
  provider_name: string | null
  api_key_name: string | null
  endpoint_id: number | null
  api_key_id: string | null
  user_id: string | null
  username: string | null
  app_type: string | null
  model: string | null
  request_model: string | null
  requested_model: string | null
  resolved_model: string | null
  routing_mode: string | null
  routing_metadata: Record<string, unknown>
  input_tokens: number
  output_tokens: number
  cache_read_tokens: number
  cache_creation_tokens: number
  input_cost_usd: string
  output_cost_usd: string
  cache_read_cost_usd: string
  cache_creation_cost_usd: string
  total_cost_usd: string
  revenue_amount_usd: string
  gross_profit_usd: string
  cost_multiplier: string
  charge_mode: string | null
  charged_credits: string
  charged_quota_id: string | null
  quota_count_before: number | null
  quota_count_after: number | null
  credit_balance_before: string | null
  credit_balance_after: string | null
  is_refunded: boolean
  latency_ms: number | null
  first_token_ms: number | null
  status_code: number
  error_message: string | null
  error_type: string | null
  is_streaming: boolean
  client_ip: string | null
  user_agent: string | null
  session_id: string | null
  created_at: number
  completed_at: number | null
}

export interface RequestLogListParams {
  page?: number
  page_size?: number
  provider_id?: string
  provider_name?: string
  model?: string
  user_id?: string
  app_type?: string
  status_code?: number
  is_streaming?: boolean
  key_name?: string
  start_time?: number
  end_time?: number
  sort?: 'asc' | 'desc'
}

export interface RequestLogListResponse {
  total: number
  page: number
  page_size: number
  items: RequestLogRecord[]
}

export async function listRequestLogs(
  config: AdminConnectionConfig,
  params: RequestLogListParams,
): Promise<RequestLogListResponse> {
  try {
    const r = await apiClient(config).get<RequestLogListResponse>('/admin/request-logs', { params })
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}
