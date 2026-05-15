import axios from 'axios'

export type ProviderType =
  | 'openai'
  | 'openai_compatible'
  | 'anthropic'
  | 'gemini'
  | 'azure'
  | 'custom'

export type AppType = 'claude' | 'codex' | 'gemini' | 'generic'

export type ProviderCategory = 'official' | 'third_party' | 'cn_official' | 'custom'

export interface ProviderRecord {
  id: string
  name: string
  provider_type?: ProviderType | null
  app_type: AppType
  api_key?: string | null
  api_key_header?: string | null
  base_url?: string | null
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
  app_type: AppType
  api_key: string
  base_url: string
  default_model: string
  supported_models_text: string
  category: ProviderCategory | '__none__'
  weight: string
  cost_multiplier: string
  limit_daily_usd: string
  limit_monthly_usd: string
  in_failover_queue: boolean
  config_text: string
  // Model mappings: platform_model -> provider_model
  model_mappings: ModelMappingItem[]
}

export interface AdminConnectionConfig {
  baseUrl: string
  token: string
}

function createClient(config: AdminConnectionConfig) {
  const baseUrl = (config.baseUrl || '').trim().replace(/\/+$/, '') || '/api'

  return axios.create({
    baseURL: baseUrl === '/api' ? '/api' : baseUrl,
    timeout: 10000,
    headers: config.token
      ? {
          Authorization: config.token.startsWith('Bearer ')
            ? config.token
            : `Bearer ${config.token}`,
        }
      : undefined,
  })
}

function parseJsonObject(input: string): Record<string, unknown> {
  const trimmed = input.trim()
  if (!trimmed) {
    return {}
  }

  const value = JSON.parse(trimmed)
  if (typeof value !== 'object' || Array.isArray(value) || value === null) {
    throw new Error('配置 JSON 必须是对象，例如 {"timeout": 30}')
  }

  return value as Record<string, unknown>
}

function parseModelList(input: string): string[] {
  return input
    .split(/[\n,]/)
    .map((item) => item.trim())
    .filter(Boolean)
}

function parseOptionalNumber(input: string): number | undefined {
  if (!input.trim()) {
    return undefined
  }

  return Number(input)
}

