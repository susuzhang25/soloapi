import { createRouter, createWebHistory } from 'vue-router'

import AdminLayout from '@/layouts/AdminLayout.vue'
import UserLayout from '@/layouts/UserLayout.vue'
import AccountView from '@/views/AccountView.vue'
import LoginView from '@/views/LoginView.vue'
import ProviderManagementView from '@/views/ProviderManagementView.vue'
import ProductDetailView from '@/views/ProductDetailView.vue'
import ProductManagementView from '@/views/ProductManagementView.vue'
import ModelPricingView from '@/views/ModelPricingView.vue'
import VirtualModelRouterView from '@/views/VirtualModelRouterView.vue'
import RequestLogView from '@/views/RequestLogView.vue'
import UserManagementView from '@/views/UserManagementView.vue'
import UserKeyManagementView from '@/views/UserKeyManagementView.vue'
import UserModelListView from '@/views/UserModelListView.vue'
import UserRequestLogView from '@/views/UserRequestLogView.vue'
import UserDashboardView from '@/views/UserDashboardView.vue'
import UserCreditsView from '@/views/UserCreditsView.vue'
import SettingsView from '@/views/SettingsView.vue'
import GatewaySettingsView from '@/views/GatewaySettingsView.vue'
import AdminDashboardView from '@/views/AdminDashboardView.vue'
import AgentManagementView from '@/views/AgentManagementView.vue'
import BusinessManagementView from '@/views/BusinessManagementView.vue'
import DatabaseManagementView from '@/views/DatabaseManagementView.vue'
import DeploymentManagementView from '@/views/DeploymentManagementView.vue'
import ForbiddenView from '@/views/ForbiddenView.vue'
import SiteManagementView from '@/views/SiteManagementView.vue'
import { validateToken, hasRole, clearAuth, getToken } from '@/utils/auth'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/login',
      name: 'oauth-login',
      component: LoginView,
    },
    {
      path: '/admin/login',
      name: 'login',
      component: LoginView,
    },
    {
      path: '/user/login',
      name: 'user-login',
      component: LoginView,
    },
    {
      path: '/403',
      name: 'forbidden',
      component: ForbiddenView,
    },
    {
      path: '/admin',
      component: AdminLayout,
      children: [
        { path: '', redirect: '/admin/dashboard' },
        { path: '/admin/dashboard', name: 'dashboard', component: AdminDashboardView },
        { path: '/admin/model-gateway', redirect: '/admin/model-gateway/providers' },
        { path: '/admin/model-gateway/providers', name: 'model-gateway-providers', component: ProviderManagementView },
        { path: '/admin/model-gateway/request-logs', name: 'model-gateway-request-logs', component: RequestLogView },
        { path: '/admin/model-gateway/pricing', name: 'model-gateway-pricing', component: ModelPricingView },
        { path: '/admin/model-gateway/router', name: 'model-gateway-router', component: VirtualModelRouterView },
        { path: '/admin/model-gateway/settings', name: 'model-gateway-settings', component: GatewaySettingsView },
        { path: '/admin/providers', redirect: '/admin/model-gateway/providers' },
        { path: '/admin/request-logs', redirect: '/admin/model-gateway/request-logs' },
        { path: '/admin/model-pricing', redirect: '/admin/model-gateway/pricing' },
        { path: '/admin/model-router', redirect: '/admin/model-gateway/router' },
        { path: '/admin/products', name: 'products', component: ProductManagementView },
        { path: '/admin/products/:id', name: 'product-detail', component: ProductDetailView },
        { path: '/admin/agents', name: 'agents', component: AgentManagementView },
        { path: '/admin/platform-ops', redirect: '/admin/platform-ops/deployments' },
        { path: '/admin/platform-ops/sites', name: 'sites', component: SiteManagementView },
        { path: '/admin/platform-ops/deployments', name: 'deployments', component: DeploymentManagementView },
        { path: '/admin/platform-ops/databases', name: 'databases', component: DatabaseManagementView },
        { path: '/admin/sites', redirect: '/admin/platform-ops/sites' },
        { path: '/admin/deployments', redirect: '/admin/platform-ops/deployments' },
        { path: '/admin/databases', redirect: '/admin/platform-ops/databases' },
        { path: '/admin/users', name: 'users', component: UserManagementView },
        { path: '/admin/operations', redirect: '/admin/operations/dashboard' },
        { path: '/admin/operations/dashboard', name: 'operations-dashboard', component: BusinessManagementView },
        { path: '/admin/operations/packages', name: 'operations-packages', component: BusinessManagementView },
        { path: '/admin/operations/orders', name: 'operations-orders', component: BusinessManagementView },
        { path: '/admin/operations/ledger', name: 'operations-ledger', component: BusinessManagementView },
        { path: '/admin/business', redirect: '/admin/operations/dashboard' },
        { path: '/admin/settings', name: 'settings', component: SettingsView },
        { path: '/admin/account', name: 'admin-account', component: AccountView },
      ],
    },
    {
      path: '/user',
      component: UserLayout,
      children: [
        { path: '', redirect: '/user/dashboard' },
        { path: '/user/dashboard', name: 'user-dashboard', component: UserDashboardView },
        { path: '/user/keys', name: 'user-keys', component: UserKeyManagementView },
        { path: '/user/models', name: 'user-models', component: UserModelListView },
        { path: '/user/request-logs', name: 'user-logs', component: UserRequestLogView },
        { path: '/user/credits', name: 'user-credits', component: UserCreditsView },
        { path: '/user/recharge-orders', name: 'user-recharge-orders', component: UserCreditsView },
        { path: '/user/account', name: 'user-account', component: AccountView },
      ],
    },
    {
      path: '/',
      redirect: '/admin/login',
    },
  ],
})

router.beforeEach((to) => {
  // 获取 token（根据路径判断是管理员还是用户）
  const token = getToken(to.path)
  
  // 登录页面逻辑
  if (to.path === '/login' || to.path === '/admin/login' || to.path === '/user/login') {
    if (token) {
      // 验证 token 有效性
      const payload = validateToken(token)
      if (payload && !to.query.code) {
        // Token 有效，重定向到对应的仪表板
        const redirectPath = payload.role === 'admin' ? '/admin/dashboard' : '/user/dashboard'
        return { path: redirectPath }
      } else {
        // Token 无效，清除并允许访问登录页
        if (!payload) {
          clearAuth()
        }
      }
    }
    return true
  }

  // 需要认证的页面
  if (!token) {
    // 未登录，重定向到登录页
    const loginPath = to.path.startsWith('/admin') ? '/admin/login' : '/user/login'
    return { path: loginPath, query: { redirect: to.fullPath } }
  }

  // 验证 token 有效性
  const payload = validateToken(token)
  if (!payload) {
    // Token 无效（过期或格式错误），清除并重定向到登录页
    clearAuth()
    const loginPath = to.path.startsWith('/admin') ? '/admin/login' : '/user/login'
    return { path: loginPath, query: { redirect: to.fullPath } }
  }

  // 角色权限检查
  if (to.path.startsWith('/admin')) {
    // 管理员路由需要 admin 角色
    if (!hasRole(token, 'admin')) {
      console.warn('Access denied: admin role required', {
        path: to.path,
        userRole: payload.role,
      })
      // 无权限，重定向到403页面
      return { path: '/403' }
    }
  }

  // Token 有效且权限足够，允许访问
  return true
})

export default router
