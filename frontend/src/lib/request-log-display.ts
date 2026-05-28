export interface RoutedModelLogFields {
  model?: string | null
  requested_model?: string | null
  resolved_model?: string | null
  routing_mode?: string | null
}

function normalizeModel(value: string | null | undefined): string {
  return (value || '').trim()
}

export function formatRoutedModel(log: RoutedModelLogFields): string {
  const requestedModel = normalizeModel(log.requested_model)
  const resolvedModel = normalizeModel(log.resolved_model)
  const fallbackModel = normalizeModel(log.model)
  const routingMode = normalizeModel(log.routing_mode).toLowerCase()

  if (
    (routingMode === 'auto' || routingMode === 'random') &&
    requestedModel &&
    resolvedModel &&
    requestedModel !== resolvedModel
  ) {
    return `${requestedModel}->${resolvedModel}`
  }

  return requestedModel || fallbackModel || resolvedModel
}
