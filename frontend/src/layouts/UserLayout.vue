<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import { BarChart3, BookOpen, KeyRound, LogOut, PackageCheck, ReceiptText, ScrollText, User, Zap } from 'lucide-vue-next'
import { RouterLink, RouterView, useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'

import LanguageSwitcher from '@/components/LanguageSwitcher.vue'
import { cn } from '@/lib/utils'
import { clearAuth } from '@/utils/auth'

const route = useRoute()
const router = useRouter()
const { t } = useI18n()

const userToken = useStorage('soloapi.user.token', '')

function handleLogout() {
  clearAuth()
  userToken.value = ''
  router.replace('/user/login')
}

type NavIcon = typeof KeyRound
interface NavChild {
  labelKey: string
  icon: NavIcon
  to: string
}
interface NavItem {
  labelKey: string
  icon: NavIcon
  to?: string
  children?: NavChild[]
  dividerBefore?: boolean
}

const navItems: NavItem[] = [
  { labelKey: 'user.nav.dashboard', icon: BarChart3, to: '/user/dashboard' },
  {
    labelKey: 'user.nav.apiGroup',
    icon: KeyRound,
    children: [
      { labelKey: 'user.nav.keys', icon: KeyRound, to: '/user/keys' },
      { labelKey: 'user.nav.models', icon: BookOpen, to: '/user/models' },
    ],
  },
  {
    labelKey: 'user.nav.billingGroup',
    icon: PackageCheck,
    children: [
      { labelKey: 'user.nav.credits', icon: PackageCheck, to: '/user/credits' },
      { labelKey: 'user.nav.rechargeOrders', icon: ReceiptText, to: '/user/recharge-orders' },
      { labelKey: 'user.nav.consumption', icon: ScrollText, to: '/user/request-logs' },
    ],
  },
  { labelKey: 'user.nav.account', icon: User, to: '/user/account', dividerBefore: true },
]

function isActivePath(path: string) {
  return route.path === path || route.path.startsWith(`${path}/`)
}

function isItemActive(item: NavItem) {
  if (item.children?.length) return item.children.some((child) => isActivePath(child.to))
  return item.to ? isActivePath(item.to) : false
}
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
        <span class="ml-auto rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-500">{{ t('layout.userLabel') }}</span>
      </div>

      <!-- Nav -->
      <nav class="flex-1 space-y-0.5 px-3 pt-4">
        <template v-for="item in navItems" :key="item.labelKey">
          <hr v-if="item.dividerBefore" class="mx-2 my-2 border-slate-200" />
          <div v-if="item.children?.length" class="space-y-0.5">
            <div
              :class="cn(
                'flex items-center gap-2.5 rounded-lg px-3 py-2 text-[13px]',
                isItemActive(item)
                  ? 'bg-slate-100 text-slate-900 font-medium'
                  : 'text-slate-500'
              )"
            >
              <component :is="item.icon" class="size-[18px] shrink-0" />
              <span>{{ t(item.labelKey) }}</span>
            </div>
            <div class="ml-5 border-l border-slate-200 pl-2">
              <RouterLink
                v-for="child in item.children"
                :key="child.labelKey"
                :to="child.to"
                :class="cn(
                  'flex items-center gap-2 rounded-lg px-3 py-1.5 text-[12px] transition-all',
                  isActivePath(child.to)
                    ? 'bg-slate-100 text-slate-900 font-medium'
                    : 'text-slate-500 hover:bg-slate-50 hover:text-slate-700'
                )"
              >
                <component :is="child.icon" class="size-3.5 shrink-0" />
                <span>{{ t(child.labelKey) }}</span>
              </RouterLink>
            </div>
          </div>
          <RouterLink
            v-else
            :to="item.to || '/user/dashboard'"
            :class="cn(
              'flex items-center gap-2.5 rounded-lg px-3 py-2 text-[13px] transition-all',
              isItemActive(item)
                ? 'bg-slate-100 text-slate-900 font-medium'
                : 'text-slate-500 hover:bg-slate-50 hover:text-slate-700'
            )"
          >
            <component :is="item.icon" class="size-[18px] shrink-0" />
            <span>{{ t(item.labelKey) }}</span>
          </RouterLink>
        </template>
      </nav>

      <!-- Bottom -->
      <div class="border-t border-slate-200 px-3 py-3">
        <RouterLink
          to="/user/credits"
          class="flex h-10 w-full items-center justify-center gap-2 rounded-lg bg-slate-950 px-3 text-[13px] font-semibold text-white shadow-sm transition-colors hover:bg-slate-800"
          :title="t('layout.recharge')"
        >
          <Zap class="size-[16px] shrink-0" />
          <span>{{ t('layout.recharge') }}</span>
        </RouterLink>
        <div class="mt-2 grid grid-cols-[1fr_auto] gap-2">
          <button
            class="flex h-9 items-center justify-center gap-2 rounded-lg border border-slate-200 bg-white px-3 text-[13px] text-slate-500 transition-colors hover:bg-slate-50 hover:text-slate-700"
            @click="handleLogout"
          >
            <LogOut class="size-[16px] shrink-0" />
            <span>{{ t('layout.logout') }}</span>
          </button>
          <LanguageSwitcher compact />
        </div>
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
