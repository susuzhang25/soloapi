import { createRouter, createWebHistory } from 'vue-router'

import AdminLayout from '@/layouts/AdminLayout.vue'
import LoginView from '@/views/LoginView.vue'
import ProviderManagementView from '@/views/ProviderManagementView.vue'
import ModelPricingView from '@/views/ModelPricingView.vue'
import RequestLogView from '@/views/RequestLogView.vue'
import UserManagementView from '@/views/UserManagementView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/admin/login',
      name: 'login',
      component: LoginView,
    },
    {
      path: '/admin',
      component: AdminLayout,
      children: [
        {
          path: '',
          redirect: '/admin/providers',
        },
        {
          path: '/admin/providers',
          name: 'providers',
          component: ProviderManagementView,
        },
        {
          path: '/admin/users',
          name: 'users',
          component: UserManagementView,
        },
        {
          path: '/admin/request-logs',
          name: 'request-logs',
          component: RequestLogView,
        },
        {
          path: '/admin/model-pricing',
          name: 'model-pricing',
          component: ModelPricingView,
        },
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

  if (to.path === '/admin/login') {
    return isAuthenticated ? { path: '/admin/providers' } : true
  }

  if (!isAuthenticated) {
    return { path: '/admin/login' }
  }

  return true
})

export default router
