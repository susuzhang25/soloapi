import axios from 'axios'

export interface ProviderRef {
  id: string
  name: string
}

export interface ModelPricingRecord {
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
  updated_at: number
  providers: ProviderRef[]
}

export interface ModelPricingUpdateValues {
  display_name?: string
  input_cost_per_million?: string
  output_cost_per_million?: string
  cache_read_cost_per_million?: string
  cache_creation_cost_per_million?: string
  context_length?: number | null
  max_output_tokens?: number | null
  supports_streaming?: boolean
  supports_vision?: boolean
  supports_function_calling?: boolean
  supports_json_mode?: boolean
  is_active?: boolean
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

export async function listModelPricing(
  config: AdminConnectionConfig,
  providerId?: string
): Promise<ModelPricingRecord[]> {
  try {
    const params: Record<string, string> = {}
    if (providerId) params.provider_id = providerId
    const response = await createClient(config).get<ModelPricingRecord[]>('/admin/model-pricing', { params })
    return response.data
  } catch (error) {
    throw normalizeAxiosError(error)
  }
}

export async function updateModelPricing(
  config: AdminConnectionConfig,
  pricingId: string,
  values: ModelPricingUpdateValues
): Promise<ModelPricingRecord> {
  try {
    const response = await createClient(config).put<ModelPricingRecord>(`/admin/model-pricing/${pricingId}`, values)
    return response.data
  } catch (error) {
    throw normalizeAxiosError(error)
  }
}

export async function syncModelPricing(config: AdminConnectionConfig): Promise<{ message: string; created: number }> {
  try {
    const response = await createClient(config).post<{ message: string; created: number }>('/admin/model-pricing/sync')
    return response.data
  } catch (error) {
    throw normalizeAxiosError(error)
  }
}

export async function deleteModelPricing(config: AdminConnectionConfig, pricingId: string): Promise<void> {
  try {
    await createClient(config).delete(`/admin/model-pricing/${pricingId}`)
  } catch (error) {
    throw normalizeAxiosError(error)
  }
}
