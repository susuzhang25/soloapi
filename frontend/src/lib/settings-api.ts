import axios from 'axios'

export interface AdminConnectionConfig {
  baseUrl: string
  token: string
}

function client(config: AdminConnectionConfig) {
  const baseUrl = (config.baseUrl || '').trim().replace(/\/+$/, '') || '/api'
  return axios.create({
    baseURL: baseUrl,
    timeout: 30000,
    headers: config.token
      ? { Authorization: config.token.startsWith('Bearer ') ? config.token : `Bearer ${config.token}` }
      : undefined,
  })
}

function normalizeError(error: unknown): Error {
  if (axios.isAxiosError(error)) {
    const detail =
      (typeof error.response?.data?.detail === 'string' && error.response.data.detail) ||
      error.message
    return new Error(detail)
  }
  return error instanceof Error ? error : new Error('Request failed')
}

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
    const r = await client(config).get<BackupStatus>('/admin/backup/status')
    return r.data
  } catch (e) { throw normalizeError(e) }
}

export async function createBackupNow(config: AdminConnectionConfig): Promise<BackupCreated> {
  try {
    const r = await client(config).post<BackupCreated>('/admin/backup/now')
    return r.data
  } catch (e) { throw normalizeError(e) }
}

export async function setBackupFrequency(config: AdminConnectionConfig, frequency: string): Promise<{ frequency: string }> {
  try {
    const r = await client(config).put<{ frequency: string }>('/admin/backup/frequency', null, { params: { frequency } })
    return r.data
  } catch (e) { throw normalizeError(e) }
}

export async function listBackups(config: AdminConnectionConfig): Promise<BackupRecord[]> {
  try {
    const r = await client(config).get<BackupRecord[]>('/admin/backup/list')
    return r.data
  } catch (e) { throw normalizeError(e) }
}

export async function deleteBackup(config: AdminConnectionConfig, filename: string): Promise<void> {
  try {
    await client(config).delete(`/admin/backup/${encodeURIComponent(filename)}`)
  } catch (e) { throw normalizeError(e) }
}

export async function restoreBackup(config: AdminConnectionConfig, filename: string): Promise<BackupRestoreResult> {
  try {
    const r = await client(config).post<BackupRestoreResult>(`/admin/backup/${encodeURIComponent(filename)}/restore`)
    return r.data
  } catch (e) { throw normalizeError(e) }
}

export async function uploadDatabaseBackup(config: AdminConnectionConfig, file: File): Promise<BackupCreated> {
  try {
    const r = await client(config).post<BackupCreated>(
      '/admin/backup/upload',
      await file.arrayBuffer(),
      {
        params: { filename: file.name },
        headers: { 'Content-Type': 'application/octet-stream' },
      },
    )
    return r.data
  } catch (e) { throw normalizeError(e) }
}

export async function downloadCurrentDatabase(config: AdminConnectionConfig): Promise<Blob> {
  try {
    const r = await client(config).get<Blob>('/admin/backup/database/download', { responseType: 'blob' })
    return r.data
  } catch (e) { throw normalizeError(e) }
}

export async function downloadBackup(config: AdminConnectionConfig, filename: string): Promise<Blob> {
  try {
    const r = await client(config).get<Blob>(`/admin/backup/${encodeURIComponent(filename)}/download`, { responseType: 'blob' })
    return r.data
  } catch (e) { throw normalizeError(e) }
}
