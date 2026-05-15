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
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { getAdminDashboard, type AdminDashboardStats } from '@/lib/dashboard-api'

const adminBaseUrl = useStorage('soloapi.admin.base-url', 'http://localhost:8000')
const adminToken = useStorage('soloapi.admin.token', '')
const { t, locale } = useI18n()
const router = useRouter()

const stats = ref<AdminDashboardStats | null>(null)
const isLoading = ref(false)

const connection = computed(() => ({
  baseUrl: adminBaseUrl.value.trim() || 'http://localhost:8000',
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

function formatCost(v: number): string {
  if (v >= 1000) return `$${(v / 1000).toFixed(2)}K`
  if (v >= 1) return `$${v.toFixed(2)}`
  if (v >= 0.01) return `$${v.toFixed(3)}`
  return `$${v.toFixed(4)}`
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
  <div class="space-y-5">
    <div class="flex flex-wrap items-center justify-between gap-4">
      <div>
        <h1 class="text-xl font-semibold tracking-tight">{{ t('dashboard.adminTitle') }}</h1>
        <p class="mt-0.5 text-sm text-muted-foreground">{{ t('dashboard.adminDescription') }}</p>
      </div>
      <Button variant="outline" size="sm" @click="fetchDashboard" :disabled="isLoading">
        <RefreshCw class="mr-2 size-4" />
        {{ t('common.refresh') }}
      </Button>
    </div>

    <div v-if="isLoading && !stats" class="flex items-center justify-center py-20">
      <LoaderCircle class="size-6 animate-spin text-muted-foreground" />
    </div>

    <template v-if="stats">
      <!-- Row 1: Users, Keys, Providers, Balance -->
      <div class="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Card class="border-border/60 shadow-sm">
          <CardContent class="flex items-center gap-3 p-4">
            <div class="rounded-lg bg-blue-100 p-2.5">
              <Users class="size-5 text-blue-600" />
            </div>
            <div>
              <p class="text-xs font-medium text-muted-foreground">{{ t('dashboard.totalUsers') }}</p>
              <p class="text-xl font-bold">{{ formatNumber(stats.total_users) }}</p>
              <p class="text-xs text-muted-foreground">{{ stats.admin_users }} {{ t('dashboard.admins') }}</p>
            </div>
          </CardContent>
        </Card>

        <Card class="border-border/60 shadow-sm">
          <CardContent class="flex items-center gap-3 p-4">
            <div class="rounded-lg bg-violet-100 p-2.5">
              <KeyRound class="size-5 text-violet-600" />
            </div>
            <div>
              <p class="text-xs font-medium text-muted-foreground">{{ t('dashboard.activeKeys') }}</p>
              <p class="text-xl font-bold">{{ formatNumber(stats.active_api_keys) }}</p>
            </div>
          </CardContent>
        </Card>

        <Card class="border-border/60 shadow-sm">
          <CardContent class="flex items-center gap-3 p-4">
            <div class="rounded-lg bg-amber-100 p-2.5">
              <Boxes class="size-5 text-amber-600" />
            </div>
            <div>
              <p class="text-xs font-medium text-muted-foreground">{{ t('dashboard.activeProviders') }}</p>
              <p class="text-xl font-bold">{{ formatNumber(stats.active_providers) }}</p>
            </div>
          </CardContent>
        </Card>

        <Card class="border-border/60 shadow-sm">
          <CardContent class="flex items-center gap-3 p-4">
            <div class="rounded-lg bg-emerald-100 p-2.5">
              <CircleDollarSign class="size-5 text-emerald-600" />
            </div>
            <div>
              <p class="text-xs font-medium text-muted-foreground">{{ t('dashboard.totalBalance') }}</p>
              <p class="text-xl font-bold text-emerald-600">${{ stats.total_balance.toFixed(2) }}</p>
            </div>
          </CardContent>
        </Card>
      </div>

      <!-- Row 2: Today Requests, Today Cost, Today Tokens, Success Rate -->
      <div class="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Card class="border-border/60 shadow-sm">
          <CardContent class="flex items-center gap-3 p-4">
            <div class="rounded-lg bg-green-100 p-2.5">
              <BarChart3 class="size-5 text-green-600" />
            </div>
            <div>
              <p class="text-xs font-medium text-muted-foreground">{{ t('dashboard.todayRequests') }}</p>
              <p class="text-xl font-bold">{{ formatNumber(stats.today.requests) }}</p>
              <p class="text-xs">
                <span class="text-green-600">{{ stats.today.success }}</span>
                <span class="text-muted-foreground"> / </span>
                <span v-if="stats.today.errors > 0" class="text-rose-500">{{ stats.today.errors }}</span>
                <span v-else class="text-muted-foreground">0</span>
              </p>
            </div>
          </CardContent>
        </Card>

        <Card class="border-border/60 shadow-sm">
          <CardContent class="flex items-center gap-3 p-4">
            <div class="rounded-lg bg-rose-100 p-2.5">
              <CircleDollarSign class="size-5 text-rose-600" />
            </div>
            <div>
              <p class="text-xs font-medium text-muted-foreground">{{ t('dashboard.todayCost') }}</p>
              <p class="text-xl font-bold text-rose-600">{{ formatCost(stats.today.cost_usd) }}</p>
              <p class="text-xs text-muted-foreground">{{ t('common.total') }}: {{ formatCost(stats.total.cost_usd) }}</p>
            </div>
          </CardContent>
        </Card>

        <Card class="border-border/60 shadow-sm">
          <CardContent class="flex items-center gap-3 p-4">
            <div class="rounded-lg bg-indigo-100 p-2.5">
              <Box class="size-5 text-indigo-600" />
            </div>
            <div>
              <p class="text-xs font-medium text-muted-foreground">{{ t('dashboard.todayTokens') }}</p>
              <p class="text-xl font-bold">{{ formatTokens(stats.today.input_tokens + stats.today.output_tokens) }}</p>
              <p class="text-xs text-muted-foreground">{{ t('common.input') }}: {{ formatTokens(stats.today.input_tokens) }} / {{ t('common.output') }}: {{ formatTokens(stats.today.output_tokens) }}</p>
            </div>
          </CardContent>
        </Card>

        <Card class="border-border/60 shadow-sm">
          <CardContent class="flex items-center gap-3 p-4">
            <div class="rounded-lg bg-cyan-100 p-2.5">
              <BarChart3 class="size-5 text-cyan-600" />
            </div>
            <div>
              <p class="text-xs font-medium text-muted-foreground">{{ t('dashboard.totalRequests') }}</p>
              <p class="text-xl font-bold">{{ formatNumber(stats.total.requests) }}</p>
              <p class="text-xs text-muted-foreground">{{ t('dashboard.avgLatency') }}: {{ stats.total.avg_latency_ms.toFixed(0) }}ms</p>
            </div>
          </CardContent>
        </Card>
      </div>

      <!-- Quick Nav -->
      <div class="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <button class="group flex items-center gap-2 rounded-xl border border-border/60 bg-card px-4 py-3 text-sm text-card-foreground transition-colors hover:bg-accent" @click="router.push('/admin/users')">
          <Users class="size-4 text-muted-foreground" />
          <span>{{ t('dashboard.viewUsers') }}</span>
          <ArrowRight class="ml-auto size-4 text-muted-foreground transition-transform group-hover:translate-x-0.5" />
        </button>
        <button class="group flex items-center gap-2 rounded-xl border border-border/60 bg-card px-4 py-3 text-sm text-card-foreground transition-colors hover:bg-accent" @click="router.push('/admin/providers')">
          <Boxes class="size-4 text-muted-foreground" />
          <span>{{ t('dashboard.viewProviders') }}</span>
          <ArrowRight class="ml-auto size-4 text-muted-foreground transition-transform group-hover:translate-x-0.5" />
        </button>
        <button class="group flex items-center gap-2 rounded-xl border border-border/60 bg-card px-4 py-3 text-sm text-card-foreground transition-colors hover:bg-accent" @click="router.push('/admin/request-logs')">
          <BarChart3 class="size-4 text-muted-foreground" />
          <span>{{ t('dashboard.viewLogs') }}</span>
          <ArrowRight class="ml-auto size-4 text-muted-foreground transition-transform group-hover:translate-x-0.5" />
        </button>
        <button class="group flex items-center gap-2 rounded-xl border border-border/60 bg-card px-4 py-3 text-sm text-card-foreground transition-colors hover:bg-accent" @click="router.push('/admin/model-pricing')">
          <CircleDollarSign class="size-4 text-muted-foreground" />
          <span>{{ t('dashboard.viewPricing') }}</span>
          <ArrowRight class="ml-auto size-4 text-muted-foreground transition-transform group-hover:translate-x-0.5" />
        </button>
      </div>
    </template>
  </div>
</template>
