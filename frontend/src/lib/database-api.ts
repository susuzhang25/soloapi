import { apiClient, normalizeAxiosError, type AdminConnectionConfig } from './http'

export type { AdminConnectionConfig }

export interface WorkspaceRef {
  id: string
  name: string
  slug: string
  type: string
  role: string
}

export interface WorkspaceProductRef {
  id: string
  name: string
  slug: string
  status: string
}

export interface DatabaseService {
  id: string
  workspace_id: string
  name: string
  service_type: 'postgresql' | 'cloudflare_d1' | 'mysql' | 'sqlite' | 'supabase'
  source_type: 'local_docker' | 'ssh_docker' | 'cloudflare' | 'external'
  provisioning_mode: 'isolated_container' | 'shared_container_database' | 'cloudflare_d1' | 'placeholder'
  integration_id: string | null
  integration: { id: string; name: string; provider: string } | null
  host: string
  port: number | null
  region: string
  docker_config: Record<string, unknown>
  connection_config: Record<string, unknown>
  capability_snapshot: Record<string, unknown>
  is_default: boolean
  status: 'available' | 'unavailable' | 'pending' | 'error' | 'disabled'
  last_checked_at: number | null
  last_error: string
  product_database_count: number
  created_at: number | null
  updated_at: number | null
}

export interface ProductDatabase {
  id: string
  workspace_id: string
  workspace_product_id: string
  workspace_product: WorkspaceProductRef | null
  database_service_id: string
  database_service: Pick<DatabaseService, 'id' | 'name' | 'service_type' | 'source_type' | 'provisioning_mode' | 'status'> | null
  name: string
  display_name: string
  external_database_id: string
  container_name: string
  volume_name: string
  status: 'creating' | 'available' | 'failed' | 'disabled' | 'archived'
  schema_snapshot: Record<string, unknown>
  table_count: number
  connection_preview: Record<string, unknown>
  secret_preview: Record<string, string>
  provisioning_error: string
  created_at: number | null
  updated_at: number | null
}

export interface DatabaseBackup {
  id: string
  workspace_id: string
  product_database_id: string
  product_database: ProductDatabase
  backup_type: string
  storage_type: string
  storage_path: string
  size_bytes: number | null
  metadata: Record<string, unknown>
  status: string
  error_message: string
  created_at: number | null
}

export interface DatabaseServicePayload {
  name: string
  service_type: string
  source_type: string
  provisioning_mode: string
  integration_id?: string | null
  host?: string
  port?: number | null
  region?: string
  docker_config?: Record<string, unknown>
  connection_config?: Record<string, unknown>
  is_default?: boolean
}

export interface ProductDatabasePayload {
  database_service_id: string
  name?: string | null
  display_name?: string
}

export async function listWorkspaces(config: AdminConnectionConfig): Promise<WorkspaceRef[]> {
  try {
    const r = await apiClient(config).get<WorkspaceRef[]>('/workspaces')
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function listWorkspaceProducts(config: AdminConnectionConfig, workspaceId: string): Promise<WorkspaceProductRef[]> {
  try {
    const r = await apiClient(config).get<WorkspaceProductRef[]>(`/workspaces/${encodeURIComponent(workspaceId)}/workspace-products`)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function listDatabaseServices(config: AdminConnectionConfig, workspaceId: string): Promise<DatabaseService[]> {
  try {
    const r = await apiClient(config).get<DatabaseService[]>(`/workspaces/${encodeURIComponent(workspaceId)}/database-services`)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function createDatabaseService(
  config: AdminConnectionConfig,
  workspaceId: string,
  payload: DatabaseServicePayload,
): Promise<DatabaseService> {
  try {
    const r = await apiClient(config, { timeout: 120_000 }).post<DatabaseService>(
      `/workspaces/${encodeURIComponent(workspaceId)}/database-services`,
      payload,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function checkDatabaseService(config: AdminConnectionConfig, workspaceId: string, serviceId: string): Promise<DatabaseService> {
  try {
    const r = await apiClient(config, { timeout: 120_000 }).post<DatabaseService>(
      `/workspaces/${encodeURIComponent(workspaceId)}/database-services/${encodeURIComponent(serviceId)}/check`,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function setDefaultDatabaseService(config: AdminConnectionConfig, workspaceId: string, serviceId: string): Promise<DatabaseService> {
  try {
    const r = await apiClient(config).post<DatabaseService>(
      `/workspaces/${encodeURIComponent(workspaceId)}/database-services/${encodeURIComponent(serviceId)}/set-default`,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function disableDatabaseService(config: AdminConnectionConfig, workspaceId: string, serviceId: string): Promise<DatabaseService> {
  try {
    const r = await apiClient(config).post<DatabaseService>(
      `/workspaces/${encodeURIComponent(workspaceId)}/database-services/${encodeURIComponent(serviceId)}/disable`,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function deleteDatabaseService(config: AdminConnectionConfig, workspaceId: string, serviceId: string): Promise<void> {
  try {
    await apiClient(config).delete(
      `/workspaces/${encodeURIComponent(workspaceId)}/database-services/${encodeURIComponent(serviceId)}`,
    )
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function listProductDatabases(config: AdminConnectionConfig, workspaceId: string): Promise<ProductDatabase[]> {
  try {
    const r = await apiClient(config).get<ProductDatabase[]>(`/workspaces/${encodeURIComponent(workspaceId)}/product-databases`)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function createProductDatabase(
  config: AdminConnectionConfig,
  workspaceId: string,
  workspaceProductId: string,
  payload: ProductDatabasePayload,
): Promise<ProductDatabase> {
  try {
    const r = await apiClient(config, { timeout: 180_000 }).post<ProductDatabase>(
      `/workspaces/${encodeURIComponent(workspaceId)}/workspace-products/${encodeURIComponent(workspaceProductId)}/databases`,
      payload,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function retryProductDatabase(config: AdminConnectionConfig, workspaceId: string, databaseId: string): Promise<ProductDatabase> {
  try {
    const r = await apiClient(config, { timeout: 180_000 }).post<ProductDatabase>(
      `/workspaces/${encodeURIComponent(workspaceId)}/product-databases/${encodeURIComponent(databaseId)}/retry`,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function refreshProductDatabaseSchema(config: AdminConnectionConfig, workspaceId: string, databaseId: string): Promise<ProductDatabase> {
  try {
    const r = await apiClient(config, { timeout: 120_000 }).post<ProductDatabase>(
      `/workspaces/${encodeURIComponent(workspaceId)}/product-databases/${encodeURIComponent(databaseId)}/refresh-schema`,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function listDatabaseBackups(config: AdminConnectionConfig, workspaceId: string): Promise<DatabaseBackup[]> {
  try {
    const r = await apiClient(config).get<DatabaseBackup[]>(`/workspaces/${encodeURIComponent(workspaceId)}/database-backups`)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function createDatabaseBackup(config: AdminConnectionConfig, workspaceId: string, databaseId: string): Promise<DatabaseBackup> {
  try {
    const r = await apiClient(config).post<DatabaseBackup>(
      `/workspaces/${encodeURIComponent(workspaceId)}/product-databases/${encodeURIComponent(databaseId)}/backups`,
      { backup_type: 'manual', storage_type: 'local' },
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}
