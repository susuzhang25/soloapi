import { apiClient, normalizeAxiosError, type AdminConnectionConfig } from './http'

export type { AdminConnectionConfig }

export type ProductStatus = 'draft' | 'active' | 'suspended' | 'archived' | 'not_installed'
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

export interface ProductConfigVersion {
  id: string
  workspace_product_id: string
  version: number
  name: string
  config_json: Record<string, unknown>
  config_hash: string
  change_type: 'runtime' | 'structural' | 'infra' | 'mixed'
  requires_code_patch: boolean
  diff_summary: {
    changed_sections?: string[]
    section_count?: number
    old_hash?: string
    new_hash?: string
  }
  created_by_id: string | null
  created_at: number | null
}

export interface ProductRelease {
  id: string
  workspace_product_id: string
  version: string
  code_ref_type: 'commit' | 'artifact' | 'manual'
  code_ref: string
  config_version_id: string
  config_version_number: number | null
  config_snapshot: Record<string, unknown>
  config_hash: string
  status: 'draft' | 'testing' | 'live' | 'archived' | 'rolled_back'
  release_notes: string
  created_by_id: string | null
  created_at: number | null
  published_at: number | null
}

export interface ProductCurrentConfig {
  workspace_product_id: string
  draft_config_version_id: string | null
  testing_release_id: string | null
  live_release_id: string | null
  current_draft_snapshot: Record<string, unknown>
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
  builtin?: boolean
  installed?: boolean
  workspace_product_id?: string | null
}

export interface ProductModelRecord {
  model_id: string
  display_name: string
  input_cost_per_million: string
  output_cost_per_million: string
  cache_read_cost_per_million: string
  cache_creation_cost_per_million: string
  fixed_request_cost_usd: string
  context_length: number | null
  max_output_tokens: number | null
  supports_streaming: boolean
  supports_vision: boolean
  supports_function_calling: boolean
  supports_json_mode: boolean
  is_active: boolean
  product_enabled: boolean
  explicitly_enabled: boolean
  explicitly_disabled: boolean
  is_virtual: boolean
  providers: { id: string; name: string }[]
}

export interface ProductModelsResponse {
  config: {
    inherit_platform_models: boolean
    include_virtual_models: boolean
    enabled_model_ids: string[]
    disabled_model_ids: string[]
  }
  models: ProductModelRecord[]
}

export interface ProductPaymentResponse {
  config: {
    inherit_platform_payment: boolean
    enabled_payment_providers: string[]
    disabled_payment_providers: string[]
  }
  available_platform_providers: string[]
  platform_payment_providers?: Array<{
    key: string
    label: string
    source: string
    currency: string
    system_enabled: boolean
    available: boolean
    product_enabled: boolean
  }>
  enabled_providers: string[]
}

export interface ProductCreditPackage {
  id: string
  workspace_product_id: string | null
  name: string
  description: string
  package_type: 'credit' | 'request_quota' | 'mixed'
  price_amount: string
  price_currency: string
  payment_provider: string
  credit_amount: string
  request_count: number
  model_scope: string
  valid_days: number | null
  is_active: boolean
  sort_order: number
  created_at: number | null
  updated_at: number | null
  source: 'platform' | 'product'
  inherited: boolean
  product_enabled: boolean
}

export interface ProductBillingPlan {
  id: string
  workspace_product_id: string | null
  slug: string
  name: string
  description: string
  plan_code: string
  tier_name: string
  monthly_credits: string
  base_monthly_credits: string
  credit_multiplier: string
  billing_interval: string
  price_amount: string
  price_currency: string
  is_active: boolean
  sort_order: number
  source: 'platform' | 'product'
  inherited: boolean
  product_enabled: boolean
}

export interface ProductPackagesResponse {
  config: {
    inherit_platform_plans: boolean
    enabled_platform_plan_codes: string[]
    disabled_platform_plan_codes: string[]
    subscription_credit_multiplier: string
    inherit_platform_packages: boolean
    enabled_platform_package_ids: string[]
    disabled_platform_package_ids: string[]
  }
  plans: ProductBillingPlan[]
  packages: ProductCreditPackage[]
}

export interface ProductDomain {
  id: string
  workspace_product_id: string
  domain: string
  domain_type: 'platform_subdomain' | 'managed_domain' | 'subdomain' | 'custom'
  status: 'pending' | 'verified' | 'active' | 'disabled'
  is_primary: boolean
  dns_provider: string
  deployment_integration_id: string | null
  verification_token: string
  verified_at: number | null
  created_at: number | null
  updated_at: number | null
}

export interface DomainZone {
  domain: string
  provider: string
  deployment_integration_id: string | null
  deployment_integration_name: string
  wildcard_ready: boolean
  error?: string
}

export interface ProductLoginSettings {
  email_login_enabled: boolean
  email_registration_enabled: boolean
  email_code_login_enabled: boolean
  google: { enabled: boolean }
  github: { enabled: boolean }
  callback_url: string
  domains: string[]
}

