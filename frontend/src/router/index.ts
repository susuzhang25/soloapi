import { createRouter, createWebHistory } from 'vue-router'

import AdminLayout from '@/layouts/AdminLayout.vue'
import UserLayout from '@/layouts/UserLayout.vue'
import AccountView from '@/views/AccountView.vue'
import LoginView from '@/views/LoginView.vue'
import ProviderManagementView from '@/views/ProviderManagementView.vue'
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
import BusinessManagementView from '@/views/BusinessManagementView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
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
  const token = localStorage.getItem('soloapi.admin.token')
  const isAuthenticated = token && token.trim() !== ''

  if (to.path === '/admin/login' || to.path === '/user/login') {
    return isAuthenticated ? { path: '/admin/dashboard' } : true
  }

  if (!isAuthenticated) {
    return { path: '/admin/login' }
  }

  return true
})

export default router