export function createDefaultProviderForm(): ProviderFormValues {
  return {
    name: '',
    provider_type: 'openai',
    app_type: 'generic',
    api_key: '',
    base_url: '',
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
  return {
    name: provider.name ?? '',
    provider_type: provider.provider_type ?? 'custom',
    app_type: provider.app_type ?? 'generic',
    api_key: provider.api_key ?? '',
    base_url: provider.base_url ?? '',
    default_model: provider.default_model ?? '',
    supported_models_text: (provider.supported_models ?? []).join('\n'),
    category: provider.category || '__none__',
    weight: String(provider.weight ?? 100),
    cost_multiplier: provider.cost_multiplier ?? '1',
    limit_daily_usd: provider.limit_daily_usd ?? '',
    limit_monthly_usd: provider.limit_monthly_usd ?? '',
    in_failover_queue: Boolean(provider.in_failover_queue),
    config_text: JSON.stringify(provider.config ?? {}, null, 2),
    model_mappings: [], // Will be populated when editing
  }
}

export function buildCreatePayload(values: ProviderFormValues) {
  // Parse supported models
  const supportedModels = parseModelList(values.supported_models_text)
  
  // Build model mappings from form
  const modelMappings: Record<string, string> = {}
  for (const mapping of values.model_mappings) {
    if (mapping.platform_model && mapping.provider_model) {
      modelMappings[mapping.platform_model] = mapping.provider_model
    }
  }
  
  // For models without explicit mapping, use lowercase as platform_model
  for (const model of supportedModels) {
    const platformModel = model.toLowerCase().trim()
    if (!modelMappings[platformModel]) {
      modelMappings[platformModel] = model.trim()
    }
  }
  
  return {
    name: values.name.trim(),
    provider_type: values.provider_type,
    app_type: values.app_type,
    api_key: values.api_key.trim() || null,
    base_url: values.base_url.trim() || null,
    default_model: values.default_model.trim() || null,
    supported_models: supportedModels,
    category: (values.category && values.category !== '__none__') ? values.category : null,
    weight: Number(values.weight || 100),
    config: parseJsonObject(values.config_text),
    model_mappings: modelMappings,
  }
}

export function buildUpdatePayload(values: ProviderFormValues) {
  return {
    name: values.name.trim(),
    api_key: values.api_key.trim() || null,
    base_url: values.base_url.trim() || null,
    default_model: values.default_model.trim() || null,
    supported_models: parseModelList(values.supported_models_text),
    weight: Number(values.weight || 100),
    cost_multiplier: parseOptionalNumber(values.cost_multiplier),
    limit_daily_usd: parseOptionalNumber(values.limit_daily_usd),
    limit_monthly_usd: parseOptionalNumber(values.limit_monthly_usd),
    in_failover_queue: values.in_failover_queue,
    config: parseJsonObject(values.config_text),
  }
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

export async function listProviders(config: AdminConnectionConfig) {
  try {
    const response = await createClient(config).get<ProviderRecord[]>('/admin/providers')
    return response.data
  } catch (error) {
    throw normalizeAxiosError(error)
  }
}

export async function createProvider(config: AdminConnectionConfig, values: ProviderFormValues) {
  try {
    const response = await createClient(config).post('/admin/providers', buildCreatePayload(values))
    return response.data
  } catch (error) {
    throw normalizeAxiosError(error)
  }
}

export async function updateProvider(config: AdminConnectionConfig, providerId: string, values: ProviderFormValues) {
  try {
    const response = await createClient(config).put(`/admin/providers/${providerId}`, buildUpdatePayload(values))
    return response.data
  } catch (error) {
    throw normalizeAxiosError(error)
  }
}

export async function toggleProvider(config: AdminConnectionConfig, providerId: string, enabled: boolean) {
  try {
    const response = await createClient(config).post(`/admin/providers/${providerId}/enable`, null, {
      params: { enabled },
    })
    return response.data
  } catch (error) {
    throw normalizeAxiosError(error)
  }
}

export async function deleteProvider(config: AdminConnectionConfig, providerId: string) {
  try {
    await createClient(config).delete(`/admin/providers/${providerId}`)
  } catch (error) {
    throw normalizeAxiosError(error)
  }
}

export async function reloadProviders(config: AdminConnectionConfig) {
  try {
    const response = await createClient(config).post('/admin/reload', null, { timeout: 60000 })
    return response.data
  } catch (error) {
    throw normalizeAxiosError(error)
  }
}

// ── Provider Keys ─────────────────────────────────────────────────────────────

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

export async function listProviderKeys(config: AdminConnectionConfig, providerId: string): Promise<ProviderKeyRecord[]> {
  try {
    const response = await createClient(config).get<ProviderKeyRecord[]>('/admin/provider-keys', { params: { provider_id: providerId } })
    return response.data
  } catch (error) {
    throw normalizeAxiosError(error)
  }
}

export async function addProviderKey(config: AdminConnectionConfig, data: { provider_id: string; name?: string; api_key: string; weight?: number }): Promise<ProviderKeyRecord> {
  try {
    const response = await createClient(config).post<ProviderKeyRecord>('/admin/provider-keys', data)
    return response.data
  } catch (error) {
    throw normalizeAxiosError(error)
  }
}

export async function deleteProviderKey(config: AdminConnectionConfig, keyId: string): Promise<void> {
  try {
    await createClient(config).delete(`/admin/provider-keys/${keyId}`)
  } catch (error) {
    throw normalizeAxiosError(error)
  }
}

export async function toggleProviderKey(config: AdminConnectionConfig, keyId: string, enable: boolean): Promise<ProviderKeyRecord> {
  try {
    const endpoint = enable ? 'enable' : 'disable'
    const response = await createClient(config).post<ProviderKeyRecord>(`/admin/provider-keys/${keyId}/${endpoint}`)
    return response.data
  } catch (error) {
    throw normalizeAxiosError(error)
  }
}

export async function revealProviderKey(config: AdminConnectionConfig, keyId: string): Promise<string> {
  try {
    const response = await createClient(config).get<{ api_key: string }>(`/admin/provider-keys/${keyId}/reveal`)
    return response.data.api_key
  } catch (error) {
    throw normalizeAxiosError(error)
  }
}

export interface TestProviderResult {
  success: boolean
  status_code: number
  latency_ms: number
  model: string
  message: string | null
}

export async function testProvider(config: AdminConnectionConfig, providerId: string, model?: string): Promise<TestProviderResult> {
  try {
    const response = await createClient(config).post<TestProviderResult>(
      `/admin/providers/${providerId}/test`,
      null,
      { params: model ? { model } : {}, timeout: 35000 }
    )
    return response.data
  } catch (error) {
    throw normalizeAxiosError(error)
  }
}