export interface ProductDomainCreatePayload {
  domain?: string
  subdomain_prefix?: string
  base_domain?: string
  domain_type?: 'platform_subdomain' | 'managed_domain' | 'custom'
  deployment_integration_id?: string | null
  is_primary?: boolean
}

export type ProductCreditPackagePayload = Omit<
  ProductCreditPackage,
  'id' | 'workspace_product_id' | 'created_at' | 'updated_at' | 'source' | 'inherited' | 'product_enabled'
>

export interface ProductUserCandidate {
  id: string
  username: string
  email: string
  display_name: string
  role: string
  status: string
}

export interface BuiltinProduct {
  slug: string
  name: string
  description: string
  type: ProductType
  is_official: boolean
  installed: boolean
  workspace_product_id: string | null
  status: ProductStatus | 'not_installed'
  default_capabilities: Record<string, boolean>
  workspace_product?: WorkspaceProduct
}

export interface ProductConsoleTopModel {
  model: string
  requests: number
  charged_credits: string
  revenue_amount_usd: string
  total_cost_usd: string
}

export interface ProductConsoleSummary {
  workspace_product: WorkspaceProduct
  is_tokenrouter: boolean
  usage: {
    last_24h: UsageSummary24h
    last_7d: UsageSummary24h
    last_30d: UsageSummary24h
    top_models_30d: ProductConsoleTopModel[]
  }
  users: {
    total: number
    active: number
    disabled: number
    suspended: number
  }
  api_keys: {
    total: number
    active: number
  }
  orders: {
    total: number
    paid: number
  }
  models: {
    inherited: boolean
    provider_count: number
    enabled_provider_count: number
    model_pricing_count: number
    active_model_count: number
    virtual_model_count: number
    active_virtual_model_count: number
  }
  payment: {
    inherited: boolean
    enabled_providers: string[]
    email_login_enabled: boolean
    email_registration_enabled: boolean
    email_code_login_enabled: boolean
  }
  packages: {
    inherited: boolean
    package_count: number
    active_package_count: number
  }
  resources: ProductResources
}

export interface ProductUserRecord {
  id: string
  account_id: string
  username: string
  email: string
  display_name: string
  account_status: string
  account_role: string
  status: 'active' | 'disabled' | 'suspended'
  source: string
  balance: string
  api_key_count: number
  order_count: number
  requests_30d: number
  charged_credits_30d: string
  joined_at: number | null
  last_used_at: number | null
  updated_at: number | null
}

