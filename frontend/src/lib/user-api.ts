import axios from 'axios'

export interface AdminConnectionConfig {
  baseUrl: string
  token: string
}

function createClient(config: AdminConnectionConfig) {
  const baseUrl = (config.baseUrl || '').trim().replace(/\/+$/, '') || '/api'
  return axios.create({
    baseURL: baseUrl,
    timeout: 15000,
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

export interface UserApiKey {
  id: string
  name: string | null
  key_prefix: string | null
  key_value: string | null
  is_active: boolean
  expires_at: number | null
  daily_limit_usd: string | null
  total_requests: number
  total_cost_usd: string
  created_at: number | null
  last_used_at: number | null
}

export interface UserApiKeyCreated extends UserApiKey {
  raw_key: string
}

export async function listMyKeys(config: AdminConnectionConfig): Promise<UserApiKey[]> {
  try {
    const r = await createClient(config).get<UserApiKey[]>('/api/user/api-keys')
    return r.data
  } catch (e) { throw normalizeError(e) }
}

export async function createMyKey(
  config: AdminConnectionConfig,
  name: string,
  dailyLimitUsd?: string,
): Promise<UserApiKeyCreated> {
  try {
    const params: Record<string, string> = { name }
    if (dailyLimitUsd) params.daily_limit_usd = dailyLimitUsd
    const r = await createClient(config).post<UserApiKeyCreated>('/api/user/api-keys', null, { params })
    return r.data
  } catch (e) { throw normalizeError(e) }
}

export async function deleteMyKey(config: AdminConnectionConfig, keyId: string): Promise<void> {
  try {
    await createClient(config).delete(`/api/user/api-keys/${keyId}`)
  } catch (e) { throw normalizeError(e) }
}

export interface UserRequestLog {
  id: number
  provider_id: string | null
  provider_name: string | null
  api_key_name: string | null
  model: string | null
  input_tokens: number
  output_tokens: number
  total_cost_usd: string
  latency_ms: number | null
  status_code: number
  error_message: string | null
  is_streaming: boolean
  created_at: number
}

export interface RequestLogListResponse {
  total: number
  page: number
  page_size: number
  items: UserRequestLog[]
}

export async function listMyLogs(
  config: AdminConnectionConfig,
  params: { page?: number; page_size?: number; model?: string; sort?: 'asc' | 'desc' }
): Promise<RequestLogListResponse> {
  try {
    const r = await createClient(config).get<RequestLogListResponse>('/api/user/request-logs', { params })
    return r.data
  } catch (e) { throw normalizeError(e) }
}


// ── User Model List (read-only) ──────────────────────────────────────────────

export interface UserModelProvider {
  id: string
  name: string
}

export interface UserModelRecord {
  model_id: string
  display_name: string
  input_cost_per_million: string
  output_cost_per_million: string
  cache_read_cost_per_million: string
  cache_creation_cost_per_million: string
  context_length: number | null
  max_output_tokens: number | null
  supports_streaming: boolean
  supports_vision: boolean
  supports_function_calling: boolean
  supports_json_mode: boolean
  is_active: boolean
  providers: UserModelProvider[]
}

export async function listUserModels(config: AdminConnectionConfig): Promise<UserModelRecord[]> {
  try {
    const r = await createClient(config).get<UserModelRecord[]>('/api/user/models')
    return r.data
  } catch (e) { throw normalizeError(e) }
}


// ── Admin User Management ─────────────────────────────────────────────────────

export type UserRole = 'admin' | 'user' | 'guest'

export interface UserRecord {
  id: string
  username: string
  display_name: string | null
  email: string | null
  role: UserRole
  status: string
  balance: string
  notes: string | null
  created_at: number | null
  updated_at: number | null
  last_login_at: number | null
}

export interface UserFormValues {
  username: string
  display_name: string
  email: string
  role: UserRole
  notes: string
}

export type UserUpdateValues = Partial<UserFormValues> & {
  status?: 'active' | 'disabled'
}

export interface UserTransaction {
  id: string
  type: string
  amount: string
  balance_before: string
  balance_after: string
  description: string | null
  created_at: number | null
}

function adminClient(config: AdminConnectionConfig) {
  const baseUrl = (config.baseUrl || '').trim().replace(/\/+$/, '') || '/api'
  return axios.create({
    baseURL: baseUrl,
    timeout: 15000,
    headers: config.token
      ? { Authorization: config.token.startsWith('Bearer ') ? config.token : `Bearer ${config.token}` }
      : undefined,
  })
}

export async function listUsers(config: AdminConnectionConfig): Promise<UserRecord[]> {
  try {
    const r = await adminClient(config).get<UserRecord[]>('/admin/users')
    return r.data
  } catch (e) { throw normalizeError(e) }
}

export async function createUser(config: AdminConnectionConfig, data: UserFormValues): Promise<UserRecord> {
  try {
    const r = await adminClient(config).post<UserRecord>('/admin/users', data)
    return r.data
  } catch (e) { throw normalizeError(e) }
}

export async function updateUser(config: AdminConnectionConfig, userId: string, data: UserUpdateValues): Promise<void> {
  try {
    await adminClient(config).put(`/admin/users/${userId}`, null, { params: data })
  } catch (e) { throw normalizeError(e) }
}

export async function deleteUser(config: AdminConnectionConfig, userId: string): Promise<void> {
  try {
    await adminClient(config).delete(`/admin/users/${userId}`)
  } catch (e) { throw normalizeError(e) }
}

export async function adjustBalance(config: AdminConnectionConfig, userId: string, amount: string, description?: string): Promise<{ balance: string }> {
  try {
    const r = await adminClient(config).post<{ balance: string }>(`/admin/users/${userId}/balance`, { amount, description })
    return r.data
  } catch (e) { throw normalizeError(e) }
}

export async function getUserTransactions(config: AdminConnectionConfig, userId: string, limit = 50): Promise<UserTransaction[]> {
  try {
    const r = await adminClient(config).get<UserTransaction[]>(`/admin/users/${userId}/transactions`, { params: { limit } })
    return r.data
  } catch (e) { throw normalizeError(e) }
}


// ── User Dashboard ────────────────────────────────────────────────────────────

export interface UserDashboardStats {
  balance: number
  active_api_keys: number
  today: {
    requests: number
    success: number
    errors: number
    input_tokens: number
    output_tokens: number
    cost_usd: number
  }
  total: {
    requests: number
    success: number
    errors: number
    input_tokens: number
    output_tokens: number
    cost_usd: number
  }
}

export async function getUserDashboard(config: AdminConnectionConfig): Promise<UserDashboardStats> {
  try {
    const r = await createClient(config).get<UserDashboardStats>('/api/user/dashboard')
    return r.data
  } catch (e) { throw normalizeError(e) }
}
