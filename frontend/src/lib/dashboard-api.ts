import axios from 'axios'

export interface AdminConnectionConfig {
  baseUrl: string
  token: string
}

function client(config: AdminConnectionConfig) {
  const baseUrl = (config.baseUrl || '').trim().replace(/\/+$/, '') || '/api'
  return axios.create({
    baseURL: baseUrl,
    timeout: 30000,
    headers: config.token
      ? { Authorization: config.token.startsWith('Bearer ') ? config.token : `Bearer ${config.token}` }
      : undefined,
  })
}

function normalizeError(error: unknown): Error {
  if (axios.isAxiosError(error)) {
    const detail =
      (typeof error.response?.data?.detail === 'string' && error.response.data.detail) ||
      error.message
    return new Error(detail)
  }
  return error instanceof Error ? error : new Error('Request failed')
}

export interface PeriodStats {
  requests: number
  success: number
  errors: number
  input_tokens: number
  output_tokens: number
  cost_usd: number
}

export interface AdminDashboardStats {
  total_users: number
  admin_users: number
  total_balance: number
  active_api_keys: number
  active_providers: number
  today: PeriodStats
  total: PeriodStats & { avg_latency_ms: number }
}

export async function getAdminDashboard(config: AdminConnectionConfig): Promise<AdminDashboardStats> {
  try {
    const r = await client(config).get<AdminDashboardStats>('/admin/dashboard')
    return r.data
  } catch (e) { throw normalizeError(e) }
}
