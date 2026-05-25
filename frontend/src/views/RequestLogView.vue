<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  CheckCircle2,
  LoaderCircle,
  RefreshCw,
  Search,
} from 'lucide-vue-next'
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import {
  listRequestLogs,
  type RequestLogRecord,
} from '@/lib/request-log-api'

const adminBaseUrl = useStorage('soloapi.admin.base-url', '')
const adminToken = useStorage('soloapi.admin.token', '')
const { t, locale } = useI18n()

const logs = ref<RequestLogRecord[]>([])
const totalLogs = ref(0)
const isLoading = ref(false)
const feedback = ref<{ type: 'success' | 'error'; message: string } | null>(null)

// Filters
const searchQuery = ref('')
const providerFilter = ref('')
const keyNameFilter = ref('')
const appTypeFilter = ref('all')
const statusFilter = ref<'all' | 'success' | 'error'>('all')
const streamingFilter = ref<'all' | 'streaming' | 'non-streaming'>('all')

// Pagination
const currentPage = ref(1)
const pageSize = ref(20)
const sortDir = ref<'desc' | 'asc'>('desc')

const connection = computed(() => ({
  baseUrl: adminBaseUrl.value.trim(),
  token: adminToken.value.trim(),
}))

const totalPages = computed(() => Math.ceil(totalLogs.value / pageSize.value))

const stats = computed(() => {
  const total = totalLogs.value
  const success = logs.value.filter((l) => l.status_code >= 200 && l.status_code < 400).length
  const totalCredits = logs.value.reduce((sum, l) => sum + Number(l.charged_credits || 0), 0)
  const totalRevenue = logs.value.reduce((sum, l) => sum + Number(l.revenue_amount_usd || 0), 0)
  const totalCost = logs.value.reduce((sum, l) => sum + Number(l.total_cost_usd || 0), 0)
  const grossProfit = logs.value.reduce((sum, l) => sum + Number(l.gross_profit_usd || 0), 0)
  const avgLatency = logs.value.filter((l) => l.latency_ms != null).reduce((sum, l, _i, arr) => sum + (l.latency_ms ?? 0) / arr.length, 0)
  return { total, success, totalCredits, totalRevenue, totalCost, grossProfit, avgLatency }
})

function setFeedback(type: 'success' | 'error', message: string) {
  feedback.value = { type, message }
}

async function fetchLogs() {
  isLoading.value = true
  feedback.value = null
  try {
    const params: Record<string, string | number | boolean | undefined> = {
      page: currentPage.value,
      page_size: pageSize.value,
      sort: sortDir.value,
    }
    if (searchQuery.value) params.model = searchQuery.value
    if (providerFilter.value) params.provider_name = providerFilter.value
    if (keyNameFilter.value) params.key_name = keyNameFilter.value
    if (appTypeFilter.value !== 'all') params.app_type = appTypeFilter.value
    if (statusFilter.value === 'success') {
      params.status_code = 200
    } else if (statusFilter.value === 'error') {
      params.status_code = 500
    }
    if (streamingFilter.value === 'streaming') params.is_streaming = true
    if (streamingFilter.value === 'non-streaming') params.is_streaming = false

    const result = await listRequestLogs(connection.value, params)
    logs.value = result.items
    totalLogs.value = result.total
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : t('logs.loadFailed'))
  } finally {
    isLoading.value = false
  }
}

function handlePageChange(page: number) {
  if (page < 1 || page > totalPages.value) return
  currentPage.value = page
  fetchLogs()
}

function handlePageSizeChange() {
  currentPage.value = 1
  fetchLogs()
}

function toggleSort() {
  sortDir.value = sortDir.value === 'desc' ? 'asc' : 'desc'
  fetchLogs()
}

// Re-fetch when filters change
watch([searchQuery, providerFilter, keyNameFilter, appTypeFilter, statusFilter, streamingFilter], () => {
  currentPage.value = 1
  fetchLogs()
})

function formatTime(ts: number | null): string {
  if (!ts) return '—'
  return new Date(ts * 1000).toLocaleString(locale.value)
}

function formatLatency(ms: number | null): string {
  if (ms == null) return '—'
  if (ms >= 1000) return `${(ms / 1000).toFixed(1)}s`
  return `${ms}ms`
}

