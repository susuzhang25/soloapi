import { apiClient, normalizeAxiosError, type AdminConnectionConfig } from './http'

export type { AdminConnectionConfig }

// ── Types ─────────────────────────────────────────────────────────────────────

export type ProviderType =
  | 'openai'
  | 'openai_compatible'
  | 'anthropic'
  | 'gemini'
  | 'azure'
  | 'custom'

export type ProviderCategory = 'official' | 'third_party' | 'cn_official' | 'custom'

export interface ProviderRecord {
  id: string
  name: string
  provider_type?: ProviderType | null
  app_type?: string | null
  api_key?: string | null
  api_key_header?: string | null
  base_url?: string | null
  openai_url?: string | null
  anthropic_url?: string | null
  default_model?: string | null
  supported_models?: string[] | null
  category?: ProviderCategory | null
  website_url?: string | null
  cost_multiplier?: string | null
  limit_daily_usd?: string | null
  limit_monthly_usd?: string | null
  is_enabled: boolean
  in_failover_queue?: boolean
  weight: number
  config?: Record<string, unknown> | null
  created_at?: number
  updated_at?: number
}

export interface ModelMappingItem {
  platform_model: string
  provider_model: string
}

export interface ProviderFormValues {
  name: string
  provider_type: ProviderType
  api_key: string
  base_url: string
  openai_url: string
  anthropic_url: string
  default_model: string
  supported_models_text: string
  category: ProviderCategory | '__none__'
  weight: string
  cost_multiplier: string
  limit_daily_usd: string
  limit_monthly_usd: string
  in_failover_queue: boolean
  config_text: string
  model_mappings: ModelMappingItem[]
}

export interface ProviderKeyRecord {
  id: string
  provider_id: string
  name: string | null
  key_preview: string
  is_active: boolean
  in_cooldown: boolean
  total_requests: number
  total_errors: number
  last_used_at: number | null
  last_error: string | null
  weight: number
  notes: string | null
  created_at: number | null
}

export interface TestProviderResult {
  success: boolean
  status_code: number
  latency_ms: number
  model: string
  message: string | null
}

export interface TestProviderBatchResult {
  results: TestProviderResult[]
}

// ── Form helpers ──────────────────────────────────────────────────────────────

function parseJsonObject(input: string): Record<string, unknown> {
  const trimmed = input.trim()
  if (!trimmed) return {}
  const value = JSON.parse(trimmed)
  if (typeof value !== 'object' || Array.isArray(value) || value === null) {
    throw new Error('配置 JSON 必须是对象，例如 {"timeout": 30}')
  }
  return value as Record<string, unknown>
}

function parseModelList(input: string): string[] {
  return input.split(/[\n,]/).map(s => s.trim()).filter(Boolean)
}

function parseOptionalNumber(input: string): number | undefined {
  return input.trim() ? Number(input) : undefined
}

function buildModelMappings(values: ProviderFormValues, supportedModels: string[]): Record<string, string> {
  const modelMappings: Record<string, string> = {}
  for (const m of values.model_mappings) {
    const platformModel = m.platform_model.trim().toLowerCase()
    const providerModel = m.provider_model.trim()
    if (platformModel && providerModel) modelMappings[platformModel] = providerModel
  }
  for (const model of supportedModels) {
    const key = model.toLowerCase().trim()
    if (!modelMappings[key]) modelMappings[key] = model.trim()
  }
  return modelMappings
}

export function createDefaultProviderForm(): ProviderFormValues {
  return {
    name: '',
    provider_type: 'openai',
    api_key: '',
    base_url: '',
    openai_url: '',
    anthropic_url: '',
    default_model: '',
    supported_models_text: '',
    category: '__none__',
    weight: '100',
    cost_multiplier: '1',
    limit_daily_usd: '',
    limit_monthly_usd: '',
    in_failover_queue: false,
    config_text: '{}',
    model_mappings: [],
  }
}

export function toProviderFormValues(provider: ProviderRecord): ProviderFormValues {
  const config = provider.config ?? {}
  return {
    name: provider.name ?? '',
    provider_type: provider.provider_type ?? 'custom',
    api_key: provider.api_key ?? '',
    base_url: provider.base_url ?? '',
    openai_url: provider.openai_url ?? (config as Record<string, string>).openai_url ?? '',
    anthropic_url: provider.anthropic_url ?? (config as Record<string, string>).anthropic_url ?? '',
    default_model: provider.default_model ?? '',
    supported_models_text: (provider.supported_models ?? []).join('\n'),
    category: provider.category || '__none__',
    weight: String(provider.weight ?? 100),
    cost_multiplier: provider.cost_multiplier ?? '1',
    limit_daily_usd: provider.limit_daily_usd ?? '',
    limit_monthly_usd: provider.limit_monthly_usd ?? '',
    in_failover_queue: Boolean(provider.in_failover_queue),
    config_text: JSON.stringify(provider.config ?? {}, null, 2),
    model_mappings: [],
  }
}

export function buildCreatePayload(values: ProviderFormValues) {
  const supportedModels = parseModelList(values.supported_models_text)
  const modelMappings = buildModelMappings(values, supportedModels)
  const config = parseJsonObject(values.config_text)
  if (values.openai_url.trim()) config.openai_url = values.openai_url.trim()
  if (values.anthropic_url.trim()) config.anthropic_url = values.anthropic_url.trim()
  return {
    name: values.name.trim(),
    provider_type: values.provider_type,
    api_key: values.api_key.trim() || null,
    base_url: values.base_url.trim() || null,
    openai_url: values.openai_url.trim() || null,
    anthropic_url: values.anthropic_url.trim() || null,
    default_model: values.default_model.trim() || null,
    supported_models: supportedModels,
    category: (values.category && values.category !== '__none__') ? values.category : null,
    weight: Number(values.weight || 100),
    config,
    model_mappings: modelMappings,
  }
}

