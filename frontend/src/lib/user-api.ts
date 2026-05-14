import axios from 'axios'

export type UserRole = 'user' | 'admin'
export type UserStatus = 'active' | 'disabled'

export interface UserRecord {
  id: string
  username: string
  display_name: string
  email?: string | null
  role: UserRole
  status: UserStatus
  balance: string
  notes?: string | null
  created_at?: number
  updated_at?: number
  last_login_at?: number | null
}

export interface UserFormValues {
  username: string
  display_name: string
  email: string
  role: UserRole
  notes: string
}

export interface AdminConnectionConfig {
  baseUrl: string
  token: string
}

function createClient(config: AdminConnectionConfig) {
  return axios.create({
    baseURL: '/api',
    timeout: 10000,
    headers: config.token
      ? {
          Authorization: config.token.startsWith('Bearer ')
            ? config.token
            : `Bearer ${config.token}`,
        }
      : undefined,
  })
}

interface TransactionRecord {
  id: number | string
  type: string
  amount: string
  balance_before: string
  balance_after: string
  description?: string | null
  created_at: number
}

function normalizeAxiosError(error: unknown): Error {
  if (axios.isAxiosError(error)) {
    const detail =
      (typeof error.response?.data?.detail === 'string' && error.response.data.detail) ||
      error.response?.data?.error?.message ||
      error.message
    return new Error(detail)
  }
  return error instanceof Error ? error : new Error('请求失败')
}

export async function listUsers(config: AdminConnectionConfig) {
  try {
    const response = await createClient(config).get<UserRecord[]>('/admin/users')
    return response.data
  } catch (error) {
    throw normalizeAxiosError(error)
  }
}

export async function getUser(config: AdminConnectionConfig, userId: string) {
  try {
    const response = await createClient(config).get<UserRecord>(`/admin/users/${userId}`)
    return response.data
  } catch (error) {
    throw normalizeAxiosError(error)
  }
}

export async function createUser(config: AdminConnectionConfig, values: UserFormValues) {
  try {
    const response = await createClient(config).post('/admin/users', {
      ...values,
      email: values.email || null,
      notes: values.notes || null,
    })
    return response.data
  } catch (error) {
    throw normalizeAxiosError(error)
  }
}

export async function updateUser(
  config: AdminConnectionConfig,
  userId: string,
  values: Partial<Pick<UserRecord, 'display_name' | 'email' | 'role' | 'status' | 'notes'>>,
) {
  try {
    const response = await createClient(config).put(`/admin/users/${userId}`, null, { params: values })
    return response.data
  } catch (error) {
    throw normalizeAxiosError(error)
  }
}

export async function deleteUser(config: AdminConnectionConfig, userId: string) {
  try {
    await createClient(config).delete(`/admin/users/${userId}`)
  } catch (error) {
    throw normalizeAxiosError(error)
  }
}

export async function adjustBalance(
  config: AdminConnectionConfig,
  userId: string,
  amount: string,
  description?: string,
) {
  try {
    const response = await createClient(config).post(
      `/admin/users/${userId}/balance`,
      { amount, description },
    )
    return response.data
  } catch (error) {
    throw normalizeAxiosError(error)
  }
}

export async function getUserTransactions(config: AdminConnectionConfig, userId: string) {
  try {
    const response = await createClient(config).get<TransactionRecord[]>(
      `/admin/users/${userId}/transactions`,
    )
    return response.data
  } catch (error) {
    throw normalizeAxiosError(error)
  }
}
