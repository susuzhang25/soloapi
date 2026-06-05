import { apiClient, normalizeAxiosError, type AdminConnectionConfig } from './http'

export type { AdminConnectionConfig }

export interface BackupStatus {
  running: boolean
  auto_enabled: boolean
  frequency: string
  last_backup_at: number | null
  next_backup_at: number | null
  r2: BackupR2Settings | null
  target: BackupTargetSettings | null
}

export interface BackupTargetSettings {
  target: 'local' | 'r2' | 'server'
  cloudflare_integration_id: string
  server_integration_id: string
  server_directory: string
  server_last_upload_path: string
  server_last_upload_at: number | null
  server_last_error: string
}

export interface BackupPlan {
  id: string
  name: string
  enabled: boolean
  target: 'local' | 'r2' | 'server'
  mode: 'auto' | 'manual'
  frequency: 'manual' | 'daily' | 'weekly' | 'monthly'
  cloudflare_integration_id: string
  server_integration_id: string
  server_directory: string
  r2_account_id: string
  r2_bucket: string
  r2_access_key_id: string
  r2_secret_access_key: string
  r2_endpoint_url: string
  r2_prefix: string
  r2_token_id: string
  r2_token_name: string
  retention_count: number
  last_run_at: number | null
  last_success_at: number | null
  next_run_at: number | null
  last_upload_key: string
  last_error: string
  created_at: number | null
  updated_at: number | null
}

export interface BackupR2Settings {
  enabled: boolean
  account_id: string
  bucket: string
  access_key_id: string
  secret_access_key: string
  endpoint_url: string
  prefix: string
  last_upload_key: string
  last_upload_at: number | null
  last_error: string
}

export interface BackupRecord {
  id: string | null
  plan_id: string
  filename: string
  size_bytes: number
  created_at: number | null
  reason: string
  target: string
  remote_uploaded: boolean
  remote_key: string
  remote_error: string
}

export interface BackupCreated {
  filename: string
  size_bytes: number
  created_at: number
  reason: string
  remote_uploaded: boolean
  remote_key: string | null
  remote_error: string | null
}

export interface BackupRestoreResult {
  filename: string
  restored_at: number
  safety_backup: BackupCreated | null
}

