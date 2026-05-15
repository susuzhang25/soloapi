import axios from 'axios'

export interface RequestLogRecord {
  id: number
  request_id: string | null
  provider_id: string | null
  provider_name: string | null
  api_key_name: string | null
  endpoint_id: number | null
  api_key_id: string | null
  user_id: string | null
  app_type: string | null
  model: string | null
  request_model: string | null
  input_tokens: number
  output_tokens: number
  cache_read_tokens: number
  cache_creation_tokens: number
  input_cost_usd: string
  output_cost_usd: string
  cache_read_cost_usd: string
  cache_creation_cost_usd: string
  total_cost_usd: string
  cost_multiplier: string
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

export interface AdminConnectionConfig {
  baseUrl: string
  token: string
}

function createClient(config: AdminConnectionConfig) {
  return axios.create({
    baseURL: '/api',
    timeout: 30000,
    headers: config.token
      ? {
          Authorization: config.token.startsWith('Bearer ')
            ? config.token
            : `Bearer ${config.token}`,
        }
      : undefined,
  })
}

function normalizeAxiosError(error: unknown): Error {
  if (axios.isAxiosError(error)) {
    const detail =
      (typeof error.response?.data?.detail === 'string' && error.response.data.detail) ||
      error.response?.data?.error?.message ||
      error.message

    return new Error(detail)
  }

  return error instanceof Error ? error : new Error('请求失败')
}

export async function listRequestLogs(
  config: AdminConnectionConfig,
  params: RequestLogListParams
): Promise<RequestLogListResponse> {
  try {
    const response = await createClient(config).get<RequestLogListResponse>('/admin/request-logs', { params })
    return response.data
  } catch (error) {
    throw normalizeAxiosError(error)
  }
}
