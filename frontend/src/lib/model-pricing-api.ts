import { apiClient, normalizeAxiosError, type AdminConnectionConfig } from './http'

export type { AdminConnectionConfig }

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
  fixed_request_cost_usd: string
  usd_cny_rate: string
  cost_buffer: string
  markup: string
  credits_per_cny: string
  min_charge_credits: string
  request_quota_supported: boolean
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
  fixed_request_cost_usd?: string
  usd_cny_rate?: string
  cost_buffer?: string
  markup?: string
  credits_per_cny?: string
  min_charge_credits?: string
  request_quota_supported?: boolean
  context_length?: number | null
  max_output_tokens?: number | null
  supports_streaming?: boolean
  supports_vision?: boolean
  supports_function_calling?: boolean
  supports_json_mode?: boolean
  is_active?: boolean
}

export async function listModelPricing(
  config: AdminConnectionConfig,
  providerId?: string,
): Promise<ModelPricingRecord[]> {
  try {
    const params: Record<string, string> = {}
    if (providerId) params.provider_id = providerId
    const r = await apiClient(config).get<ModelPricingRecord[]>('/admin/model-pricing', { params })
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function updateModelPricing(
  config: AdminConnectionConfig,
  pricingId: string,
  values: ModelPricingUpdateValues,
): Promise<ModelPricingRecord> {
  try {
    const r = await apiClient(config).put<ModelPricingRecord>(`/admin/model-pricing/${pricingId}`, values)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function syncModelPricing(config: AdminConnectionConfig): Promise<{ message: string; created: number }> {
  try {
    const r = await apiClient(config).post<{ message: string; created: number }>('/admin/model-pricing/sync')
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function batchUpdateModelPricingStatus(
  config: AdminConnectionConfig,
  modelIds: string[],
  isActive: boolean,
): Promise<{ updated: number }> {
  try {
    const r = await apiClient(config).post<{ updated: number }>('/admin/model-pricing/batch-status', {
      model_ids: modelIds,
      is_active: isActive,
    })
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function deleteModelPricing(config: AdminConnectionConfig, pricingId: string): Promise<void> {
  try {
    await apiClient(config).delete(`/admin/model-pricing/${pricingId}`)
  } catch (e) { throw normalizeAxiosError(e) }
}
