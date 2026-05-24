import { apiClient, normalizeAxiosError, type AdminConnectionConfig } from './http'

export type { AdminConnectionConfig }

export interface PeriodStats {
  requests: number
  success: number
  errors: number
  input_tokens: number
  output_tokens: number
  cost_usd: number
  charged_credits: number
  revenue_usd: number
  gross_profit_usd: number
  gross_margin: number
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
    const r = await apiClient(config).get<AdminDashboardStats>('/admin/dashboard')
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}
