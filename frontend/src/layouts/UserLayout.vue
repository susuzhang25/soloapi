<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import { BarChart3, BookOpen, CalendarClock, ChevronDown, KeyRound, LogOut, PackageCheck, ReceiptText, ScrollText, User, Zap } from 'lucide-vue-next'
import { RouterLink, RouterView, useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { computed, onMounted, ref } from 'vue'

import LanguageSwitcher from '@/components/LanguageSwitcher.vue'
import { getMe, getUserMembership, type UserMembership, type UserProfile } from '@/lib/user-api'
import { cn } from '@/lib/utils'
import { clearAuth } from '@/utils/auth'

const route = useRoute()
const router = useRouter()
const { t } = useI18n()

const userToken = useStorage('soloapi.user.token', '')
const profile = ref<UserProfile | null>(null)
const membership = ref<UserMembership | null>(null)
const profileMenuOpen = ref(false)

const connection = computed(() => ({
  baseUrl: '',
  token: userToken.value.trim(),
}))

const displayName = computed(() => profile.value?.display_name || profile.value?.username || 'User')
const avatarText = computed(() => displayName.value.trim().slice(0, 1).toUpperCase() || 'U')
const membershipLabel = computed(() => membership.value?.tier_name || 'Free')
const commerceEnabled = computed(() => profile.value?.commerce_enabled !== false)

function formatTime(ts: number | null | undefined): string {
  if (!ts) return t('user.membership.noExpiry')
  return new Date(ts * 1000).toLocaleDateString()
}

async function loadProfileSummary() {
  if (!connection.value.token) return
  try {
    const [profileData, membershipData] = await Promise.all([
      getMe(connection.value),
      getUserMembership(connection.value),
    ])
    profile.value = profileData
    membership.value = membershipData
  } catch {
    // The route guard handles expired sessions. Keep the layout quiet here.
  }
}

function handleLogout() {
  clearAuth()
  userToken.value = ''
  router.replace('/user/login')
}

function goAccount() {
  profileMenuOpen.value = false
  router.push('/user/account')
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

const navItems = computed<NavItem[]>(() => {
  const items: NavItem[] = [
    { labelKey: 'user.nav.dashboard', icon: BarChart3, to: '/user/dashboard' },
    {
      labelKey: 'user.nav.apiGroup',
      icon: KeyRound,
      children: [
        { labelKey: 'user.nav.keys', icon: KeyRound, to: '/user/keys' },
        { labelKey: 'user.nav.models', icon: BookOpen, to: '/user/models' },
        { labelKey: 'user.nav.consumption', icon: ScrollText, to: '/user/request-logs' },
      ],
    },
  ]
  if (commerceEnabled.value) {
    items.push({
      labelKey: 'user.nav.billingGroup',
      icon: PackageCheck,
      children: [
        { labelKey: 'user.nav.credits', icon: PackageCheck, to: '/user/credits' },
        { labelKey: 'user.nav.rechargeOrders', icon: ReceiptText, to: '/user/recharge-orders' },
      ],
    })
  }
  return items
})

function isActivePath(path: string) {
  return route.path === path || route.path.startsWith(`${path}/`)
}

function isItemActive(item: NavItem) {
  if (item.children?.length) return item.children.some((child) => isActivePath(child.to))
  return item.to ? isActivePath(item.to) : false
}

onMounted(loadProfileSummary)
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
          v-if="commerceEnabled"
          to="/user/credits"
          class="flex h-10 w-full items-center justify-center gap-2 rounded-lg bg-slate-950 px-3 text-[13px] font-semibold text-white shadow-sm transition-colors hover:bg-slate-800"
          :title="t('layout.recharge')"
        >
          <Zap class="size-[16px] shrink-0" />
          <span>{{ t('layout.recharge') }}</span>
        </RouterLink>
        <div class="relative mt-2">
          <button
            class="flex w-full items-center gap-2 rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-left transition-colors hover:bg-slate-50"
            @click="profileMenuOpen = !profileMenuOpen"
          >
            <div class="flex size-9 shrink-0 items-center justify-center rounded-full bg-slate-950 text-sm font-semibold text-white">
              {{ avatarText }}
            </div>
            <div class="min-w-0 flex-1">
              <div class="truncate text-[13px] font-semibold text-slate-900">{{ displayName }}</div>
              <div class="truncate text-[11px] text-slate-500">{{ membershipLabel }}</div>
            </div>
            <ChevronDown class="size-4 shrink-0 text-slate-400" />
          </button>
          <div
            v-if="profileMenuOpen"
            class="absolute bottom-[calc(100%+8px)] left-0 right-0 z-30 rounded-lg border border-slate-200 bg-white p-2 shadow-lg"
          >
            <div class="rounded-md bg-slate-50 px-3 py-2">
              <div class="text-xs font-semibold text-slate-900">{{ membershipLabel }}</div>
              <div class="mt-1 flex items-center gap-1.5 text-[11px] text-slate-500">
                <CalendarClock class="size-3.5" />
                <span>{{ t('user.membership.expiresAt') }} {{ formatTime(membership?.current_period_ends_at) }}</span>
              </div>
            </div>
            <button
              class="mt-1 flex h-9 w-full items-center gap-2 rounded-md px-2.5 text-[13px] text-slate-600 transition-colors hover:bg-slate-50 hover:text-slate-900"
              @click="goAccount"
            >
              <User class="size-4" />
              <span>{{ t('user.nav.account') }}</span>
            </button>
            <button
              class="flex h-9 w-full items-center gap-2 rounded-md px-2.5 text-[13px] text-slate-600 transition-colors hover:bg-slate-50 hover:text-slate-900"
              @click="handleLogout"
            >
              <LogOut class="size-4" />
              <span>{{ t('layout.logout') }}</span>
            </button>
            <div class="mt-1 border-t border-slate-100 pt-2">
              <LanguageSwitcher compact />
            </div>
          </div>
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
