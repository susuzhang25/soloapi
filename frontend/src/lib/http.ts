/**
 * Shared axios factory for every backend call.
 *
 * The lib files used to each declare their own ``createClient``/``adminClient``
 * with slightly different baseURLs and timeouts. Consolidating here keeps
 * the frontend and backend in lockstep:
 *
 * - {@link apiClient} — talks to ``/api/...`` (admin + user endpoints).
 * - {@link rootClient} — talks to root paths (``/auth/login``, ``/health``).
 *
 * Both honour the optional ``config.baseUrl`` for cross-origin deployments
 * and accept either a raw token or a ``Bearer …`` token string.
 */
import axios, { type AxiosInstance } from 'axios'

export interface AdminConnectionConfig {
  baseUrl: string
  token: string
}

const DEFAULT_TIMEOUT = 30_000

function authHeaders(config: AdminConnectionConfig): Record<string, string> | undefined {
  const headers: Record<string, string> = {}
  if (typeof window !== 'undefined' && window.location.host) {
    headers['X-SoloAPI-Entry-Host'] = window.location.host
  }
  if (!config.token) return Object.keys(headers).length ? headers : undefined
  const value = config.token.startsWith('Bearer ') ? config.token : `Bearer ${config.token}`
  headers.Authorization = value
  return headers
}

function trimBaseUrl(value: string): string {
  return (value || '').trim().replace(/\/+$/, '')
}

/**
 * Client targeting ``/api/...`` endpoints. Accepts a custom ``baseUrl`` so an
 * admin can point the UI at a remote gateway instance from the login screen.
 */
export function apiClient(
  config: AdminConnectionConfig,
  options: { timeout?: number } = {},
): AxiosInstance {
  const base = trimBaseUrl(config.baseUrl) || '/api'
  return axios.create({
    baseURL: base === '/api' ? '/api' : `${base}/api`,
    timeout: options.timeout ?? DEFAULT_TIMEOUT,
    headers: authHeaders(config),
  })
}

/**
 * Client targeting root paths like ``/auth/*`` and ``/health``.
 */
export function rootClient(
  config: AdminConnectionConfig,
  options: { timeout?: number } = {},
): AxiosInstance {
  const base = trimBaseUrl(config.baseUrl)
  return axios.create({
    baseURL: base || undefined,
    timeout: options.timeout ?? DEFAULT_TIMEOUT,
    headers: authHeaders(config),
  })
}

export function normalizeAxiosError(error: unknown): Error {
  if (axios.isAxiosError(error)) {
    const data = error.response?.data as { detail?: string; error?: { message?: string } } | undefined
    const detail =
      (typeof data?.detail === 'string' && data.detail) ||
      data?.error?.message ||
      error.message
    return new Error(detail)
  }
  return error instanceof Error ? error : new Error('Request failed')
}