export function buildUpdatePayload(values: ProviderFormValues) {
  const supportedModels = parseModelList(values.supported_models_text)
  const modelMappings = buildModelMappings(values, supportedModels)
  const config = parseJsonObject(values.config_text)
  if (values.openai_url.trim()) config.openai_url = values.openai_url.trim()
  if (values.anthropic_url.trim()) config.anthropic_url = values.anthropic_url.trim()
  return {
    name: values.name.trim(),
    api_key: values.api_key.trim() || null,
    base_url: values.base_url.trim() || null,
    openai_url: values.openai_url.trim() || null,
    anthropic_url: values.anthropic_url.trim() || null,
    default_model: values.default_model.trim() || null,
    supported_models: supportedModels,
    category: (values.category && values.category !== '__none__') ? values.category : null,
    weight: Number(values.weight || 100),
    cost_multiplier: parseOptionalNumber(values.cost_multiplier),
    limit_daily_usd: parseOptionalNumber(values.limit_daily_usd),
    limit_monthly_usd: parseOptionalNumber(values.limit_monthly_usd),
    in_failover_queue: values.in_failover_queue,
    config,
    model_mappings: modelMappings,
  }
}

// ── API calls ─────────────────────────────────────────────────────────────────

export async function listProviders(config: AdminConnectionConfig) {
  try {
    const r = await apiClient(config).get<ProviderRecord[]>('/admin/providers')
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function createProvider(config: AdminConnectionConfig, values: ProviderFormValues) {
  try {
    const r = await apiClient(config).post('/admin/providers', buildCreatePayload(values))
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function updateProvider(config: AdminConnectionConfig, providerId: string, values: ProviderFormValues) {
  try {
    const r = await apiClient(config).put(`/admin/providers/${providerId}`, buildUpdatePayload(values))
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function toggleProvider(config: AdminConnectionConfig, providerId: string, enabled: boolean) {
  try {
    const r = await apiClient(config).post(`/admin/providers/${providerId}/enable`, null, { params: { enabled } })
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function deleteProvider(config: AdminConnectionConfig, providerId: string) {
  try {
    await apiClient(config).delete(`/admin/providers/${providerId}`)
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function reloadProviders(config: AdminConnectionConfig) {
  try {
    const r = await apiClient(config, { timeout: 60000 }).post('/admin/reload')
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function resetCircuitBreakers(config: AdminConnectionConfig): Promise<{ reset: string[] }> {
  try {
    const r = await apiClient(config).post<{ reset: string[] }>('/admin/circuit-breakers/reset')
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

// ── Provider Keys ─────────────────────────────────────────────────────────────

export async function listProviderKeys(config: AdminConnectionConfig, providerId: string): Promise<ProviderKeyRecord[]> {
  try {
    const r = await apiClient(config).get<ProviderKeyRecord[]>('/admin/provider-keys', { params: { provider_id: providerId } })
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function addProviderKey(config: AdminConnectionConfig, data: { provider_id: string; name?: string; api_key: string; weight?: number }): Promise<ProviderKeyRecord> {
  try {
    const r = await apiClient(config).post<ProviderKeyRecord>('/admin/provider-keys', data)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function deleteProviderKey(config: AdminConnectionConfig, keyId: string): Promise<void> {
  try {
    await apiClient(config).delete(`/admin/provider-keys/${keyId}`)
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function toggleProviderKey(config: AdminConnectionConfig, keyId: string, enable: boolean): Promise<ProviderKeyRecord> {
  try {
    const endpoint = enable ? 'enable' : 'disable'
    const r = await apiClient(config).post<ProviderKeyRecord>(`/admin/provider-keys/${keyId}/${endpoint}`)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function revealProviderKey(config: AdminConnectionConfig, keyId: string): Promise<string> {
  try {
    const r = await apiClient(config).get<{ api_key: string }>(`/admin/provider-keys/${keyId}/reveal`)
    return r.data.api_key
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function testProvider(config: AdminConnectionConfig, providerId: string, model?: string): Promise<TestProviderResult | TestProviderBatchResult> {
  try {
    const r = await apiClient(config, { timeout: 60000 }).post<TestProviderResult | TestProviderBatchResult>(
      `/admin/providers/${providerId}/test`,
      null,
      { params: model ? { model } : {} },
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

// ── Provider health ───────────────────────────────────────────────────────────

export type ProviderStatus = 'ok' | 'degraded' | 'open' | 'no_keys' | 'disabled' | 'unknown'

export interface ProviderCircuitBreaker {
  state: 'closed' | 'open' | 'half_open'
  consecutive_failures: number
  recovery_remaining_s: number | null
  last_failure_ago_s: number | null
  last_success_ago_s: number | null
}

export interface ProviderKeyStats {
  total: number
  available: number
  in_cooldown: number
}

export interface ProviderLastProbe {
  is_healthy: boolean | null
  status: string
  last_check_at: number | null
  last_success_at: number | null
  last_failure_at: number | null
  avg_response_time_ms: number | null
  consecutive_failures: number
}

export interface ProviderHealthEntry {
  id: string
  name: string
  is_enabled: boolean
  status: ProviderStatus
  circuit_breaker: ProviderCircuitBreaker
  keys: ProviderKeyStats
  last_probe: ProviderLastProbe | null
}

export interface ProviderHealthResponse {
  providers: ProviderHealthEntry[]
}

export async function getProviderHealth(config: AdminConnectionConfig): Promise<ProviderHealthResponse> {
  try {
    const r = await apiClient(config).get<ProviderHealthResponse>('/admin/health')
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}
