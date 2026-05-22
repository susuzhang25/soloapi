import { apiClient, normalizeAxiosError, type AdminConnectionConfig } from './http'

export type { AdminConnectionConfig }

export interface BackupStatus {
  running: boolean
  frequency: string
  last_backup_at: number | null
  next_backup_at: number | null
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
