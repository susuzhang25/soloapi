export function displayProviderName(name?: string | null, fallback?: string | null): string {
  const primary = (name || '').trim()
  const secondary = (fallback || '').trim()
  const value = isUsableDisplayName(primary) ? primary : isUsableDisplayName(secondary) ? secondary : ''
  const normalized = value.toLowerCase()
  if (normalized === 'auto' || normalized === 'random' || normalized === '__auto__') {
    return 'SoloAPI'
  }
  return value
}

function isUsableDisplayName(value: string): boolean {
  if (!value) return false
  if (/^[?\s,，、]+$/.test(value)) return false
  if (/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(value)) return false
  return true
}
