import { createRouter, createWebHistory } from 'vue-router'

import AdminLayout from '@/layouts/AdminLayout.vue'
import UserLayout from '@/layouts/UserLayout.vue'
import AccountView from '@/views/AccountView.vue'
import LoginView from '@/views/LoginView.vue'
import ProviderManagementView from '@/views/ProviderManagementView.vue'
import ModelPricingView from '@/views/ModelPricingView.vue'
import RequestLogView from '@/views/RequestLogView.vue'
import UserManagementView from '@/views/UserManagementView.vue'
import UserKeyManagementView from '@/views/UserKeyManagementView.vue'
import UserModelListView from '@/views/UserModelListView.vue'
import UserRequestLogView from '@/views/UserRequestLogView.vue'
import UserDashboardView from '@/views/UserDashboardView.vue'
import UserCreditsView from '@/views/UserCreditsView.vue'
import SettingsView from '@/views/SettingsView.vue'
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
        { path: '/admin/providers', name: 'providers', component: ProviderManagementView },
        { path: '/admin/users', name: 'users', component: UserManagementView },
        { path: '/admin/business', name: 'business', component: BusinessManagementView },
        { path: '/admin/request-logs', name: 'request-logs', component: RequestLogView },
        { path: '/admin/model-pricing', name: 'model-pricing', component: ModelPricingView },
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
