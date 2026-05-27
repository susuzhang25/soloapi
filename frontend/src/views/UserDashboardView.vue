<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import {
  ArrowRight,
  BarChart3,
  BookOpen,
  KeyRound,
  LoaderCircle,
  RefreshCw,
  Wallet,
} from 'lucide-vue-next'
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'

import { Button } from '@/components/ui/button'
import { getUserDashboard, listMyRequestQuotas, type UserDashboardStats, type UserRequestQuota } from '@/lib/user-api'

const adminBaseUrl = useStorage('soloapi.admin.base-url', '')
const adminToken = useStorage('soloapi.admin.token', '')
const { t } = useI18n()
const router = useRouter()

const stats = ref<UserDashboardStats | null>(null)
const quotas = ref<UserRequestQuota[]>([])
const isLoading = ref(false)

const connection = computed(() => ({
  baseUrl: adminBaseUrl.value.trim(),
  token: adminToken.value.trim(),
}))

async function fetchDashboard() {
  isLoading.value = true
  try {
    const [dashboardData, quotaData] = await Promise.all([
      getUserDashboard(connection.value),
      listMyRequestQuotas(connection.value),
    ])
    stats.value = dashboardData
    quotas.value = quotaData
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

function quotaPercent(q: UserRequestQuota): number {
  if (q.total_count <= 0) return 100
  return Math.round((q.used_count / q.total_count) * 100)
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

const activeQuotas = computed(() => quotas.value.filter(q => q.status === 'active'))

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
      <!-- Stats Cards -->
      <div class="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div class="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div class="flex items-center gap-3">
            <div class="rounded-lg bg-emerald-100 p-2"><Wallet class="size-4 text-emerald-600" /></div>
            <div>
              <p class="text-xs text-slate-500">{{ t('user.dashboard.balance') }}</p>
              <p class="text-xl font-bold text-emerald-600">{{ formatCredits(Number(stats.balance)) }}</p>
            </div>
          </div>
        </div>

        <div class="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div class="flex items-center gap-3">
            <div class="rounded-lg bg-violet-100 p-2"><KeyRound class="size-4 text-violet-600" /></div>
            <div>
              <p class="text-xs text-slate-500">{{ t('user.dashboard.activeKeys') }}</p>
              <p class="text-xl font-bold text-slate-900">{{ formatNumber(stats.active_api_keys) }}</p>
            </div>
          </div>
        </div>

        <div class="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div class="flex items-center gap-3">
            <div class="rounded-lg bg-blue-100 p-2"><BarChart3 class="size-4 text-blue-600" /></div>
            <div>
              <p class="text-xs text-slate-500">{{ t('user.dashboard.todayRequests') }}</p>
              <p class="text-xl font-bold text-slate-900">{{ formatNumber(stats.today.requests) }}</p>
            </div>
          </div>
          <p class="mt-2 text-[11px]">
            <span class="text-emerald-600">{{ stats.today.success }}</span>
            <span class="text-slate-300"> / </span>
            <span :class="stats.today.errors > 0 ? 'text-rose-600' : 'text-slate-400'">{{ stats.today.errors }}</span>
          </p>
        </div>

        <div class="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div class="flex items-center gap-3">
            <div class="rounded-lg bg-indigo-100 p-2"><BarChart3 class="size-4 text-indigo-600" /></div>
            <div>
              <p class="text-xs text-slate-500">{{ t('user.dashboard.todayTokens') }}</p>
              <p class="text-xl font-bold text-slate-900">{{ formatTokens(stats.today.input_tokens + stats.today.output_tokens) }}</p>
            </div>
          </div>
          <p class="mt-2 text-[11px] text-slate-400">
            {{ t('common.input') }}: {{ formatTokens(stats.today.input_tokens) }} / {{ t('common.output') }}: {{ formatTokens(stats.today.output_tokens) }}
          </p>
        </div>
      </div>

      <!-- Request Quotas -->
      <div class="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <h2 class="text-sm font-medium text-slate-900">{{ t('user.dashboard.myQuotas') }}</h2>

        <div v-if="activeQuotas.length > 0" class="mt-4 space-y-3">
          <div
            v-for="q in activeQuotas"
            :key="q.id"
            class="flex items-center gap-3 rounded-lg border border-slate-100 px-3 py-2.5"
          >
            <div class="min-w-0 flex-1">
              <div class="flex items-center justify-between text-[13px]">
                <div class="flex items-center gap-2">
                  <span v-if="quotaPackageName(q)" class="font-medium text-slate-700">{{ quotaPackageName(q) }}</span>
                  <span v-else class="font-medium text-slate-700">{{ scopeDisplayName(q.model_scope) }}</span>
                  <span class="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-500">{{ scopeDisplayName(q.model_scope) }}</span>
                </div>
                <span class="text-slate-400">{{ q.used_count }} / {{ q.total_count }}</span>
              </div>
              <div class="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
                <div
                  :class="['h-full rounded-full transition-all', quotaColor(q)]"
                  :style="{ width: `${quotaPercent(q)}%` }"
                />
              </div>
              <div class="mt-1 flex items-center justify-between text-[11px]">
                <span :class="q.status === 'depleted' ? 'text-rose-500' : 'text-slate-400'">{{ t(quotaStatusKey(q.status)) }}</span>
                <span class="text-slate-400">{{ t('user.credits.remainingCount') }}: {{ q.remaining_count }}</span>
              </div>
            </div>
          </div>
        </div>

        <p v-else class="mt-3 text-sm text-slate-400">{{ t('user.dashboard.noQuotas') }}</p>
      </div>

      <!-- Quick Links -->
      <div>
        <h2 class="mb-3 text-sm font-medium text-slate-900">{{ t('user.dashboard.quickLinks') }}</h2>
        <div class="grid grid-cols-2 gap-3 lg:grid-cols-3">
          <button class="group flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-3 text-[13px] text-slate-600 transition-colors hover:bg-slate-50 hover:text-slate-800" @click="router.push('/user/keys')">
            <KeyRound class="size-4" />
            <span>{{ t('user.nav.keys') }}</span>
            <ArrowRight class="ml-auto size-3.5 transition-transform group-hover:translate-x-0.5" />
          </button>
          <button class="group flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-3 text-[13px] text-slate-600 transition-colors hover:bg-slate-50 hover:text-slate-800" @click="router.push('/user/models')">
            <BookOpen class="size-4" />
            <span>{{ t('user.nav.models') }}</span>
            <ArrowRight class="ml-auto size-3.5 transition-transform group-hover:translate-x-0.5" />
          </button>
          <button class="group flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-3 text-[13px] text-slate-600 transition-colors hover:bg-slate-50 hover:text-slate-800" @click="router.push('/user/credits')">
            <Wallet class="size-4" />
            <span>{{ t('user.nav.credits') }}</span>
            <ArrowRight class="ml-auto size-3.5 transition-transform group-hover:translate-x-0.5" />
          </button>
        </div>
      </div>
    </template>
  </div>
</template>
