import type { ModelPricingRecord, ProviderRef } from './model-pricing-api'
import type { UserModelRecord } from './user-api'

const SOLOAPI_PROVIDER: ProviderRef = { id: '__soloapi__', name: 'SoloAPI' }

export function modelProviderRefs(model: Pick<ModelPricingRecord | UserModelRecord, 'model_id' | 'providers'>): ProviderRef[] {
  if (model.providers?.length) return model.providers
  const normalized = model.model_id.trim().toLowerCase()
  if (normalized === 'auto' || normalized === 'random') return [SOLOAPI_PROVIDER]
  return []
}