export interface ProductCreatePayload {
  name: string
  slug: string
  type: ProductType
  description?: string
  source?: string
  fullstack_platform?: 'cloudflare' | 'server'
  enabled_capabilities?: Record<string, boolean>
  database_service_id?: string
  external_service?: Record<string, unknown>
  github_repository_url?: string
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

export async function listBuiltinProducts(config: AdminConnectionConfig, workspaceId: string): Promise<BuiltinProduct[]> {
  try {
    const r = await apiClient(config).get<BuiltinProduct[]>(`/workspaces/${encodeURIComponent(workspaceId)}/builtin-products`)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function enableTokenRouter(config: AdminConnectionConfig, workspaceId: string): Promise<BuiltinProduct> {
  try {
    const r = await apiClient(config).post<BuiltinProduct>(`/workspaces/${encodeURIComponent(workspaceId)}/builtin-products/tokenrouter/enable`)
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

export async function getProductConsole(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
): Promise<ProductConsoleSummary> {
  try {
    const r = await apiClient(config).get<ProductConsoleSummary>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/console`,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function listProductModels(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
): Promise<ProductModelsResponse> {
  try {
    const r = await apiClient(config).get<ProductModelsResponse>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/models`,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function updateProductModels(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
  payload: ProductModelsResponse['config'],
): Promise<ProductModelsResponse> {
  try {
    const r = await apiClient(config).patch<ProductModelsResponse>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/models`,
      payload,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function getProductPayment(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
): Promise<ProductPaymentResponse> {
  try {
    const r = await apiClient(config).get<ProductPaymentResponse>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/payment`,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function updateProductPayment(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
  payload: ProductPaymentResponse['config'],
): Promise<ProductPaymentResponse> {
  try {
    const r = await apiClient(config).patch<ProductPaymentResponse>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/payment`,
      payload,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function listDomainZones(config: AdminConnectionConfig, workspaceId: string): Promise<DomainZone[]> {
  try {
    const r = await apiClient(config).get<DomainZone[]>(`/workspaces/${encodeURIComponent(workspaceId)}/domain-zones`)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function listProductDomains(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
): Promise<ProductDomain[]> {
  try {
    const r = await apiClient(config).get<ProductDomain[]>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/domains`,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function createProductDomain(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
  payload: ProductDomainCreatePayload,
): Promise<ProductDomain> {
  try {
    const r = await apiClient(config).post<ProductDomain>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/domains`,
      payload,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function updateProductDomain(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
  domainId: string,
  payload: Partial<Pick<ProductDomain, 'status' | 'is_primary'>>,
): Promise<ProductDomain> {
  try {
    const r = await apiClient(config).patch<ProductDomain>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/domains/${encodeURIComponent(domainId)}`,
      payload,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function deleteProductDomain(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
  domainId: string,
): Promise<void> {
  try {
    await apiClient(config).delete(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/domains/${encodeURIComponent(domainId)}`,
    )
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function getProductLoginSettings(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
): Promise<ProductLoginSettings> {
  try {
    const r = await apiClient(config).get<ProductLoginSettings>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/login-settings`,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function updateProductLoginSettings(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
  payload: ProductLoginSettings,
): Promise<ProductLoginSettings> {
  try {
    const r = await apiClient(config).patch<ProductLoginSettings>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/login-settings`,
      payload,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function listProductPackages(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
): Promise<ProductPackagesResponse> {
  try {
    const r = await apiClient(config).get<ProductPackagesResponse>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/packages`,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function updateProductPackageSettings(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
  payload: ProductPackagesResponse['config'],
): Promise<ProductPackagesResponse> {
  try {
    const r = await apiClient(config).patch<ProductPackagesResponse>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/packages/settings`,
      payload,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function createProductPackage(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
  payload: ProductCreditPackagePayload,
): Promise<ProductCreditPackage> {
  try {
    const r = await apiClient(config).post<ProductCreditPackage>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/packages`,
      payload,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function updateProductPackage(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
  packageId: string,
  payload: ProductCreditPackagePayload,
): Promise<ProductCreditPackage> {
  try {
    const r = await apiClient(config).put<ProductCreditPackage>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/packages/${encodeURIComponent(packageId)}`,
      payload,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function listProductUsers(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
): Promise<ProductUserRecord[]> {
  try {
    const r = await apiClient(config).get<ProductUserRecord[]>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/users`,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function listProductUserCandidates(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
  q = '',
): Promise<ProductUserCandidate[]> {
  try {
    const r = await apiClient(config).get<ProductUserCandidate[]>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/user-candidates`,
      { params: { q: q || undefined } },
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function addProductUser(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
  payload: { account_id?: string; email?: string; display_name?: string },
): Promise<ProductUserRecord> {
  try {
    const r = await apiClient(config).post<ProductUserRecord>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/users`,
      payload,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function updateProductUserStatus(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
  productUserId: string,
  status: ProductUserRecord['status'],
): Promise<ProductUserRecord> {
  try {
    const r = await apiClient(config).patch<ProductUserRecord>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/users/${encodeURIComponent(productUserId)}`,
      { status },
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function resetProductUserPassword(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
  productUserId: string,
  newPassword: string,
): Promise<void> {
  try {
    await apiClient(config).post(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/users/${encodeURIComponent(productUserId)}/reset-password`,
      { new_password: newPassword },
    )
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function adjustProductUserBalance(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
  productUserId: string,
  payload: { amount: string; description?: string },
): Promise<ProductUserRecord> {
  try {
    const r = await apiClient(config).post<ProductUserRecord>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/users/${encodeURIComponent(productUserId)}/balance`,
      payload,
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

export async function getProductCurrentConfig(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
): Promise<ProductCurrentConfig> {
  try {
    const r = await apiClient(config).get<ProductCurrentConfig>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/config/current`,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function createProductConfigVersion(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
  name = '',
): Promise<ProductConfigVersion> {
  try {
    const r = await apiClient(config).post<ProductConfigVersion>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/config/versions`,
      { name },
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function listProductConfigVersions(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
): Promise<ProductConfigVersion[]> {
  try {
    const r = await apiClient(config).get<ProductConfigVersion[]>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/config/versions`,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function getProductConfigVersion(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
  configVersionId: string,
): Promise<ProductConfigVersion> {
  try {
    const r = await apiClient(config).get<ProductConfigVersion>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/config/versions/${encodeURIComponent(configVersionId)}`,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function createProductRelease(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
  payload: {
    version: string
    config_version_id: string
    code_ref_type: ProductRelease['code_ref_type']
    code_ref?: string
    release_notes?: string
  },
): Promise<ProductRelease> {
  try {
    const r = await apiClient(config).post<ProductRelease>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/releases`,
      payload,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function listProductReleases(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
): Promise<ProductRelease[]> {
  try {
    const r = await apiClient(config).get<ProductRelease[]>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/releases`,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function publishProductReleaseTesting(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
  releaseId: string,
): Promise<ProductRelease> {
  try {
    const r = await apiClient(config).post<ProductRelease>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/releases/${encodeURIComponent(releaseId)}/publish-testing`,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function publishProductReleaseLive(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
  releaseId: string,
): Promise<ProductRelease> {
  try {
    const r = await apiClient(config).post<ProductRelease>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/releases/${encodeURIComponent(releaseId)}/publish-live`,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function rollbackProductRelease(
  config: AdminConnectionConfig,
  workspaceId: string,
  productId: string,
  releaseId: string,
  targetReleaseId: string,
): Promise<ProductRelease> {
  try {
    const r = await apiClient(config).post<ProductRelease>(
      `/workspaces/${encodeURIComponent(workspaceId)}/products/${encodeURIComponent(productId)}/releases/${encodeURIComponent(releaseId)}/rollback`,
      { target_release_id: targetReleaseId },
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
