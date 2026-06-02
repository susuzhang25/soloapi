import { apiClient, normalizeAxiosError, type AdminConnectionConfig } from './http'

export type { AdminConnectionConfig }

export type ProductStatus = 'draft' | 'active' | 'suspended' | 'archived'
export type ProductType = 'router' | 'agent' | 'api' | 'app' | 'workflow'
export type DeploymentEnvironment = 'dev' | 'staging' | 'production'
export type DeploymentComponentType = 'frontend' | 'backend' | 'worker' | 'storage' | 'domain' | 'other'
export type BindingStatus = 'unknown' | 'healthy' | 'error' | 'disabled'

export interface ProductDatabaseSummary {
  id: string
  database_service_id: string
  database_service_name: string
  name: string
  display_name: string
  external_database_id: string
  container_name: string
  status: 'creating' | 'available' | 'failed' | 'disabled' | 'archived'
  table_count: number
  connection_preview: Record<string, unknown>
  secret_preview: Record<string, string>
  provisioning_error: string
  created_at: number | null
  updated_at: number | null
}

export interface UsageSummary24h {
  requests: number
  success: number
  errors: number
  input_tokens: number
  output_tokens: number
  total_cost_usd: string
  revenue_amount_usd: string
  gross_profit_usd: string
  charged_credits: string
}

export interface ProductDeploymentBinding {
  id: string
  workspace_id: string
  workspace_product_id: string
  deployment_integration_id: string
  deployment_integration: {
    id: string
    name: string
    provider: string
    status: string
  }
  environment: DeploymentEnvironment
  component_type: DeploymentComponentType
  name: string
  url: string
  status: BindingStatus
  notes: string
  metadata: Record<string, unknown>
  created_at: number | null
  updated_at: number | null
}

export interface ProductResources {
  workspace_product_id: string
  database: ProductDatabaseSummary | null
  database_status: string
  deployment_bindings: ProductDeploymentBinding[]
  deployment_binding_count: number
}

export interface WorkspaceProduct {
  id: string
  workspace_id: string
  product_definition_id: string
  slug: string
  name: string
  definition_name: string
  description: string
  type: ProductType
  status: ProductStatus
  definition_status: string
  visibility: string
  enabled_capabilities: Record<string, boolean>
  capability_settings: Record<string, unknown>
  settings: Record<string, unknown>
  install_source: string
  installed_at: number | null
  updated_at: number | null
  database?: ProductDatabaseSummary | null
  database_status?: string
  deployment_binding_count?: number
  usage_24h?: UsageSummary24h
  resources?: ProductResources
  warnings?: string[]
  product_database?: ProductDatabaseSummary
}

export interface ProductCreatePayload {
  name: string
  slug: string
  type: ProductType
  description?: string
  enabled_capabilities?: Record<string, boolean>
  database_service_id: string
}

export interface ProductPatchPayload {
  name?: string
  slug?: string
  type?: ProductType
  status?: ProductStatus
  description?: string
}

export interface ProductDeploymentBindingPayload {
  deployment_integration_id: string
  environment: DeploymentEnvironment
  component_type: DeploymentComponentType
  name?: string
  url?: string
  status?: BindingStatus
  notes?: string
  metadata?: Record<string, unknown>
}

export async function listProducts(
  config: AdminConnectionConfig,
  workspaceId: string,
  status = '',
): Promise<WorkspaceProduct[]> {
  try {
    const r = await apiClient(config).get<WorkspaceProduct[]>(`/workspaces/${encodeURIComponent(workspaceId)}/products`, {
      params: { status: status || undefined },
    })
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function createProduct(
  config: AdminConnectionConfig,
  workspaceId: string,
  payload: ProductCreatePayload,
): Promise<WorkspaceProduct> {
  try {
    const r = await apiClient(config, { timeout: 180_000 }).post<WorkspaceProduct>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products`,
      payload,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function getProduct(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
): Promise<WorkspaceProduct> {
  try {
    const r = await apiClient(config).get<WorkspaceProduct>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}`,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function updateProduct(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
  payload: ProductPatchPayload,
): Promise<WorkspaceProduct> {
  try {
    const r = await apiClient(config).patch<WorkspaceProduct>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}`,
      payload,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function updateProductCapabilities(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
  enabled_capabilities: Record<string, boolean>,
): Promise<WorkspaceProduct> {
  try {
    const r = await apiClient(config).patch<WorkspaceProduct>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/capabilities`,
      { enabled_capabilities },
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function getProductResources(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
): Promise<ProductResources> {
  try {
    const r = await apiClient(config).get<ProductResources>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/resources`,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function createProductDeploymentBinding(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
  payload: ProductDeploymentBindingPayload,
): Promise<ProductDeploymentBinding> {
  try {
    const r = await apiClient(config).post<ProductDeploymentBinding>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/deployment-bindings`,
      payload,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function deleteProductDeploymentBinding(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
  bindingId: string,
): Promise<void> {
  try {
    await apiClient(config).delete(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/deployment-bindings/${encodeURIComponent(bindingId)}`,
    )
  } catch (e) { throw normalizeAxiosError(e) }
}
