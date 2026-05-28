<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import { AlertTriangle, ArrowDown, ArrowUp, ArrowUpDown, CheckCircle2, CircleDollarSign, KeyRound, LoaderCircle, RefreshCw, Search, TrendingDown } from 'lucide-vue-next'
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { displayProviderName } from '@/lib/provider-display'
import { formatRoutedModel } from '@/lib/request-log-display'
import { listMyLogs, getUserDashboard, type UserRequestLog, type UserDashboardStats } from '@/lib/user-api'

const adminBaseUrl = useStorage('soloapi.admin.base-url', '')
const adminToken = useStorage('soloapi.admin.token', '')
const { t, locale } = useI18n()

const logs = ref<UserRequestLog[]>([])
const totalLogs = ref(0)
const isLoading = ref(false)
const feedback = ref<{ type: 'success' | 'error'; message: string } | null>(null)
const searchQuery = ref('')
const currentPage = ref(1)
const pageSize = ref(20)
const sortDir = ref<'desc' | 'asc'>('desc')

const dashStats = ref<UserDashboardStats | null>(null)

const connection = computed(() => ({
  baseUrl: adminBaseUrl.value.trim(),
  token: adminToken.value.trim(),
}))

const totalPages = computed(() => Math.ceil(totalLogs.value / pageSize.value))

async function fetchDashboard() {
  try {
    dashStats.value = await getUserDashboard(connection.value)
  } catch {
  }
}

async function fetchLogs() {
  isLoading.value = true
  feedback.value = null
  try {
    const result = await listMyLogs(connection.value, {
      page: currentPage.value,
      page_size: pageSize.value,
      model: searchQuery.value || undefined,
      sort: sortDir.value,
    })
    logs.value = result.items
    totalLogs.value = result.total
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : t('logs.loadFailed'))
  } finally {
    isLoading.value = false
  }
}

function setFeedback(type: 'success' | 'error', message: string) {
  feedback.value = { type, message }
}

function handlePageChange(page: number) {
  if (page < 1 || page > totalPages.value) return
  currentPage.value = page
  fetchLogs()
}

function toggleSort() {
  sortDir.value = sortDir.value === 'desc' ? 'asc' : 'desc'
  fetchLogs()
}

watch(searchQuery, () => {
  currentPage.value = 1
  fetchLogs()
})

function formatCredits(credits: number): string {
  if (credits >= 10000) return `${(credits / 1000).toFixed(1)}K`
  if (credits >= 100) return credits.toFixed(2)
  if (credits >= 1) return credits.toFixed(3)
  return credits.toFixed(4)
}

function formatTime(ts: number | null): string {
  if (!ts) return '—'
  return new Date(ts * 1000).toLocaleString(locale.value)
}

function formatLatency(ms: number | null): string {
  if (ms == null) return '—'
  if (ms >= 1000) return `${(ms / 1000).toFixed(1)}s`
  return `${ms}ms`
}

