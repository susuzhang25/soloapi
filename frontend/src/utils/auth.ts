/**
 * 认证工具函数
 * 提供 JWT token 解析、验证和角色检查功能
 */

interface TokenPayload {
  user_id: string
  username: string
  role: string
  exp: number
  iat?: number
}

/**
 * 解析 JWT token（不验证签名，仅解析payload）
 */
function parseJWT(token: string): TokenPayload | null {
  try {
    if (/^[a-f0-9]{64}$/i.test(token)) {
      const isAdminToken = localStorage.getItem('soloapi.admin.token') === token
      return {
        user_id: '',
        username: '',
        role: isAdminToken ? 'admin' : 'user',
        exp: Math.floor(Date.now() / 1000) + 7 * 24 * 3600,
      }
    }

    // JWT 格式: header.payload.signature
    const parts = token.split('.')
    if (parts.length !== 3) {
      console.warn('Invalid JWT format')
      return null
    }

    // Base64 解码 payload
    const payload = parts[1]
    const decoded = atob(payload.replace(/-/g, '+').replace(/_/g, '/'))
    return JSON.parse(decoded) as TokenPayload
  } catch (error) {
    console.error('Failed to parse JWT:', error)
    return null
  }
}

/**
 * 验证 token 是否有效（检查过期时间）
 */
export function validateToken(token: string): TokenPayload | null {
  if (!token || token.trim() === '') {
    return null
  }

  const payload = parseJWT(token)
  if (!payload) {
    return null
  }

  // 检查过期时间
  const now = Math.floor(Date.now() / 1000)
  if (payload.exp && payload.exp < now) {
    console.warn('Token expired', {
      exp: payload.exp,
      now: now,
      diff: now - payload.exp,
    })
    return null
  }

  return payload
}

/**
 * 检查用户是否具有指定角色
 */
export function hasRole(token: string, requiredRole: string): boolean {
  const payload = validateToken(token)
  if (!payload) {
    return false
  }

  // 角色层级: admin > user
  const roleHierarchy: Record<string, number> = {
    admin: 2,
    user: 1,
  }

  const userLevel = roleHierarchy[payload.role] || 0
  const requiredLevel = roleHierarchy[requiredRole] || 0

  return userLevel >= requiredLevel
}

/**
 * 获取当前用户信息
 */
export function getCurrentUser(token: string): TokenPayload | null {
  return validateToken(token)
}

/**
 * 检查 token 是否即将过期（15分钟内）
 */
export function isTokenExpiringSoon(token: string): boolean {
  const payload = parseJWT(token)
  if (!payload || !payload.exp) {
    return false
  }

  const now = Math.floor(Date.now() / 1000)
  const timeUntilExpiry = payload.exp - now
  
  // 15分钟 = 900秒
  return timeUntilExpiry > 0 && timeUntilExpiry < 900
}

/**
 * 清除认证信息
 */
export function clearAuth(): void {
  localStorage.removeItem('soloapi.admin.token')
  localStorage.removeItem('soloapi.user.token')
}

/**
 * 获取 token（根据路径判断是管理员还是用户）
 */
export function getToken(path?: string): string | null {
  const isAdminPath = path?.startsWith('/admin')
  const tokenKey = isAdminPath ? 'soloapi.admin.token' : 'soloapi.user.token'
  return localStorage.getItem(tokenKey)
}

/**
 * 设置 token
 */
export function setToken(token: string, isAdmin: boolean = true): void {
  const tokenKey = isAdmin ? 'soloapi.admin.token' : 'soloapi.user.token'
  localStorage.setItem(tokenKey, token)
}
