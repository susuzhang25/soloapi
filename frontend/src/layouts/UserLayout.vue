<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import { BookOpen, KeyRound, LogOut, ScrollText, User, Wallet, Zap } from 'lucide-vue-next'
import { RouterLink, RouterView, useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'

import LanguageSwitcher from '@/components/LanguageSwitcher.vue'
import { cn } from '@/lib/utils'

const route = useRoute()
const router = useRouter()
const { t } = useI18n()

const adminToken = useStorage('soloapi.admin.token', '')

function handleLogout() {
  adminToken.value = ''
  router.replace('/user/login')
}

const navItems = [
  { labelKey: 'user.nav.keys', icon: KeyRound, to: '/user/keys' },
  { labelKey: 'user.nav.models', icon: BookOpen, to: '/user/models' },
  { labelKey: 'user.nav.consumption', icon: ScrollText, to: '/user/request-logs' },
  { labelKey: 'user.nav.credits', icon: Wallet, to: '/user/credits' },
  { labelKey: 'user.nav.account', icon: User, to: '/user/account' },
]
</script>

<template>
  <div class="flex min-h-screen bg-slate-50">
    <!-- Sidebar -->
    <aside class="fixed inset-y-0 left-0 z-20 flex w-[220px] flex-col border-r border-slate-200 bg-white">
      <!-- Logo -->
      <div class="flex h-14 items-center gap-2.5 px-5">
        <div class="flex size-7 items-center justify-center rounded-lg bg-gradient-to-br from-violet-500 to-cyan-400">
          <Zap class="size-3.5 text-white" />
        </div>
        <span class="text-sm font-bold tracking-tight text-slate-900">SoloAPI</span>
        <span class="ml-auto rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-500">USER</span>
      </div>

      <!-- Nav -->
      <nav class="flex-1 space-y-0.5 px-3 pt-4">
        <RouterLink
          v-for="item in navItems"
          :key="item.labelKey"
          :to="item.to"
          :class="cn(
            'flex items-center gap-2.5 rounded-lg px-3 py-2 text-[13px] transition-all',
            route.path === item.to
              ? 'bg-slate-100 text-slate-900 font-medium'
              : 'text-slate-500 hover:bg-slate-50 hover:text-slate-700'
          )"
        >
          <component :is="item.icon" class="size-[18px] shrink-0" />
          <span>{{ t(item.labelKey) }}</span>
        </RouterLink>
      </nav>

      <!-- Bottom -->
      <div class="space-y-1 border-t border-slate-200 px-3 py-3">
        <LanguageSwitcher />
        <button
          class="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-[13px] text-slate-400 transition-colors hover:bg-slate-50 hover:text-slate-600"
          @click="handleLogout"
        >
          <LogOut class="size-[18px] shrink-0" />
          <span>{{ t('layout.logout') }}</span>
        </button>
      </div>
    </aside>

    <!-- Main -->
    <main class="ml-[220px] min-h-screen flex-1">
      <div class="px-6 py-6 lg:px-8 lg:py-8">
        <RouterView />
      </div>
    </main>
  </div>
</template>
