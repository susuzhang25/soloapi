import { apiClient, normalizeAxiosError, type AdminConnectionConfig } from './http'

export type { AdminConnectionConfig }

export interface DeploymentPermission {
  name: string
  scope?: string
  label?: string
  effect?: string
  resources?: Record<string, unknown>
}

export interface DeploymentCapability {
  name: string
  status: string
  detail?: string
}

export interface DeploymentIntegration {
  id: string
  provider: 'cloudflare' | 'tencent' | 'ssh'
  name: string
  status: 'unknown' | 'healthy' | 'error'
  public_config: Record<string, unknown>
  secret_preview: Record<string, string>
  permissions: DeploymentPermission[]
  capabilities: DeploymentCapability[]
  metadata: Record<string, unknown>
  last_checked_at: number | null
  last_error: string
  created_at: number | null
  updated_at: number | null
}

export interface CloudflareConnectPayload {
  name: string
  account_id?: string
  api_token: string
}

export interface TencentConnectPayload {
  name: string
  secret_id: string
  secret_key: string
  region: string
}

export interface SSHConnectPayload {
  name: string
  host: string
  port: number
  username: string
  private_key?: string
  key_path?: string
}

export async function listDeploymentIntegrations(config: AdminConnectionConfig): Promise<DeploymentIntegration[]> {
  try {
    const r = await apiClient(config).get<DeploymentIntegration[]>('/admin/deployments/integrations')
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function connectCloudflare(
  config: AdminConnectionConfig,
  data: CloudflareConnectPayload,
): Promise<DeploymentIntegration> {
  try {
    const r = await apiClient(config, { timeout: 120_000 }).post<DeploymentIntegration>('/admin/deployments/cloudflare', data)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function connectTencent(
  config: AdminConnectionConfig,
  data: TencentConnectPayload,
): Promise<DeploymentIntegration> {
  try {
    const r = await apiClient(config, { timeout: 120_000 }).post<DeploymentIntegration>('/admin/deployments/tencent', data)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function connectSSH(
  config: AdminConnectionConfig,
  data: SSHConnectPayload,
): Promise<DeploymentIntegration> {
  try {
    const r = await apiClient(config, { timeout: 120_000 }).post<DeploymentIntegration>('/admin/deployments/ssh', data)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function refreshDeploymentIntegration(
  config: AdminConnectionConfig,
  id: string,
): Promise<DeploymentIntegration> {
  try {
    const r = await apiClient(config, { timeout: 120_000 }).post<DeploymentIntegration>(
      `/admin/deployments/integrations/${encodeURIComponent(id)}/refresh`,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function deleteDeploymentIntegration(config: AdminConnectionConfig, id: string): Promise<void> {
  try {
    await apiClient(config).delete(`/admin/deployments/integrations/${encodeURIComponent(id)}`)
  } catch (e) { throw normalizeAxiosError(e) }
}
