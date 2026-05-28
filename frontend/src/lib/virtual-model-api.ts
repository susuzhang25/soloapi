import { apiClient, normalizeAxiosError, type AdminConnectionConfig } from './http'

export type { AdminConnectionConfig }

export type VirtualModelMode = 'auto' | 'random'
export type PricingPolicy = 'alias' | 'selected_model'

export interface VirtualModelCandidateRecord {
  id: string
  virtual_model_id: string
  target_model: string
  provider_id: string | null
  provider_name: string | null
  weight: number
  quality_score: string
  min_context_length: number | null
  supports_vision: boolean | null
  supports_function_calling: boolean | null
  supports_json_mode: boolean | null
  is_active: boolean
  sort_order: number
  notes: string | null
  created_at: number | null
  updated_at: number | null
}

export interface VirtualModelRecord {
  id: string
  model_id: string
  display_name: string
  mode: VirtualModelMode
  pricing_policy: PricingPolicy
  expose_to_users: boolean
  is_active: boolean
  config: Record<string, unknown>
  notes: string | null
  created_at: number | null
  updated_at: number | null
  candidates: VirtualModelCandidateRecord[]
}

export interface VirtualModelPayload {
  model_id?: string
  display_name?: string
  mode?: VirtualModelMode
  pricing_policy?: PricingPolicy
  expose_to_users?: boolean
  is_active?: boolean
  config?: Record<string, unknown>
  notes?: string
}

export interface VirtualModelCandidatePayload {
  target_model: string
  provider_id?: string | null
  weight?: number
  quality_score?: string
  min_context_length?: number | null
  supports_vision?: boolean | null
  supports_function_calling?: boolean | null
  supports_json_mode?: boolean | null
  is_active?: boolean
  sort_order?: number
  notes?: string
}

export async function listVirtualModels(config: AdminConnectionConfig): Promise<VirtualModelRecord[]> {
  try {
    const r = await apiClient(config).get<VirtualModelRecord[]>('/admin/virtual-models')
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function createVirtualModel(
  config: AdminConnectionConfig,
  payload: VirtualModelPayload,
): Promise<VirtualModelRecord> {
  try {
    const r = await apiClient(config).post<VirtualModelRecord>('/admin/virtual-models', payload)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function updateVirtualModel(
  config: AdminConnectionConfig,
  modelId: string,
  payload: VirtualModelPayload,
): Promise<VirtualModelRecord> {
  try {
    const r = await apiClient(config).put<VirtualModelRecord>(`/admin/virtual-models/${modelId}`, payload)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function deleteVirtualModel(config: AdminConnectionConfig, modelId: string): Promise<void> {
  try {
    await apiClient(config).delete(`/admin/virtual-models/${modelId}`)
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function createVirtualModelCandidate(
  config: AdminConnectionConfig,
  modelId: string,
  payload: VirtualModelCandidatePayload,
): Promise<VirtualModelCandidateRecord> {
  try {
    const r = await apiClient(config).post<VirtualModelCandidateRecord>(
      `/admin/virtual-models/${modelId}/candidates`,
      payload,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function updateVirtualModelCandidate(
  config: AdminConnectionConfig,
  candidateId: string,
  payload: VirtualModelCandidatePayload,
): Promise<VirtualModelCandidateRecord> {
  try {
    const r = await apiClient(config).put<VirtualModelCandidateRecord>(
      `/admin/virtual-model-candidates/${candidateId}`,
      payload,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function deleteVirtualModelCandidate(config: AdminConnectionConfig, candidateId: string): Promise<void> {
  try {
    await apiClient(config).delete(`/admin/virtual-model-candidates/${candidateId}`)
  } catch (e) { throw normalizeAxiosError(e) }
}
