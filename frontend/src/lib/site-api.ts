import { apiClient, normalizeAxiosError, type AdminConnectionConfig } from './http'

export type SiteDomainSource = 'environment' | 'platform_domain' | 'product_domain' | 'product_subdomain'
export type SiteDomainStatus = 'active' | 'disabled' | 'pending' | 'verified'

export interface SiteCertificate {
  exists: boolean
  issuer: string
  path: string
  not_before: number | null
  not_after: number | null
  error: string
}

export interface SiteDomain {
  id: string
  domain: string
  source: SiteDomainSource
  domain_type: string
  status: SiteDomainStatus
  editable: boolean
  notes: string
  certificate: SiteCertificate
  created_at: number | null
  updated_at: number | null
}

export interface SiteDomainList {
  product_base_domain: string
  certificate_path: string
  domains: SiteDomain[]
}

export interface PlatformDomainPayload {
  domain: string
  domain_type?: 'primary' | 'alias'
  status?: 'active' | 'disabled'
  notes?: string
}

export async function listSiteDomains(config: AdminConnectionConfig): Promise<SiteDomainList> {
  try {
    const r = await apiClient(config).get<SiteDomainList>('/admin/site-domains')
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function createPlatformDomain(
  config: AdminConnectionConfig,
  payload: PlatformDomainPayload,
): Promise<SiteDomain> {
  try {
    const r = await apiClient(config).post<SiteDomain>('/admin/site-domains', payload)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function updatePlatformDomain(
  config: AdminConnectionConfig,
  id: string,
  payload: Pick<PlatformDomainPayload, 'status' | 'notes'>,
): Promise<SiteDomain> {
  try {
    const r = await apiClient(config).patch<SiteDomain>(`/admin/site-domains/${encodeURIComponent(id)}`, payload)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function deletePlatformDomain(config: AdminConnectionConfig, id: string): Promise<void> {
  try {
    await apiClient(config).delete(`/admin/site-domains/${encodeURIComponent(id)}`)
  } catch (e) { throw normalizeAxiosError(e) }
}