onMounted(() => {
  fetchDashboard()
  fetchLogs()
})
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-wrap items-center justify-between gap-4">
      <div>
        <h1 class="text-xl font-semibold tracking-tight">{{ t('user.consumption.title') }}</h1>
        <p class="mt-0.5 text-sm text-muted-foreground">{{ t('user.consumption.description') }}</p>
      </div>
      <div class="flex items-center gap-2">
        <Button variant="outline" size="sm" @click="fetchDashboard(); fetchLogs()">
          <RefreshCw class="mr-2 size-4" />
          {{ t('common.refresh') }}
        </Button>
      </div>
    </div>

    <!-- Stats Cards -->
    <template v-if="dashStats">
      <div class="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Card class="border-border/60 shadow-sm">
          <CardContent class="flex items-center gap-3 p-4">
            <div class="rounded-lg bg-emerald-100 p-2.5">
              <CircleDollarSign class="size-5 text-emerald-600" />
            </div>
            <div>
              <p class="text-xs font-medium text-muted-foreground">{{ t('user.consumption.balance') }}</p>
              <p class="text-xl font-bold text-emerald-600">{{ Number(dashStats.balance || 0).toFixed(4) }}</p>
            </div>
          </CardContent>
        </Card>

        <Card class="border-border/60 shadow-sm">
          <CardContent class="flex items-center gap-3 p-4">
            <div class="rounded-lg bg-rose-100 p-2.5">
              <TrendingDown class="size-5 text-rose-600" />
            </div>
            <div>
              <p class="text-xs font-medium text-muted-foreground">{{ t('user.consumption.todayCost') }}</p>
              <p class="text-xl font-bold text-rose-600">{{ formatCredits(dashStats.today.charged_credits) }}</p>
              <p class="text-xs text-muted-foreground">{{ dashStats.today.requests }} {{ t('user.consumption.requests') }}</p>
            </div>
          </CardContent>
        </Card>

        <Card class="border-border/60 shadow-sm">
          <CardContent class="flex items-center gap-3 p-4">
            <div class="rounded-lg bg-violet-100 p-2.5">
              <TrendingDown class="size-5 text-violet-600" />
            </div>
            <div>
              <p class="text-xs font-medium text-muted-foreground">{{ t('user.consumption.totalCost') }}</p>
              <p class="text-xl font-bold text-violet-600">{{ formatCredits(dashStats.total.charged_credits) }}</p>
              <p class="text-xs text-muted-foreground">{{ dashStats.total.requests }} {{ t('user.consumption.requests') }}</p>
            </div>
          </CardContent>
        </Card>

        <Card class="border-border/60 shadow-sm">
          <CardContent class="flex items-center gap-3 p-4">
            <div class="rounded-lg bg-blue-100 p-2.5">
              <KeyRound class="size-5 text-blue-600" />
            </div>
            <div>
              <p class="text-xs font-medium text-muted-foreground">{{ t('user.consumption.activeKeys') }}</p>
              <p class="text-xl font-bold">{{ dashStats.active_api_keys }}</p>
            </div>
          </CardContent>
        </Card>
      </div>
    </template>

    <Card class="border-border/60 shadow-sm">
      <CardHeader class="space-y-4">
        <div class="relative">
          <Search class="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input v-model="searchQuery" class="pl-9" :placeholder="t('user.consumption.searchPlaceholder')" />
        </div>

        <div v-if="feedback" :class="[
          'flex items-start gap-3 rounded-2xl border px-4 py-3 text-sm',
          feedback.type === 'success'
            ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
            : 'border-rose-200 bg-rose-50 text-rose-800',
        ]">
          <CheckCircle2 v-if="feedback.type === 'success'" class="mt-0.5 size-4 shrink-0" />
          <AlertTriangle v-else class="mt-0.5 size-4 shrink-0" />
          <span>{{ feedback.message }}</span>
        </div>
      </CardHeader>

      <CardContent>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>
                <button class="inline-flex items-center gap-1" @click="toggleSort">
                  {{ t('logs.time') }}
                  <ArrowUpDown v-if="sortDir === 'desc'" class="size-3" />
                  <ArrowDown v-else class="size-3" />
                </button>
              </TableHead>
              <TableHead>{{ t('common.provider') }}</TableHead>
              <TableHead>{{ t('common.keyName') }}</TableHead>
              <TableHead>{{ t('common.model') }}</TableHead>
              <TableHead>{{ t('logs.inputTokens') }}</TableHead>
              <TableHead>{{ t('logs.outputTokens') }}</TableHead>
              <TableHead>{{ t('logs.costUsd') }}</TableHead>
              <TableHead>{{ t('logs.latency') }}</TableHead>
              <TableHead>{{ t('common.status') }}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            <TableRow v-for="log in logs" :key="log.id">
              <TableCell class="align-top whitespace-nowrap text-xs text-muted-foreground">
                {{ formatTime(log.created_at) }}
              </TableCell>
              <TableCell class="align-top text-sm">
                <Badge variant="secondary" class="text-xs">{{ displayProviderName(log.provider_name, log.provider_id) || '—' }}</Badge>
              </TableCell>
              <TableCell class="align-top text-sm">
                <Badge variant="secondary" class="text-xs">{{ log.api_key_name || '—' }}</Badge>
              </TableCell>
              <TableCell class="align-top font-mono text-sm">{{ formatRoutedModel(log) || '—' }}</TableCell>
              <TableCell class="align-top font-mono text-sm">{{ log.input_tokens }}</TableCell>
              <TableCell class="align-top font-mono text-sm">{{ log.output_tokens }}</TableCell>
              <TableCell class="align-top font-mono text-sm">{{ Number(log.charged_credits || 0).toFixed(4) }}</TableCell>
              <TableCell class="align-top whitespace-nowrap text-sm">{{ formatLatency(log.latency_ms) }}</TableCell>
              <TableCell class="align-top">
                <span :class="['inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium',
                  log.status_code >= 200 && log.status_code < 300 ? 'text-emerald-700 bg-emerald-100' :
                  log.status_code >= 400 ? 'text-rose-700 bg-rose-100' : 'text-muted-foreground bg-secondary'
                ]">{{ log.status_code }}</span>
              </TableCell>
            </TableRow>
            <TableRow v-if="!isLoading && !logs.length">
              <TableCell colspan="9" class="py-14 text-center text-sm text-muted-foreground">
                {{ t('user.consumption.noData') }}
              </TableCell>
            </TableRow>
            <TableRow v-if="isLoading">
              <TableCell colspan="9" class="py-14 text-center text-sm text-muted-foreground">
                <LoaderCircle class="mr-2 inline size-4 animate-spin" />
                {{ t('common.loading') }}
              </TableCell>
            </TableRow>
          </TableBody>
        </Table>

        <div v-if="totalPages > 1" class="mt-4 flex items-center justify-between">
          <div class="text-sm text-muted-foreground">
            {{ t('logs.pagination', { total: totalLogs, current: currentPage, pages: totalPages }) }}
          </div>
          <div class="flex items-center gap-2">
            <Button variant="outline" size="sm" :disabled="currentPage <= 1" @click="handlePageChange(currentPage - 1)">
              <ArrowUp class="mr-1 size-3 rotate-[-90deg]" />{{ t('common.previousPage') }}
            </Button>
            <span class="text-sm text-muted-foreground">{{ currentPage }} / {{ totalPages }}</span>
            <Button variant="outline" size="sm" :disabled="currentPage >= totalPages" @click="handlePageChange(currentPage + 1)">
              {{ t('common.nextPage') }}<ArrowDown class="ml-1 size-3 rotate-[-90deg]" />
            </Button>
          </div>
        </div>
      </CardContent>
    </Card>
  </div>
</template>
