export function displayProviderName(name?: string | null, fallback?: string | null): string {
  const value = (name || fallback || '').trim()
  const normalized = value.toLowerCase()
  if (normalized === 'auto' || normalized === 'random' || normalized === '__auto__') {
    return 'SoloAPI'
  }
  return value
}