function formatUsd(v: number | string | null | undefined): string {
  return new Intl.NumberFormat(locale.value, {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: 2,
    maximumFractionDigits: 6,
  }).format(Number(v || 0))
}

function statusLabel(code: number): { label: string; color: string } {
  if (code >= 200 && code < 300) return { label: String(code), color: 'text-emerald-700 bg-emerald-100' }
  if (code >= 400 && code < 500) return { label: String(code), color: 'text-amber-700 bg-amber-100' }
  if (code >= 500) return { label: String(code), color: 'text-rose-700 bg-rose-100' }
  return { label: String(code), color: 'text-muted-foreground bg-secondary' }
}

const appTypeOptions = [
  'claude',
  'claude-code',
  'claude-desktop',
  'codex',
  'cline',
  'roo',
  'cursor',
  'windsurf',
  'cherry-studio',
  'openwebui',
  'gemini',
  'generic',
]

onMounted(fetchLogs)
</script>

<template>
  <div class="space-y-5">
    <!-- Page Header -->
    <div class="flex flex-wrap items-center justify-between gap-4">
      <div>
        <h1 class="text-xl font-semibold tracking-tight">{{ t('logs.title') }}</h1>
        <p class="mt-0.5 text-sm text-muted-foreground">{{ t('logs.description') }}</p>
      </div>
      <div class="flex items-center gap-6 text-sm">
        <div class="text-center">
          <div class="text-lg font-semibold">{{ stats.total }}</div>
          <div class="text-xs text-muted-foreground">{{ t('logs.pageRequests') }}</div>
        </div>
        <div class="text-center">
          <div class="text-lg font-semibold text-emerald-600">{{ stats.success }}</div>
          <div class="text-xs text-muted-foreground">{{ t('logs.success') }}</div>
        </div>
        <div class="text-center">
          <div class="text-lg font-semibold">{{ stats.totalCredits.toFixed(4) }}</div>
          <div class="text-xs text-muted-foreground">{{ t('logs.pageCost') }}</div>
        </div>
        <div class="text-center">
          <div class="text-lg font-semibold text-emerald-600">{{ formatUsd(stats.totalRevenue) }}</div>
          <div class="text-xs text-muted-foreground">Page revenue</div>
        </div>
        <div class="text-center">
          <div :class="['text-lg font-semibold', stats.grossProfit >= 0 ? 'text-emerald-600' : 'text-rose-600']">{{ formatUsd(stats.grossProfit) }}</div>
          <div class="text-xs text-muted-foreground">Page profit</div>
        </div>
        <div class="text-center">
          <div class="text-lg font-semibold">{{ formatLatency(Math.round(stats.avgLatency)) }}</div>
          <div class="text-xs text-muted-foreground">{{ t('logs.avgLatency') }}</div>
        </div>
      </div>
    </div>

    <!-- Table Card -->
    <section>
      <Card class="border-border/60 shadow-sm">
        <CardHeader class="space-y-4">
          <div class="flex flex-wrap items-start justify-between gap-3">
            <CardTitle class="text-base font-medium">{{ t('logs.cardTitle') }}</CardTitle>
            <div class="flex items-center gap-3">
              <Select v-model="pageSize" @update:model-value="handlePageSizeChange">
                <SelectTrigger class="w-[120px]">
                  <SelectValue :placeholder="t('logs.pageSize')" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="10">{{ t('logs.perPage', { count: 10 }) }}</SelectItem>
                  <SelectItem value="20">{{ t('logs.perPage', { count: 20 }) }}</SelectItem>
                  <SelectItem value="50">{{ t('logs.perPage', { count: 50 }) }}</SelectItem>
                  <SelectItem value="100">{{ t('logs.perPage', { count: 100 }) }}</SelectItem>
                </SelectContent>
              </Select>
              <Button variant="outline" size="sm" @click="fetchLogs">
                <RefreshCw class="mr-2 size-4" />
                {{ t('common.refresh') }}
              </Button>
            </div>
          </div>

          <div class="grid gap-3 lg:grid-cols-[minmax(0,1fr)_160px_160px_140px_120px_120px]">
            <div class="relative">
              <Search class="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
              <Input v-model="searchQuery" class="pl-9" :placeholder="t('logs.searchPlaceholder')" />
            </div>
            <Input v-model="providerFilter" :placeholder="t('common.provider')" />
            <Input v-model="keyNameFilter" :placeholder="t('common.keyName')" />
            <Select v-model="appTypeFilter">
              <SelectTrigger>
                <SelectValue :placeholder="t('common.appType')" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">{{ t('logs.allTypes') }}</SelectItem>
                <SelectItem v-for="option in appTypeOptions" :key="option" :value="option">
                  {{ option }}
                </SelectItem>
              </SelectContent>
            </Select>

            <Select v-model="statusFilter">
              <SelectTrigger>
                <SelectValue :placeholder="t('common.status')" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">{{ t('logs.allStatuses') }}</SelectItem>
                <SelectItem value="success">{{ t('logs.success') }}</SelectItem>
                <SelectItem value="error">{{ t('common.error') }}</SelectItem>
              </SelectContent>
            </Select>

            <Select v-model="streamingFilter">
              <SelectTrigger>
                <SelectValue :placeholder="t('common.stream')" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">{{ t('logs.allModes') }}</SelectItem>
                <SelectItem value="streaming">{{ t('common.stream') }}</SelectItem>
                <SelectItem value="non-streaming">{{ t('logs.nonStreaming') }}</SelectItem>
              </SelectContent>
            </Select>
          </div>

          <div
            v-if="feedback"
            :class="[
              'flex items-start gap-3 rounded-2xl border px-4 py-3 text-sm',
              feedback.type === 'success'
                ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                : 'border-rose-200 bg-rose-50 text-rose-800',
            ]"
          >
            <CheckCircle2 v-if="feedback.type === 'success'" class="mt-0.5 size-4 shrink-0" />
            <AlertTriangle v-else class="mt-0.5 size-4 shrink-0" />
            <span>{{ feedback.message }}</span>
          </div>
        </CardHeader>

        <CardContent>
          <div class="w-full overflow-auto">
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
                  <TableHead>{{ t('common.app') }}</TableHead>
                  <TableHead>{{ t('common.model') }}</TableHead>
                  <TableHead>{{ t('common.user') }}</TableHead>
                  <TableHead>{{ t('logs.inputTokens') }}</TableHead>
                  <TableHead>{{ t('logs.outputTokens') }}</TableHead>
                  <TableHead>Cache Read</TableHead>
                  <TableHead>Cache Write</TableHead>
                  <TableHead>Credits</TableHead>
                  <TableHead>Revenue USD</TableHead>
                  <TableHead>Cost USD</TableHead>
                  <TableHead>Gross profit</TableHead>
                  <TableHead>Charge mode</TableHead>
                  <TableHead>{{ t('logs.latency') }}</TableHead>
                  <TableHead>{{ t('common.status') }}</TableHead>
                  <TableHead>{{ t('logs.mode') }}</TableHead>
                  <TableHead>{{ t('logs.errorMessage') }}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                <TableRow v-for="log in logs" :key="log.id">
                  <TableCell class="align-top whitespace-nowrap text-xs text-muted-foreground">
                    {{ formatTime(log.created_at) }}
                  </TableCell>
                  <TableCell class="align-top text-sm">
                    <Badge variant="secondary" class="text-xs">
                      {{ log.provider_name || log.provider_id || '—' }}
                    </Badge>
                  </TableCell>
                  <TableCell class="align-top text-sm">
                    <Badge variant="secondary" class="text-xs">
                      {{ log.api_key_name || '—' }}
                    </Badge>
                  </TableCell>
                  <TableCell class="align-top">
                    <Badge
                      variant="outline"
                      class="text-xs"
                      :title="log.user_agent || undefined"
                    >
                      {{ log.app_type || '—' }}
                    </Badge>
                  </TableCell>
                  <TableCell class="align-top font-mono text-sm">
                    {{ log.model || '—' }}
                  </TableCell>
                  <TableCell class="align-top text-sm text-muted-foreground">
                    {{ log.username || log.user_id || '—' }}
                  </TableCell>
                  <TableCell class="align-top font-mono text-sm">
                    {{ log.input_tokens }}
                  </TableCell>
                  <TableCell class="align-top font-mono text-sm">
                    {{ log.output_tokens }}
                  </TableCell>
                  <TableCell class="align-top font-mono text-sm">
                    {{ log.cache_read_tokens || 0 }}
                  </TableCell>
                  <TableCell class="align-top font-mono text-sm">
                    {{ log.cache_creation_tokens || 0 }}
                  </TableCell>
                  <TableCell class="align-top font-mono text-sm">
                    {{ Number(log.charged_credits || 0).toFixed(4) }}
                  </TableCell>
                  <TableCell class="align-top font-mono text-sm">
                    {{ formatUsd(log.revenue_amount_usd) }}
                  </TableCell>
                  <TableCell class="align-top font-mono text-sm">
                    {{ formatUsd(log.total_cost_usd) }}
                  </TableCell>
                  <TableCell
                    :class="[
                      'align-top font-mono text-sm',
                      Number(log.gross_profit_usd || 0) >= 0 ? 'text-emerald-600' : 'text-rose-600',
                    ]"
                  >
                    {{ formatUsd(log.gross_profit_usd) }}
                  </TableCell>
                  <TableCell class="align-top whitespace-nowrap text-sm">
                    <Badge
                      :variant="log.charge_mode === 'request_quota' ? 'secondary' : 'outline'"
                      class="font-mono text-xs"
                    >
                      {{
                        log.charge_mode === 'request_quota'
                          ? `quota ${log.quota_count_before ?? '?'}→${log.quota_count_after ?? '?'}`
                          : log.charge_mode === 'credit'
                            ? Number(log.charged_credits || 0).toFixed(3)
                            : (log.charge_mode || 'free')
                      }}
                    </Badge>
                  </TableCell>
                  <TableCell class="align-top whitespace-nowrap text-sm">
                    {{ formatLatency(log.latency_ms) }}
                  </TableCell>
                  <TableCell class="align-top">
                    <span
                      :class="['inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium', statusLabel(log.status_code).color]"
                    >
                      {{ statusLabel(log.status_code).label }}
                    </span>
                  </TableCell>
                  <TableCell class="align-top">
                    <Badge
                      :variant="log.is_streaming ? 'default' : 'secondary'"
                      class="text-xs"
                    >
                      {{ log.is_streaming ? t('common.stream') : t('logs.nonStreaming') }}
                    </Badge>
                  </TableCell>
                  <TableCell class="align-top max-w-[200px] truncate text-xs text-muted-foreground">
                    <span v-if="log.error_message" :title="log.error_message">
                      {{ log.error_message }}
                    </span>
                    <span v-else>—</span>
                  </TableCell>
                </TableRow>

                <TableRow v-if="!isLoading && !logs.length">
                  <TableCell colspan="19" class="py-14 text-center text-sm text-muted-foreground">
                  {{ t('logs.noLogs') }}
                  </TableCell>
                </TableRow>

                <TableRow v-if="isLoading">
                  <TableCell colspan="19" class="py-14 text-center text-sm text-muted-foreground">
                    <LoaderCircle class="mr-2 inline size-4 animate-spin" />
                  {{ t('common.loading') }}
                  </TableCell>
                </TableRow>
              </TableBody>
            </Table>
          </div>

          <!-- Pagination -->
          <div v-if="totalPages > 1" class="mt-4 flex items-center justify-between">
            <div class="text-sm text-muted-foreground">
              {{ t('logs.pagination', { total: totalLogs, current: currentPage, pages: totalPages }) }}
            </div>
            <div class="flex items-center gap-2">
              <Button
                variant="outline"
                size="sm"
                :disabled="currentPage <= 1"
                @click="handlePageChange(currentPage - 1)"
              >
                <ArrowUp class="mr-1 size-3 rotate-[-90deg]" />
                {{ t('common.previousPage') }}
              </Button>
              <span class="text-sm text-muted-foreground">
                {{ currentPage }} / {{ totalPages }}
              </span>
              <Button
                variant="outline"
                size="sm"
                :disabled="currentPage >= totalPages"
                @click="handlePageChange(currentPage + 1)"
              >
                {{ t('common.nextPage') }}
                <ArrowDown class="ml-1 size-3 rotate-[-90deg]" />
              </Button>
            </div>
          </div>
        </CardContent>
      </Card>
    </section>
  </div>
</template>
