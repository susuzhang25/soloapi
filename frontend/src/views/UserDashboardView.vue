<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import {
  Activity,
  ArrowRight,
  BookOpen,
  CheckCircle2,
  Clock3,
  KeyRound,
  LoaderCircle,
  RefreshCw,
  Sparkles,
  Wallet,
} from 'lucide-vue-next'
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'

import { Button } from '@/components/ui/button'
import { getMe, getUserDashboard, getUserMembership, listMyRequestQuotas, type UserDashboardStats, type UserMembership, type UserProfile, type UserRequestQuota } from '@/lib/user-api'

const userToken = useStorage('soloapi.user.token', '')
const { t } = useI18n()
const router = useRouter()

const stats = ref<UserDashboardStats | null>(null)
const quotas = ref<UserRequestQuota[]>([])
const membership = ref<UserMembership | null>(null)
const profile = ref<UserProfile | null>(null)
const isLoading = ref(false)

const connection = computed(() => ({
  baseUrl: '',
  token: userToken.value.trim(),
}))

async function fetchDashboard() {
  isLoading.value = true
  try {
    const [dashboardData, quotaData, profileData] = await Promise.all([
      getUserDashboard(connection.value),
      listMyRequestQuotas(connection.value),
      getMe(connection.value),
    ])
    membership.value = await getUserMembership(connection.value)
    stats.value = dashboardData
    quotas.value = quotaData
    profile.value = profileData
  } catch {
    // ignore
  } finally {
    isLoading.value = false
  }
}

function formatCredits(credits: number): string {
  if (credits >= 10000) return `${(credits / 1000).toFixed(1)}K`
  if (credits >= 100) return credits.toFixed(2)
  if (credits >= 1) return credits.toFixed(3)
  return credits.toFixed(4)
}

function formatTokens(v: number): string {
  if (v >= 1_000_000) return `${(v / 1_000_000).toFixed(1)}M`
  if (v >= 1000) return `${(v / 1000).toFixed(1)}K`
  return v.toLocaleString()
}

function formatNumber(v: number): string {
  return v.toLocaleString()
}

function formatTime(ts: number | null): string {
  if (!ts) return t('user.credits.noExpiry')
  return new Date(ts * 1000).toLocaleString()
}

function successRate(): number {
  if (!stats.value?.today.requests) return 100
  return Math.round((stats.value.today.success / stats.value.today.requests) * 100)
}

function quotaUsedPercent(q: UserRequestQuota): number {
  if (q.total_count <= 0) return 0
  return Math.round((q.used_count / q.total_count) * 100)
}

function quotaRemainingPercent(q: UserRequestQuota): number {
  if (q.total_count <= 0) return 0
  return Math.round((q.remaining_count / q.total_count) * 100)
}

function quotaColor(q: UserRequestQuota): string {
  const remaining = q.remaining_count / q.total_count
  if (remaining > 0.5) return 'bg-emerald-500'
  if (remaining > 0.2) return 'bg-amber-500'
  return 'bg-rose-500'
}

function quotaStatusKey(status: string): string {
  const map: Record<string, string> = {
    active: 'user.credits.active',
    expired: 'user.credits.expired',
    depleted: 'user.credits.depleted',
    disabled: 'user.credits.disabled',
    upcoming: 'user.credits.upcoming',
  }
  return map[status] || status
}

function membershipProgress(): number {
  const total = Number(membership.value?.period_credits || 0)
  if (total <= 0) return 0
  return Math.min(100, Math.round((Number(membership.value?.period_spent_credits || 0) / total) * 100))
}

function membershipTier(): string {
  return membership.value?.tier_name || 'Free'
}

function quotaPackageName(q: UserRequestQuota): string {
  // notes format: "Recharge order ORDER_NO: PACKAGE_NAME"
  if (!q.notes) return ''
  const colonIdx = q.notes.indexOf(': ')
  if (colonIdx === -1) return ''
  return q.notes.slice(colonIdx + 2).trim()
}

function scopeDisplayName(scope: string): string {
  if (scope === '*' || scope === '') return t('user.dashboard.allModels')
  return scope
}

