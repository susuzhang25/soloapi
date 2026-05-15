<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import { BarChart3, Boxes, Clock, DatabaseZap, DollarSign, LogOut, Settings2, Users } from 'lucide-vue-next'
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
  router.replace('/admin/login')
}

const navItems = [
  { labelKey: 'layout.nav.providers', icon: Boxes, to: '/admin/providers', disabled: false },
  { labelKey: 'layout.nav.users', icon: Users, to: '/admin/users', disabled: false },
  { labelKey: 'layout.nav.requestLogs', icon: Clock, to: '/admin/request-logs', disabled: false },
  { labelKey: 'layout.nav.modelPricing', icon: DollarSign, to: '/admin/model-pricing', disabled: false },
  { labelKey: 'layout.nav.dashboard', icon: BarChart3, to: '/admin/dashboard', disabled: false },
  { labelKey: 'layout.nav.settings', icon: Settings2, to: '/admin/settings', disabled: false },
]
</script>

<template>
  <div class="flex min-h-screen">
    <aside class="fixed inset-y-0 left-0 z-20 flex w-56 flex-col border-r border-sidebar-border bg-sidebar text-sidebar-foreground">
      <div class="flex h-14 items-center gap-2.5 border-b border-sidebar-border px-4">
        <div class="flex size-7 items-center justify-center rounded-lg bg-sidebar-primary text-sidebar-primary-foreground">
          <DatabaseZap class="size-4" />
        </div>
        <span class="text-sm font-semibold tracking-tight">SoloAPI</span>
      </div>

      <nav class="flex-1 space-y-0.5 p-2 pt-3">
        <template v-for="item in navItems" :key="item.labelKey">
          <span
            v-if="item.disabled"
            :class="cn(
              'flex items-center gap-2.5 rounded-md px-3 py-2 text-sm text-sidebar-foreground/35',
              'cursor-not-allowed'
            )"
          >
            <component :is="item.icon" class="size-4 shrink-0" />
            <span>{{ t(item.labelKey) }}</span>
          </span>

          <RouterLink
            v-else
            :to="item.to ?? '/admin/providers'"
            :class="cn(
              'flex items-center gap-2.5 rounded-md px-3 py-2 text-[15px] transition-colors',
              route.path === item.to
                ? 'bg-sidebar-primary/15 text-sidebar-primary font-medium'
                : 'text-sidebar-foreground/55 hover:bg-white/5 hover:text-sidebar-foreground/90'
            )"
          >
            <component :is="item.icon" class="size-4 shrink-0" />
            <span>{{ t(item.labelKey) }}</span>
          </RouterLink>
        </template>
      </nav>

      <div class="space-y-2 border-t border-sidebar-border p-2">
        <LanguageSwitcher />
        <button
          class="flex w-full items-center gap-2.5 rounded-md px-3 py-2 text-[15px] text-sidebar-foreground/40 transition-colors hover:bg-white/5 hover:text-sidebar-foreground/70"
          @click="handleLogout"
        >
          <LogOut class="size-4 shrink-0" />
          <span>{{ t('layout.logout') }}</span>
        </button>
      </div>
    </aside>

    <main class="ml-56 min-h-screen flex-1 p-6 lg:p-8">
      <RouterView />
    </main>
  </div>
</template>
