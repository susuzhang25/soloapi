import { apiClient, normalizeAxiosError, type AdminConnectionConfig } from './http'

export type { AdminConnectionConfig }

export interface BackupStatus {
  running: boolean
  auto_enabled: boolean
  frequency: string
  last_backup_at: number | null
  next_backup_at: number | null
  r2: BackupR2Settings | null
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
  filename: string
  size_bytes: number
  created_at: number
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

export async function deleteBackup(config: AdminConnectionConfig, filename: string): Promise<void> {
  try {
    await apiClient(config).delete(`/admin/backup/${encodeURIComponent(filename)}`)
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
  lemonsqueezy_enabled: boolean
  lemonsqueezy_api_key: string
  lemonsqueezy_signing_secret: string
  lemonsqueezy_store_id: string
  lemonsqueezy_variant_id: string
  lemonsqueezy_test_mode: boolean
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
  google_login_enabled: boolean
  google_client_ids: string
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
