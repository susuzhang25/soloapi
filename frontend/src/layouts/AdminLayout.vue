<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import { BarChart3, Bot, Boxes, BriefcaseBusiness, ChevronDown, ChevronRight, Clock, CloudCog, Database, DollarSign, Globe2, LogOut, Package, ReceiptText, Route, Settings2, User, Users, WalletCards, Zap } from 'lucide-vue-next'
import { RouterLink, RouterView, useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'

import LanguageSwitcher from '@/components/LanguageSwitcher.vue'
import { cn } from '@/lib/utils'
import { clearAuth } from '@/utils/auth'

const route = useRoute()
const router = useRouter()
const { t } = useI18n()

const adminToken = useStorage('soloapi.admin.token', '')
const openNavGroups = useStorage<Record<string, boolean>>('soloapi.admin.nav.openGroups', {})

function handleLogout() {
  clearAuth()
  adminToken.value = ''
  router.replace('/admin/login')
}

type NavIcon = typeof Boxes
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
  { labelKey: 'layout.nav.dashboard', icon: BarChart3, to: '/admin/dashboard' },
  {
    labelKey: 'layout.nav.modelGateway',
    icon: Route,
    children: [
      { labelKey: 'layout.nav.providers', icon: Boxes, to: '/admin/model-gateway/providers' },
      { labelKey: 'layout.nav.requestLogs', icon: Clock, to: '/admin/model-gateway/request-logs' },
      { labelKey: 'layout.nav.modelPricing', icon: DollarSign, to: '/admin/model-gateway/pricing' },
      { labelKey: 'layout.nav.modelRouter', icon: Route, to: '/admin/model-gateway/router' },
      { labelKey: 'layout.nav.gatewaySettings', icon: Settings2, to: '/admin/model-gateway/settings' },
    ],
  },
  { labelKey: 'layout.nav.products', icon: Package, to: '/admin/products' },
  { labelKey: 'layout.nav.agents', icon: Bot, to: '/admin/agents' },
  {
    labelKey: 'layout.nav.platformOps',
    icon: CloudCog,
    children: [
      { labelKey: 'layout.nav.sites', icon: Globe2, to: '/admin/platform-ops/sites' },
      { labelKey: 'layout.nav.deployments', icon: CloudCog, to: '/admin/platform-ops/deployments' },
      { labelKey: 'layout.nav.databases', icon: Database, to: '/admin/platform-ops/databases' },
    ],
  },
  { labelKey: 'layout.nav.users', icon: Users, to: '/admin/users' },
  {
    labelKey: 'layout.nav.operations',
    icon: BriefcaseBusiness,
    children: [
      { labelKey: 'layout.nav.businessDashboard', icon: BarChart3, to: '/admin/operations/dashboard' },
      { labelKey: 'layout.nav.packageManagement', icon: WalletCards, to: '/admin/operations/packages' },
      { labelKey: 'layout.nav.orderManagement', icon: ReceiptText, to: '/admin/operations/orders' },
      { labelKey: 'layout.nav.businessLedger', icon: DollarSign, to: '/admin/operations/ledger' },
    ],
  },
  { labelKey: 'layout.nav.settings', icon: Settings2, to: '/admin/settings', dividerBefore: true },
  { labelKey: 'layout.nav.account', icon: User, to: '/admin/account' },
]

function isActivePath(path: string) {
  return route.path === path || route.path.startsWith(`${path}/`)
}

function isItemActive(item: NavItem) {
  if (item.children?.length) return item.children.some((child) => isActivePath(child.to))
  return item.to ? isActivePath(item.to) : false
}

function isGroupOpen(item: NavItem) {
  return isItemActive(item) || openNavGroups.value[item.labelKey] === true
}

function toggleNavGroup(item: NavItem) {
  openNavGroups.value = {
    ...openNavGroups.value,
    [item.labelKey]: !isGroupOpen(item),
  }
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
        <span class="ml-auto rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-500">{{ t('layout.adminLabel') }}</span>
      </div>

      <!-- Nav -->
      <nav class="flex-1 space-y-0.5 px-3 pt-4">
        <template v-for="item in navItems" :key="item.labelKey">
          <hr v-if="item.dividerBefore" class="mx-2 my-2 border-slate-200" />
          <div v-if="item.children?.length" class="space-y-0.5">
            <button
              type="button"
              :class="cn(
                'flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-[13px] transition-all',
                isItemActive(item)
                  ? 'bg-slate-100 text-slate-900 font-medium'
                  : 'text-slate-500 hover:bg-slate-50 hover:text-slate-700'
              )"
              @click="toggleNavGroup(item)"
            >
              <component :is="item.icon" class="size-[18px] shrink-0" />
              <span class="min-w-0 flex-1 truncate">{{ t(item.labelKey) }}</span>
              <ChevronDown v-if="isGroupOpen(item)" class="size-3.5 shrink-0" />
              <ChevronRight v-else class="size-3.5 shrink-0" />
            </button>
            <div v-if="isGroupOpen(item)" class="ml-5 border-l border-slate-200 pl-2">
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
            :to="item.to || '/admin/dashboard'"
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