export async function getBackupStatus(config: AdminConnectionConfig): Promise<BackupStatus> {
  try {
    const r = await apiClient(config).get<BackupStatus>('/admin/backup/status')
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function createBackupNow(config: AdminConnectionConfig): Promise<BackupCreated> {
  try {
    const r = await apiClient(config).post<BackupCreated>('/admin/backup/now')
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function setBackupFrequency(config: AdminConnectionConfig, frequency: string): Promise<{ frequency: string }> {
  try {
    const r = await apiClient(config).put<{ frequency: string }>('/admin/backup/frequency', null, { params: { frequency } })
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function listBackups(config: AdminConnectionConfig): Promise<BackupRecord[]> {
  try {
    const r = await apiClient(config).get<BackupRecord[]>('/admin/backup/list')
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function listBackupPlans(config: AdminConnectionConfig): Promise<BackupPlan[]> {
  try {
    const r = await apiClient(config).get<BackupPlan[]>('/admin/backup/plans')
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function createBackupPlan(
  config: AdminConnectionConfig,
  data: Partial<BackupPlan>,
): Promise<BackupPlan> {
  try {
    const r = await apiClient(config).post<BackupPlan>('/admin/backup/plans', data)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function updateBackupPlan(
  config: AdminConnectionConfig,
  id: string,
  data: Partial<BackupPlan>,
): Promise<BackupPlan> {
  try {
    const r = await apiClient(config).put<BackupPlan>(`/admin/backup/plans/${encodeURIComponent(id)}`, data)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function deleteBackupPlan(config: AdminConnectionConfig, id: string): Promise<void> {
  try {
    await apiClient(config).delete(`/admin/backup/plans/${encodeURIComponent(id)}`)
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function runBackupPlan(config: AdminConnectionConfig, id: string): Promise<BackupCreated> {
  try {
    const r = await apiClient(config, { timeout: 300_000 }).post<BackupCreated>(
      `/admin/backup/plans/${encodeURIComponent(id)}/run`,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function testBackupPlan(
  config: AdminConnectionConfig,
  id: string,
): Promise<{ success: boolean; message: string; key: string }> {
  try {
    const r = await apiClient(config, { timeout: 180_000 }).post<{ success: boolean; message: string; key: string }>(
      `/admin/backup/plans/${encodeURIComponent(id)}/test`,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function listBackupPlanRecords(
  config: AdminConnectionConfig,
  id: string,
): Promise<BackupRecord[]> {
  try {
    const r = await apiClient(config).get<BackupRecord[]>(`/admin/backup/plans/${encodeURIComponent(id)}/records`)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function deleteBackup(config: AdminConnectionConfig, filename: string): Promise<void> {
  try {
    await apiClient(config).delete(`/admin/backup/${encodeURIComponent(filename)}`)
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function deleteBackupRecord(config: AdminConnectionConfig, id: string): Promise<void> {
  try {
    await apiClient(config).delete(`/admin/backup/records/${encodeURIComponent(id)}`)
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function restoreBackup(config: AdminConnectionConfig, filename: string): Promise<BackupRestoreResult> {
  try {
    const r = await apiClient(config, { timeout: 300_000 }).post<BackupRestoreResult>(`/admin/backup/${encodeURIComponent(filename)}/restore`)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function uploadDatabaseBackup(config: AdminConnectionConfig, file: File): Promise<BackupCreated> {
  try {
    const r = await apiClient(config, { timeout: 300_000 }).post<BackupCreated>(
      '/admin/backup/upload',
      await file.arrayBuffer(),
      {
        params: { filename: file.name },
        headers: { 'Content-Type': 'application/octet-stream' },
      },
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function downloadCurrentDatabase(config: AdminConnectionConfig): Promise<Blob> {
  try {
    const r = await apiClient(config).get<Blob>('/admin/backup/database/download', { responseType: 'blob' })
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function downloadBackup(config: AdminConnectionConfig, filename: string): Promise<Blob> {
  try {
    const r = await apiClient(config).get<Blob>(`/admin/backup/${encodeURIComponent(filename)}/download`, { responseType: 'blob' })
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function downloadBackupRecord(config: AdminConnectionConfig, id: string): Promise<Blob> {
  try {
    const r = await apiClient(config).get<Blob>(
      `/admin/backup/records/${encodeURIComponent(id)}/download`,
      { responseType: 'blob' },
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}


// ── Gateway Settings ─────────────────────────────────────────────────────────

export interface GatewaySettings {
  thinking_mode: string
  provider_selection_mode: string
  provider_cache_enabled: boolean
  provider_cache_ttl: number
  max_provider_attempts: number
  max_key_attempts_per_provider: number
  failover_enabled: boolean
  failover_max_attempts: number
  request_timeout: number
  stream_timeout: number
  upstream_connect_timeout: number
  cb_failure_threshold: number
  cb_recovery_timeout: number
  cooldown_auth_error: number
  cooldown_rate_limit: number
  cooldown_server_error: number
  cooldown_quota_exhausted: number
  cooldown_timeout: number
  prompt_caching_enabled: boolean
  max_tokens_cap: number
  default_max_tokens: number
  log_level: string
  request_trace_enabled: boolean
  log_request_body: boolean
  cdn_enabled: boolean
  cdn_provider: 'cloudflare' | 'edgeone'
  cdn_origin_host: string
  cdn_primary_domain: string
  cdn_wildcard_domain: string
  updated_at: string
}

export async function updateBackupR2Settings(
  config: AdminConnectionConfig,
  data: Partial<BackupR2Settings>,
): Promise<BackupR2Settings> {
  try {
    const r = await apiClient(config).put<BackupR2Settings>('/admin/backup/r2', data)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function restoreBackupRecord(config: AdminConnectionConfig, id: string): Promise<BackupRestoreResult> {
  try {
    const r = await apiClient(config, { timeout: 300_000 }).post<BackupRestoreResult>(
      `/admin/backup/records/${encodeURIComponent(id)}/restore`,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function updateBackupTargetSettings(
  config: AdminConnectionConfig,
  data: Partial<BackupTargetSettings>,
): Promise<BackupTargetSettings> {
  try {
    const r = await apiClient(config).put<BackupTargetSettings>('/admin/backup/target', data)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function testBackupR2Settings(
  config: AdminConnectionConfig,
): Promise<{ success: boolean; message: string; key: string }> {
  try {
    const r = await apiClient(config, { timeout: 120_000 }).post<{ success: boolean; message: string; key: string }>(
      '/admin/backup/r2/test',
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function testBackupServerSettings(
  config: AdminConnectionConfig,
): Promise<{ success: boolean; message: string; key: string }> {
  try {
    const r = await apiClient(config, { timeout: 120_000 }).post<{ success: boolean; message: string; key: string }>(
      '/admin/backup/server/test',
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function getGatewaySettings(config: AdminConnectionConfig): Promise<GatewaySettings> {
  try {
    const r = await apiClient(config).get<GatewaySettings>('/admin/gateway-settings')
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export interface PaymentSettings {
  mbd_enabled: boolean
  mbd_app_id: string
  mbd_app_key: string
  paddle_enabled: boolean
  paddle_api_key: string
  paddle_client_token: string
  paddle_webhook_secret: string
  paddle_sandbox: boolean
  stripe_enabled: boolean
  stripe_secret_key: string
  stripe_webhook_secret: string
  stripe_price_currency: string
  alipay_enabled: boolean
  alipay_app_id: string
  alipay_private_key: string
  alipay_public_key: string
  alipay_gateway_url: string
  wechat_pay_enabled: boolean
  wechat_pay_app_id: string
  wechat_pay_mch_id: string
  wechat_pay_api_v3_key: string
  wechat_pay_cert_serial_no: string
  wechat_pay_private_key: string
  wechat_pay_platform_public_key: string
  wechat_pay_platform_public_key_id: string
  updated_at: string
}

export async function getPaymentSettings(config: AdminConnectionConfig): Promise<PaymentSettings> {
  try {
    const r = await apiClient(config).get<PaymentSettings>('/admin/payment-settings')
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function updatePaymentSettings(
  config: AdminConnectionConfig,
  data: Partial<PaymentSettings>,
): Promise<PaymentSettings> {
  try {
    const r = await apiClient(config).put<PaymentSettings>('/admin/payment-settings', data)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export interface LoginSettings {
  email_login_enabled: boolean
  email_registration_enabled: boolean
  email_code_login_enabled: boolean
  resend_enabled: boolean
  resend_api_key: string
  resend_from_email: string
  resend_from_name: string
  google_login_enabled: boolean
  google_client_ids: string
  google_client_secret: string
  github_login_enabled: boolean
  github_client_id: string
  github_client_secret: string
  google_redirect_uri: string
  github_redirect_uri: string
  updated_at: string
}

export async function getLoginSettings(config: AdminConnectionConfig): Promise<LoginSettings> {
  try {
    const r = await apiClient(config).get<LoginSettings>('/admin/login-settings')
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function updateLoginSettings(
  config: AdminConnectionConfig,
  data: Partial<LoginSettings>,
): Promise<LoginSettings> {
  try {
    const r = await apiClient(config).put<LoginSettings>('/admin/login-settings', data)
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function testLoginEmailSettings(
  config: AdminConnectionConfig,
  recipient: string,
): Promise<{ detail: string }> {
  try {
    const r = await apiClient(config).post<{ detail: string }>('/admin/login-settings/test-email', { recipient })
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function updateGatewaySettings(
  config: AdminConnectionConfig,
  data: Partial<GatewaySettings>,
): Promise<{ detail: string; fields_updated: string[] }> {
  try {
    const r = await apiClient(config).put<{ detail: string; fields_updated: string[] }>(
      '/admin/gateway-settings',
      data,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}