function quotaExpiryValue(q: UserRequestQuota): number {
  return q.expires_at ?? Number.MAX_SAFE_INTEGER
}

const activeQuotas = computed(() => (
  quotas.value
    .filter(q => q.status === 'active')
    .sort((a, b) => quotaExpiryValue(a) - quotaExpiryValue(b))
))
const nextQuota = computed(() => activeQuotas.value[0] || null)
const commerceEnabled = computed(() => profile.value?.commerce_enabled !== false)

onMounted(fetchDashboard)
</script>

<template>
  <div class="space-y-6">
    <div class="flex flex-wrap items-center justify-between gap-4">
      <div>
        <h1 class="text-xl font-semibold tracking-tight text-slate-900">{{ t('user.dashboard.title') }}</h1>
        <p class="mt-0.5 text-sm text-slate-500">{{ t('user.dashboard.description') }}</p>
      </div>
      <Button variant="outline" size="sm" class="border-slate-200 bg-white text-slate-600 hover:bg-slate-50 hover:text-slate-800" @click="fetchDashboard" :disabled="isLoading">
        <RefreshCw class="mr-2 size-3.5" />
        {{ t('common.refresh') }}
      </Button>
    </div>

    <div v-if="isLoading && !stats" class="flex items-center justify-center py-20">
      <LoaderCircle class="size-6 animate-spin text-slate-300" />
    </div>

    <template v-if="stats">
      <section class="grid gap-4 xl:grid-cols-[minmax(0,1.35fr)_minmax(320px,0.65fr)]">
        <div class="rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
          <div class="flex flex-wrap items-start justify-between gap-4">
            <div>
              <div class="flex items-center gap-2 text-sm font-medium text-slate-500">
                <Wallet class="size-4 text-emerald-600" />
                {{ t('user.dashboard.overviewTitle') }}
              </div>
              <div class="mt-3 text-4xl font-semibold tracking-tight text-slate-950">{{ formatCredits(Number(stats.balance)) }}</div>
              <div class="mt-1 text-sm text-slate-500">{{ t('user.dashboard.balance') }}</div>
            </div>
            <Button v-if="commerceEnabled" size="sm" class="bg-slate-950 text-white hover:bg-slate-800" @click="router.push('/user/credits')">
              {{ t('user.credits.buyNow') }}
              <ArrowRight class="ml-2 size-4" />
            </Button>
          </div>

          <div class="mt-6 grid gap-3 sm:grid-cols-3">
            <div class="rounded-lg border border-slate-100 bg-slate-50 px-4 py-3">
              <div class="text-xs text-slate-500">{{ t('user.dashboard.todaySpend') }}</div>
              <div class="mt-1 text-lg font-semibold text-rose-600">{{ formatCredits(stats.today.charged_credits) }}</div>
            </div>
            <div class="rounded-lg border border-slate-100 bg-slate-50 px-4 py-3">
              <div class="text-xs text-slate-500">{{ t('user.dashboard.totalSpend') }}</div>
              <div class="mt-1 text-lg font-semibold text-slate-900">{{ formatCredits(stats.total.charged_credits) }}</div>
            </div>
            <div class="rounded-lg border border-slate-100 bg-slate-50 px-4 py-3">
              <div class="text-xs text-slate-500">{{ t('user.dashboard.activeKeys') }}</div>
              <div class="mt-1 text-lg font-semibold text-slate-900">{{ formatNumber(stats.active_api_keys) }}</div>
            </div>
          </div>
        </div>

        <div class="rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
          <div class="flex items-center gap-2 text-sm font-medium text-slate-500">
            <Activity class="size-4 text-blue-600" />
            {{ t('user.dashboard.usageToday') }}
          </div>
          <div class="mt-4 grid grid-cols-2 gap-3">
            <div>
              <div class="text-2xl font-semibold text-slate-950">{{ formatNumber(stats.today.requests) }}</div>
              <div class="text-xs text-slate-500">{{ t('user.dashboard.todayRequests') }}</div>
            </div>
            <div>
              <div class="text-2xl font-semibold text-slate-950">{{ successRate() }}%</div>
              <div class="text-xs text-slate-500">{{ t('user.dashboard.successRate') }}</div>
            </div>
          </div>
          <div class="mt-4 rounded-lg border border-slate-100 bg-slate-50 px-3 py-2">
            <div class="flex items-center justify-between text-xs text-slate-500">
              <span>{{ t('user.dashboard.requestSuccess') }}</span>
              <span>{{ stats.today.success }} / {{ stats.today.errors }}</span>
            </div>
            <div class="mt-2 h-2 overflow-hidden rounded-full bg-slate-200">
              <div class="h-full rounded-full bg-emerald-500" :style="{ width: `${successRate()}%` }" />
            </div>
          </div>
          <div class="mt-4 text-xs leading-5 text-slate-500">
            {{ t('common.input') }} {{ formatTokens(stats.today.input_tokens) }} · {{ t('common.output') }} {{ formatTokens(stats.today.output_tokens) }}
          </div>
        </div>
      </section>

      <section class="rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
        <div class="flex flex-wrap items-start justify-between gap-4">
          <div>
            <div class="flex items-center gap-2 text-sm font-medium text-slate-500">
              <Sparkles class="size-4 text-amber-500" />
              {{ t('user.membership.title') }}
            </div>
            <div class="mt-3 text-2xl font-semibold text-slate-950">{{ membershipTier() }}</div>
            <div class="mt-1 text-sm text-slate-500">
              {{ t('user.membership.expiresAt') }} {{ formatTime(membership?.current_period_ends_at || null) }}
            </div>
          </div>
          <Button v-if="commerceEnabled" size="sm" variant="outline" @click="router.push('/user/credits')">
            {{ t('user.membership.manage') }}
            <ArrowRight class="ml-2 size-3.5" />
          </Button>
        </div>
        <div class="mt-5 grid gap-3 sm:grid-cols-3">
          <div class="rounded-lg border border-slate-100 bg-slate-50 px-4 py-3">
            <div class="text-xs text-slate-500">{{ t('user.membership.periodCredits') }}</div>
            <div class="mt-1 text-lg font-semibold text-slate-900">{{ formatCredits(Number(membership?.period_credits || 0)) }}</div>
          </div>
          <div class="rounded-lg border border-slate-100 bg-slate-50 px-4 py-3">
            <div class="text-xs text-slate-500">{{ t('user.membership.periodSpent') }}</div>
            <div class="mt-1 text-lg font-semibold text-rose-600">{{ formatCredits(Number(membership?.period_spent_credits || 0)) }}</div>
          </div>
          <div class="rounded-lg border border-slate-100 bg-slate-50 px-4 py-3">
            <div class="text-xs text-slate-500">{{ t('user.membership.periodRemaining') }}</div>
            <div class="mt-1 text-lg font-semibold text-emerald-600">{{ formatCredits(Number(membership?.period_remaining_credits || 0)) }}</div>
          </div>
        </div>
        <div class="mt-4 h-2 overflow-hidden rounded-full bg-slate-100">
          <div class="h-full rounded-full bg-slate-950" :style="{ width: `${membershipProgress()}%` }" />
        </div>
      </section>

      <section class="rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
        <div class="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 class="flex items-center gap-2 text-sm font-semibold text-slate-900">
              <Clock3 class="size-4 text-slate-500" />
              {{ t('user.dashboard.quotaQueue') }}
            </h2>
            <p class="mt-1 max-w-2xl text-xs leading-5 text-slate-500">{{ t('user.dashboard.quotaQueueDescription') }}</p>
          </div>
          <Button v-if="commerceEnabled" variant="outline" size="sm" @click="router.push('/user/credits')">
            {{ t('user.dashboard.viewBilling') }}
            <ArrowRight class="ml-2 size-3.5" />
          </Button>
        </div>

        <div v-if="nextQuota" class="mt-4 rounded-lg border border-emerald-100 bg-emerald-50 px-4 py-3">
          <div class="flex flex-wrap items-center justify-between gap-3">
            <div class="min-w-0">
              <div class="flex items-center gap-2 text-sm font-medium text-emerald-800">
                <CheckCircle2 class="size-4" />
                {{ t('user.dashboard.nextQuota') }}
              </div>
              <div class="mt-1 truncate text-sm text-emerald-700">
                {{ quotaPackageName(nextQuota) || scopeDisplayName(nextQuota.model_scope) }}
              </div>
            </div>
            <div class="text-right text-xs text-emerald-700">
              <div>{{ scopeDisplayName(nextQuota.model_scope) }}</div>
              <div class="mt-0.5">{{ t('user.credits.expiresAt') }}: {{ formatTime(nextQuota.expires_at) }}</div>
            </div>
          </div>
        </div>

        <div v-if="activeQuotas.length > 0" class="mt-4 divide-y divide-slate-100">
          <div
            v-for="q in activeQuotas"
            :key="q.id"
            class="grid gap-3 py-3 md:grid-cols-[minmax(0,1fr)_170px_140px]"
          >
            <div class="min-w-0">
              <div class="flex flex-wrap items-center gap-2">
                <span class="truncate text-sm font-medium text-slate-800">{{ quotaPackageName(q) || scopeDisplayName(q.model_scope) }}</span>
                <span class="rounded bg-slate-100 px-2 py-0.5 text-[11px] text-slate-500">{{ scopeDisplayName(q.model_scope) }}</span>
              </div>
              <div class="mt-2 h-2 overflow-hidden rounded-full bg-slate-100">
                <div
                  :class="['h-full rounded-full transition-all', quotaColor(q)]"
                  :style="{ width: `${quotaUsedPercent(q)}%` }"
                />
              </div>
              <div class="mt-1 text-[11px] text-slate-400">
                {{ t(quotaStatusKey(q.status)) }} · {{ t('user.credits.usedCount') }} {{ q.used_count }} / {{ q.total_count }}
              </div>
            </div>
            <div class="text-sm text-slate-600">
              <div class="text-xs text-slate-400">{{ t('user.credits.remainingCount') }}</div>
              <div class="mt-1 font-semibold text-slate-900">{{ q.remaining_count }} <span class="text-xs font-normal text-slate-400">({{ quotaRemainingPercent(q) }}%)</span></div>
            </div>
            <div class="text-sm text-slate-600">
              <div class="text-xs text-slate-400">{{ t('user.credits.expiresAt') }}</div>
              <div class="mt-1 text-xs leading-5 text-slate-600">{{ formatTime(q.expires_at) }}</div>
            </div>
          </div>
        </div>

        <p v-else class="mt-4 text-sm text-slate-400">{{ t('user.dashboard.noQuotas') }}</p>
      </section>

      <section>
        <h2 class="mb-3 text-sm font-medium text-slate-900">{{ t('user.dashboard.quickLinks') }}</h2>
        <div class="grid gap-3 md:grid-cols-3">
          <button class="group flex items-center gap-3 rounded-lg border border-slate-200 bg-white px-4 py-3 text-[13px] text-slate-600 transition-colors hover:bg-slate-50 hover:text-slate-900" @click="router.push('/user/keys')">
            <KeyRound class="size-4" />
            <span>{{ t('user.nav.keys') }}</span>
            <ArrowRight class="ml-auto size-3.5 transition-transform group-hover:translate-x-0.5" />
          </button>
          <button class="group flex items-center gap-3 rounded-lg border border-slate-200 bg-white px-4 py-3 text-[13px] text-slate-600 transition-colors hover:bg-slate-50 hover:text-slate-900" @click="router.push('/user/models')">
            <BookOpen class="size-4" />
            <span>{{ t('user.nav.models') }}</span>
            <ArrowRight class="ml-auto size-3.5 transition-transform group-hover:translate-x-0.5" />
          </button>
          <button v-if="commerceEnabled" class="group flex items-center gap-3 rounded-lg border border-slate-200 bg-white px-4 py-3 text-[13px] text-slate-600 transition-colors hover:bg-slate-50 hover:text-slate-900" @click="router.push('/user/credits')">
            <Wallet class="size-4" />
            <span>{{ t('user.nav.credits') }}</span>
            <ArrowRight class="ml-auto size-3.5 transition-transform group-hover:translate-x-0.5" />
          </button>
        </div>
      </section>
    </template>
  </div>
</template>
