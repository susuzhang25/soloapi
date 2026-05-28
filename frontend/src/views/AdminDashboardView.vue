<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import {
  ArrowRight,
  BarChart3,
  Box,
  Boxes,
  CircleDollarSign,
  KeyRound,
  LoaderCircle,
  RefreshCw,
  Users,
} from 'lucide-vue-next'
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'

import { Button } from '@/components/ui/button'
import { getAdminDashboard, type AdminDashboardStats } from '@/lib/dashboard-api'

const adminBaseUrl = useStorage('soloapi.admin.base-url', '')
const adminToken = useStorage('soloapi.admin.token', '')
const { t, locale } = useI18n()
const router = useRouter()

const stats = ref<AdminDashboardStats | null>(null)
const isLoading = ref(false)

const connection = computed(() => ({
  baseUrl: adminBaseUrl.value.trim(),
  token: adminToken.value.trim(),
}))

async function fetchDashboard() {
  isLoading.value = true
  try {
    stats.value = await getAdminDashboard(connection.value)
  } catch {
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

function formatUsd(v: number): string {
  return new Intl.NumberFormat(locale.value, {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: 2,
    maximumFractionDigits: 4,
  }).format(v || 0)
}

function formatPercent(v: number): string {
  return `${(v || 0).toFixed(1)}%`
}

function formatTokens(v: number): string {
  if (v >= 1_000_000) return `${(v / 1_000_000).toFixed(1)}M`
  if (v >= 1000) return `${(v / 1000).toFixed(1)}K`
  return v.toLocaleString()
}

function formatNumber(v: number): string {
  return v.toLocaleString()
}

onMounted(fetchDashboard)
</script>

<template>
  <div class="space-y-6">
    <div class="flex flex-wrap items-center justify-between gap-4">
      <div>
        <h1 class="text-xl font-semibold tracking-tight text-slate-900">{{ t('dashboard.adminTitle') }}</h1>
        <p class="mt-0.5 text-sm text-slate-500">{{ t('dashboard.adminDescription') }}</p>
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
      <!-- Row 1: Core stats -->
      <div class="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div class="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div class="flex items-center gap-3">
            <div class="rounded-lg bg-blue-100 p-2"><Users class="size-4 text-blue-600" /></div>
            <div>
              <p class="text-xs text-slate-500">{{ t('dashboard.totalUsers') }}</p>
              <p class="text-xl font-bold text-slate-900">{{ formatNumber(stats.total_users) }}</p>
            </div>
          </div>
          <p class="mt-2 text-[11px] text-slate-400">{{ stats.admin_users }} {{ t('dashboard.admins') }}</p>
        </div>

        <div class="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div class="flex items-center gap-3">
            <div class="rounded-lg bg-violet-100 p-2"><KeyRound class="size-4 text-violet-600" /></div>
            <div>
              <p class="text-xs text-slate-500">{{ t('dashboard.activeKeys') }}</p>
              <p class="text-xl font-bold text-slate-900">{{ formatNumber(stats.active_api_keys) }}</p>
            </div>
          </div>
        </div>

        <div class="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div class="flex items-center gap-3">
            <div class="rounded-lg bg-amber-100 p-2"><Boxes class="size-4 text-amber-600" /></div>
            <div>
              <p class="text-xs text-slate-500">{{ t('dashboard.activeProviders') }}</p>
              <p class="text-xl font-bold text-slate-900">{{ formatNumber(stats.active_providers) }}</p>
            </div>
          </div>
        </div>

        <div class="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div class="flex items-center gap-3">
            <div class="rounded-lg bg-emerald-100 p-2"><CircleDollarSign class="size-4 text-emerald-600" /></div>
            <div>
              <p class="text-xs text-slate-500">{{ t('dashboard.totalBalance') }}</p>
              <p class="text-xl font-bold text-emerald-600">{{ stats.total_balance.toFixed(2) }} <span class="text-xs font-normal">{{ t('common.credits') }}</span></p>
            </div>
          </div>
        </div>
      </div>

      <!-- Row 2: Today stats -->
      <div class="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div class="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div class="flex items-center gap-3">
            <div class="rounded-lg bg-green-100 p-2"><BarChart3 class="size-4 text-green-600" /></div>
            <div>
              <p class="text-xs text-slate-500">{{ t('dashboard.todayRequests') }}</p>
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
            <div class="rounded-lg bg-rose-100 p-2"><CircleDollarSign class="size-4 text-rose-600" /></div>
            <div>
              <p class="text-xs text-slate-500">{{ t('dashboard.todayCost') }} USD</p>
              <p class="text-xl font-bold text-rose-600">{{ formatUsd(stats.today.cost_usd) }}</p>
            </div>
          </div>
          <p class="mt-2 text-[11px] text-slate-400">{{ t('common.total') }}: {{ formatUsd(stats.total.cost_usd) }}</p>
        </div>

        <div class="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div class="flex items-center gap-3">
            <div class="rounded-lg bg-indigo-100 p-2"><Box class="size-4 text-indigo-600" /></div>
            <div>
              <p class="text-xs text-slate-500">{{ t('dashboard.todayTokens') }}</p>
              <p class="text-xl font-bold text-slate-900">{{ formatTokens(stats.today.input_tokens + stats.today.output_tokens) }}</p>
            </div>
          </div>
          <p class="mt-2 text-[11px] text-slate-400">{{ t('common.input') }}: {{ formatTokens(stats.today.input_tokens) }} / {{ t('common.output') }}: {{ formatTokens(stats.today.output_tokens) }}</p>
        </div>

        <div class="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div class="flex items-center gap-3">
            <div class="rounded-lg bg-cyan-100 p-2"><BarChart3 class="size-4 text-cyan-600" /></div>
            <div>
              <p class="text-xs text-slate-500">{{ t('dashboard.totalRequests') }}</p>
              <p class="text-xl font-bold text-slate-900">{{ formatNumber(stats.total.requests) }}</p>
            </div>
          </div>
          <p class="mt-2 text-[11px] text-slate-400">{{ t('dashboard.avgLatency') }}: {{ stats.total.avg_latency_ms.toFixed(0) }}ms</p>
        </div>
      </div>

      <!-- Row 3: Business stats -->
      <div class="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <div class="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <p class="text-xs text-slate-500">{{ t('dashboard.todayCredits') }}</p>
          <p class="mt-2 text-xl font-bold text-slate-900">{{ formatCredits(stats.today.charged_credits) }}</p>
          <p class="mt-2 text-[11px] text-slate-400">{{ t('common.total') }}: {{ formatCredits(stats.total.charged_credits) }}</p>
        </div>

        <div class="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <p class="text-xs text-slate-500">{{ t('dashboard.todayRevenue') }}</p>
          <p class="mt-2 text-xl font-bold text-emerald-600">{{ formatUsd(stats.today.revenue_usd) }}</p>
          <p class="mt-2 text-[11px] text-slate-400">{{ t('common.total') }}: {{ formatUsd(stats.total.revenue_usd) }}</p>
        </div>

        <div class="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <p class="text-xs text-slate-500">{{ t('dashboard.todayProfit') }}</p>
          <p :class="['mt-2 text-xl font-bold', stats.today.gross_profit_usd >= 0 ? 'text-emerald-600' : 'text-rose-600']">
            {{ formatUsd(stats.today.gross_profit_usd) }}
          </p>
          <p class="mt-2 text-[11px] text-slate-400">{{ t('common.total') }}: {{ formatUsd(stats.total.gross_profit_usd) }}</p>
        </div>

        <div class="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <p class="text-xs text-slate-500">{{ t('dashboard.grossMargin') }}</p>
          <p :class="['mt-2 text-xl font-bold', stats.today.gross_margin >= 0 ? 'text-emerald-600' : 'text-rose-600']">
            {{ formatPercent(stats.today.gross_margin) }}
          </p>
          <p class="mt-2 text-[11px] text-slate-400">{{ t('common.total') }}: {{ formatPercent(stats.total.gross_margin) }}</p>
        </div>
      </div>

      <!-- Quick Nav -->
      <div class="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <button class="group flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-3 text-[13px] text-slate-600 transition-colors hover:bg-slate-50 hover:text-slate-800" @click="router.push('/admin/users')">
          <Users class="size-4" />
          <span>{{ t('dashboard.viewUsers') }}</span>
          <ArrowRight class="ml-auto size-3.5 transition-transform group-hover:translate-x-0.5" />
        </button>
        <button class="group flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-3 text-[13px] text-slate-600 transition-colors hover:bg-slate-50 hover:text-slate-800" @click="router.push('/admin/model-gateway/providers')">
          <Boxes class="size-4" />
          <span>{{ t('dashboard.viewProviders') }}</span>
          <ArrowRight class="ml-auto size-3.5 transition-transform group-hover:translate-x-0.5" />
        </button>
        <button class="group flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-3 text-[13px] text-slate-600 transition-colors hover:bg-slate-50 hover:text-slate-800" @click="router.push('/admin/model-gateway/request-logs')">
          <BarChart3 class="size-4" />
          <span>{{ t('dashboard.viewLogs') }}</span>
          <ArrowRight class="ml-auto size-3.5 transition-transform group-hover:translate-x-0.5" />
        </button>
        <button class="group flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-3 text-[13px] text-slate-600 transition-colors hover:bg-slate-50 hover:text-slate-800" @click="router.push('/admin/model-gateway/pricing')">
          <CircleDollarSign class="size-4" />
          <span>{{ t('dashboard.viewPricing') }}</span>
          <ArrowRight class="ml-auto size-3.5 transition-transform group-hover:translate-x-0.5" />
        </button>
      </div>
    </template>
  </div>
</template>
