<template>
  <div class="flex min-h-screen items-center justify-center bg-gray-50 px-4 py-12 sm:px-6 lg:px-8">
    <div class="w-full max-w-md space-y-8 text-center">
      <div>
        <h1 class="text-9xl font-bold text-gray-900">403</h1>
        <h2 class="mt-6 text-3xl font-bold tracking-tight text-gray-900">
          {{ $t('forbidden.title') }}
        </h2>
        <p class="mt-2 text-sm text-gray-600">
          {{ $t('forbidden.message') }}
        </p>
      </div>
      
      <div class="mt-8 space-y-4">
        <button
          @click="goBack"
          class="inline-flex w-full justify-center rounded-md bg-indigo-600 px-4 py-2 text-sm font-semibold text-white shadow-sm hover:bg-indigo-500 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-600"
        >
          {{ $t('forbidden.goBack') }}
        </button>
        
        <button
          @click="goHome"
          class="inline-flex w-full justify-center rounded-md bg-white px-4 py-2 text-sm font-semibold text-gray-900 shadow-sm ring-1 ring-inset ring-gray-300 hover:bg-gray-50"
        >
          {{ $t('forbidden.goHome') }}
        </button>
      </div>
      
      <div class="mt-6">
        <p class="text-xs text-gray-500">
          {{ $t('forbidden.help') }}
        </p>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { useRouter } from 'vue-router'
import { getCurrentUser, getToken } from '@/utils/auth'

const router = useRouter()

function goBack() {
  router.back()
}

function goHome() {
  // 根据用户角色跳转到对应的首页
  const token = getToken(window.location.pathname)
  const user = token ? getCurrentUser(token) : null
  
  if (user?.role === 'admin') {
    router.push('/admin/dashboard')
  } else {
    router.push('/user/dashboard')
  }
}
</script>

<style scoped>
/* 可以添加自定义样式 */
</style>
