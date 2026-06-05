/**
 * User-facing and admin user-management API calls.
 *
 * All HTTP is done through the shared clients in ``./http``:
 * - ``apiClient``  → baseURL = /api  (admin endpoints: /admin/*)
 * - ``rootClient`` → baseURL = ''    (user endpoints: /api/user/*, /auth/*)
 */
import { apiClient, rootClient, normalizeAxiosError, type AdminConnectionConfig } from './http'

export type { AdminConnectionConfig }

// ── User API Keys ─────────────────────────────────────────────────────────────

export interface UserApiKey {
  id: string
  name: string | null
  key_prefix: string | null
  key_value: string | null
  is_active: boolean
  expires_at: number | null
  daily_limit_usd: string | null
  total_requests: number
  total_cost_usd: string
  created_at: number | null
  last_used_at: number | null
}

export interface UserApiKeyCreated extends UserApiKey {
  raw_key: string
}

export async function listMyKeys(config: AdminConnectionConfig): Promise<UserApiKey[]> {
  try {
    const r = await rootClient(config).get<UserApiKey[]>('/api/user/api-keys')
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function createMyKey(
  config: AdminConnectionConfig,
  name: string,
  dailyLimitUsd?: string,
): Promise<UserApiKeyCreated> {
  try {
    const params: Record<string, string> = { name }
    if (dailyLimitUsd) params.daily_limit_usd = dailyLimitUsd
    const r = await rootClient(config).post<UserApiKeyCreated>('/api/user/api-keys', null, { params })
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function deleteMyKey(config: AdminConnectionConfig, keyId: string): Promise<void> {
  try {
    await rootClient(config).delete(`/api/user/api-keys/${keyId}`)
  } catch (e) { throw normalizeAxiosError(e) }
}

// ── User Request Logs ─────────────────────────────────────────────────────────

export interface UserRequestLog {
  id: number
  provider_id: string | null
  provider_name: string | null
  api_key_name: string | null
  model: string | null
  requested_model: string | null
  resolved_model: string | null
  routing_mode: string | null
  input_tokens: number
  output_tokens: number
  cache_read_tokens: number
  cache_creation_tokens: number
  total_cost_usd: string
  charge_mode: string | null
  charged_credits: string
  quota_count_before: number | null
  quota_count_after: number | null
  latency_ms: number | null
  status_code: number
  error_message: string | null
  is_streaming: boolean
  created_at: number
}

export interface RequestLogListResponse {
  total: number
  page: number
  page_size: number
  items: UserRequestLog[]
}

export async function listMyLogs(
  config: AdminConnectionConfig,
  params: { page?: number; page_size?: number; model?: string; sort?: 'asc' | 'desc' },
): Promise<RequestLogListResponse> {
  try {
    const r = await rootClient(config).get<RequestLogListResponse>('/api/user/request-logs', { params })
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

// ── User Model List (read-only) ───────────────────────────────────────────────

export interface UserRequestQuota {
  id: string
  user_id: string
  model_scope: string
  total_count: number
  used_count: number
  remaining_count: number
  starts_at: number | null
  expires_at: number | null
  status: string
  notes: string | null
  created_at: number | null
  updated_at: number | null
}

export interface CreditPackage {
  id: string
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
  paddle_price_id: string
}

export interface BillingPlan {
  id: string
  workspace_product_id: string | null
  slug: string
  name: string
  description: string
  plan_code: string
  tier_name: string
  benefits: string[]
  badge: string
  highlighted: boolean
  annual_discount_percent: string
  activity_discount_percent: string
  auto_generated: boolean
  monthly_credits: string
  base_monthly_credits: string
  credit_multiplier: string
  billing_interval: string
  price_amount: string
  price_currency: string
  is_active: boolean
  sort_order: number
  paddle_price_id: string
  created_at: number | null
  updated_at: number | null
}

export interface MembershipTier {
  id: string
  code: string
  name: string
  description: string
  benefits: string[]
  badge: string
  highlighted: boolean
  annual_discount_percent: string
  activity_discount_percent: string
  is_active: boolean
  sort_order: number
  created_at: number | null
  updated_at: number | null
}

export interface BillingCatalog {
  plans: BillingPlan[]
  credit_packs: CreditPackage[]
}

export interface UserMembership {
  status: 'free' | 'active' | 'trialing' | 'past_due' | 'paused' | 'canceled'
  tier_code: string
  tier_name: string
  plan_name: string
  billing_interval: string
  current_period_starts_at: number | null
  current_period_ends_at: number | null
  period_credits: string
  period_spent_credits: string
  period_remaining_credits: string
}

export interface PaddleCheckoutPayload {
  price_id: string
  transaction_id: string
  custom_data: Record<string, string>
  client_token: string
  environment: 'sandbox' | 'production'
}

export interface RechargeOrder {
  id: string
  order_no: string
  user_id: string
  username: string | null
  package_id: string | null
  package_name: string
  package_type: string
  status: string
  price_amount: string
  price_currency: string
  credit_amount: string
  request_count: number
  model_scope: string | null
  valid_days: number | null
  payment_provider: string | null
  payment_trade_no: string | null
  paid_at: number | null
  granted_at: number | null
  expires_at: number | null
  created_at: number | null
  updated_at: number | null
}

export async function listMyRequestQuotas(config: AdminConnectionConfig): Promise<UserRequestQuota[]> {
  try {
    const r = await rootClient(config).get<UserRequestQuota[]>('/api/user/request-quotas')
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function listUserCreditPackages(config: AdminConnectionConfig): Promise<CreditPackage[]> {
  try {
    const r = await rootClient(config).get<CreditPackage[]>('/api/user/credit-packages')
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function listMyRechargeOrders(config: AdminConnectionConfig, limit = 50): Promise<RechargeOrder[]> {
  try {
    const r = await rootClient(config).get<RechargeOrder[]>('/api/user/recharge-orders', { params: { limit } })
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function createMyRechargeOrder(
  config: AdminConnectionConfig,
  packageId: string,
): Promise<RechargeOrder> {
  try {
    const r = await rootClient(config).post<RechargeOrder>('/api/user/recharge-orders', { package_id: packageId })
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function cancelMyRechargeOrder(config: AdminConnectionConfig, orderId: string): Promise<RechargeOrder> {
  try {
    const r = await rootClient(config).post<RechargeOrder>(`/api/user/recharge-orders/${orderId}/cancel`)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function syncMyRechargeOrder(config: AdminConnectionConfig, orderId: string): Promise<RechargeOrder> {
  try {
    const r = await rootClient(config).post<RechargeOrder>(`/api/user/recharge-orders/${orderId}/sync`)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function getMyRechargeOrderReceipt(config: AdminConnectionConfig, orderId: string): Promise<string> {
  try {
    const r = await rootClient(config).get<{ receipt_url: string }>(`/api/user/recharge-orders/${orderId}/receipt`)
    return r.data.receipt_url
  } catch (e) { throw normalizeAxiosError(e) }
}

export interface PayOrderResult {
  pay_url: string
  pay_html: string
}

export async function payMyRechargeOrder(
  config: AdminConnectionConfig,
  orderId: string,
  payway: string,
): Promise<PayOrderResult> {
  try {
    const r = await rootClient(config).post<PayOrderResult>(`/api/user/recharge-orders/${orderId}/pay`, { payway })
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export interface PaymentMethodsResult {
  methods: string[]
}

export async function listPaymentMethods(config: AdminConnectionConfig): Promise<PaymentMethodsResult> {
  try {
    const r = await rootClient(config).get<PaymentMethodsResult>('/api/user/payment/methods')
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export interface UserModelProvider {
  id: string
  name: string
}

export interface UserModelRecord {
  model_id: string
  display_name: string
  input_cost_per_million: string
  output_cost_per_million: string
  cache_read_cost_per_million: string
  cache_creation_cost_per_million: string
  context_length: number | null
  max_output_tokens: number | null
  supports_streaming: boolean
  supports_vision: boolean
  supports_function_calling: boolean
  supports_json_mode: boolean
  is_active: boolean
  providers: UserModelProvider[]
}

export async function listUserModels(config: AdminConnectionConfig): Promise<UserModelRecord[]> {
  try {
    const r = await rootClient(config).get<UserModelRecord[]>('/api/user/models')
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

// ── Admin User Management ─────────────────────────────────────────────────────

export type UserRole = 'admin' | 'user' | 'guest'

export interface UserRecord {
  id: string
  username: string
  display_name: string | null
  email: string | null
  role: UserRole
  status: string
  balance: string
  notes: string | null
  created_at: number | null
  updated_at: number | null
  last_login_at: number | null
}

export interface UserFormValues {
  username: string
  display_name: string
  email: string
  role: UserRole
  notes: string
  password?: string
}

export type UserUpdateValues = Partial<Omit<UserFormValues, 'password'>> & {
  status?: 'active' | 'disabled'
}

export interface UserTransaction {
  id: string
  type: string
  amount: string
  payment_amount: string
  payment_currency: string
  base_amount_usd: string
  exchange_rate: string
  payment_provider: string
  payment_status: string
  balance_before: string
  balance_after: string
  description: string | null
  created_at: number | null
}

export async function getBillingCatalog(config: AdminConnectionConfig): Promise<BillingCatalog> {
  try {
    const r = await rootClient(config).get<BillingCatalog>('/api/billing/catalog')
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function getUserMembership(config: AdminConnectionConfig): Promise<UserMembership> {
  try {
    const r = await rootClient(config).get<UserMembership>('/api/user/membership')
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function createBillingCheckout(
  config: AdminConnectionConfig,
  itemType: 'subscription' | 'credit_pack',
  itemId?: string,
  orderId?: string,
): Promise<PaddleCheckoutPayload> {
  try {
    const r = await rootClient(config).post<PaddleCheckoutPayload>('/api/billing/checkout', {
      item_type: itemType,
      item_id: itemId,
      order_id: orderId,
    })
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export interface UserTransactionListResponse {
  total: number
  page: number
  page_size: number
  items: UserTransaction[]
}

export async function listUsers(config: AdminConnectionConfig): Promise<UserRecord[]> {
  try {
    const r = await apiClient(config).get<UserRecord[]>('/admin/users')
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function createUser(config: AdminConnectionConfig, data: UserFormValues): Promise<UserRecord> {
  try {
    const r = await apiClient(config).post<UserRecord>('/admin/users', data)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function updateUser(config: AdminConnectionConfig, userId: string, data: UserUpdateValues): Promise<void> {
  try {
    await apiClient(config).put(`/admin/users/${userId}`, null, { params: data })
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function deleteUser(config: AdminConnectionConfig, userId: string): Promise<void> {
  try {
    await apiClient(config).delete(`/admin/users/${userId}`)
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function adjustBalance(
  config: AdminConnectionConfig,
  userId: string,
  amount: string,
  description?: string,
  referenceId?: string,
): Promise<{ balance: string }> {
  try {
    const r = await apiClient(config).post<{ balance: string }>(`/admin/users/${userId}/balance`, {
      amount,
      description,
      reference_id: referenceId,
    })
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function getUserTransactions(
  config: AdminConnectionConfig,
  userId: string,
  params: { page?: number; page_size?: number } = {},
): Promise<UserTransactionListResponse> {
  try {
    const r = await apiClient(config).get<UserTransactionListResponse>(`/admin/users/${userId}/transactions`, {
      params: {
        page: params.page ?? 1,
        page_size: params.page_size ?? 10,
      },
    })
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

// ── Admin Request Quotas ──────────────────────────────────────────────────

export interface GrantQuotaPayload {
  model_scope: string
  total_count: number
  starts_at?: number
  expires_at?: number
  notes?: string
}

export async function listAdminUserQuotas(
  config: AdminConnectionConfig,
  userId: string,
): Promise<UserRequestQuota[]> {
  try {
    const r = await apiClient(config).get<UserRequestQuota[]>(`/admin/users/${userId}/request-quotas`)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function grantAdminUserQuota(
  config: AdminConnectionConfig,
  userId: string,
  payload: GrantQuotaPayload,
): Promise<UserRequestQuota> {
  try {
    const r = await apiClient(config).post<UserRequestQuota>(`/admin/users/${userId}/request-quotas`, payload)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

// ── User Dashboard ────────────────────────────────────────────────────────────

export interface UserDashboardStats {
  balance: string
  active_api_keys: number
  today: {
    requests: number
    success: number
    errors: number
    input_tokens: number
    output_tokens: number
    cost_usd: number
    charged_credits: number
  }
  total: {
    requests: number
    success: number
    errors: number
    input_tokens: number
    output_tokens: number
    cost_usd: number
    charged_credits: number
  }
}

export async function listAdminCreditPackages(config: AdminConnectionConfig): Promise<CreditPackage[]> {
  try {
    const r = await apiClient(config).get<CreditPackage[]>('/admin/credit-packages')
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export type CreditPackagePayload = Omit<CreditPackage, 'id' | 'created_at' | 'updated_at' | 'paddle_price_id'>

export type BillingPlanPayload = Pick<
  BillingPlan,
  'slug' | 'name' | 'description' | 'plan_code' | 'billing_interval' | 'price_amount' | 'price_currency' | 'monthly_credits' | 'is_active' | 'sort_order'
>

export type MembershipTierPayload = Omit<MembershipTier, 'id' | 'created_at' | 'updated_at'>

export async function listMembershipTiers(config: AdminConnectionConfig): Promise<MembershipTier[]> {
  try {
    const r = await apiClient(config).get<MembershipTier[]>('/admin/membership-tiers')
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function createMembershipTier(
  config: AdminConnectionConfig,
  payload: MembershipTierPayload,
): Promise<MembershipTier> {
  try {
    const r = await apiClient(config).post<MembershipTier>('/admin/membership-tiers', payload)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function updateMembershipTier(
  config: AdminConnectionConfig,
  tierId: string,
  payload: MembershipTierPayload,
): Promise<MembershipTier> {
  try {
    const r = await apiClient(config).put<MembershipTier>(`/admin/membership-tiers/${tierId}`, payload)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function deleteMembershipTier(config: AdminConnectionConfig, tierId: string): Promise<void> {
  try {
    await apiClient(config).delete(`/admin/membership-tiers/${tierId}`)
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function listAdminPlans(config: AdminConnectionConfig): Promise<BillingPlan[]> {
  try {
    const r = await apiClient(config).get<BillingPlan[]>('/admin/plans')
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function createAdminPlan(
  config: AdminConnectionConfig,
  payload: BillingPlanPayload,
): Promise<BillingPlan> {
  try {
    const r = await apiClient(config).post<BillingPlan>('/admin/plans', payload)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function updateAdminPlan(
  config: AdminConnectionConfig,
  planId: string,
  payload: BillingPlanPayload,
): Promise<BillingPlan> {
  try {
    const r = await apiClient(config).put<BillingPlan>(`/admin/plans/${planId}`, payload)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function deleteAdminPlan(config: AdminConnectionConfig, planId: string): Promise<void> {
  try {
    await apiClient(config).delete(`/admin/plans/${planId}`)
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function createAdminCreditPackage(
  config: AdminConnectionConfig,
  payload: CreditPackagePayload,
): Promise<CreditPackage> {
  try {
    const r = await apiClient(config).post<CreditPackage>('/admin/credit-packages', payload)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function updateAdminCreditPackage(
  config: AdminConnectionConfig,
  packageId: string,
  payload: CreditPackagePayload,
): Promise<CreditPackage> {
  try {
    const r = await apiClient(config).put<CreditPackage>(`/admin/credit-packages/${packageId}`, payload)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function listAdminRechargeOrders(
  config: AdminConnectionConfig,
  params: { status?: string; user_id?: string; limit?: number } = {},
): Promise<RechargeOrder[]> {
  try {
    const r = await apiClient(config).get<RechargeOrder[]>('/admin/recharge-orders', { params })
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function markRechargeOrderPaid(
  config: AdminConnectionConfig,
  orderId: string,
  paymentProvider = 'manual',
  paymentTradeNo = '',
): Promise<RechargeOrder> {
  try {
    const r = await apiClient(config).post<RechargeOrder>(`/admin/recharge-orders/${orderId}/mark-paid`, {
      payment_provider: paymentProvider,
      payment_trade_no: paymentTradeNo,
    })
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function cancelRechargeOrder(config: AdminConnectionConfig, orderId: string): Promise<RechargeOrder> {
  try {
    const r = await apiClient(config).post<RechargeOrder>(`/admin/recharge-orders/${orderId}/cancel`)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function getUserDashboard(config: AdminConnectionConfig): Promise<UserDashboardStats> {
  try {
    const r = await rootClient(config).get<UserDashboardStats>('/api/user/dashboard')
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

// ── Account profile + password ────────────────────────────────────────────────

export interface UserProfile {
  id: string
  username: string
  email: string | null
  display_name: string
  role: string
  status: string
  balance: string
  notes: string | null
  product_capabilities?: Record<string, boolean>
  commerce_enabled?: boolean
  created_at: number | null
  last_login_at: number | null
}

export async function getMe(config: AdminConnectionConfig): Promise<UserProfile> {
  try {
    const r = await rootClient(config).get<UserProfile>('/api/user/me')
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function changeMyPassword(
  config: AdminConnectionConfig,
  oldPassword: string,
  newPassword: string,
): Promise<void> {
  try {
    await rootClient(config).post('/api/user/me/password', {
      old_password: oldPassword,
      new_password: newPassword,
    })
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function adminResetUserPassword(
  config: AdminConnectionConfig,
  userId: string,
  newPassword: string,
): Promise<void> {
  try {
    await apiClient(config).post(`/admin/users/${userId}/reset-password`, { new_password: newPassword })
  } catch (e) { throw normalizeAxiosError(e) }
}
