<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import {
  CategoryScale,
  Chart as ChartJS,
  Filler,
  Legend,
  LinearScale,
  LineElement,
  PointElement,
  Tooltip,
  type ActiveElement,
  type ChartData,
  type ChartEvent,
  type ChartOptions,
} from 'chart.js'
import { BarChart3, CircleDollarSign, LoaderCircle, RefreshCw, TrendingDown, WalletCards } from 'lucide-vue-next'
import { computed, onMounted, ref } from 'vue'
import { Line } from 'vue-chartjs'
import { useI18n } from 'vue-i18n'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import {
  getBusinessSummary,
  getBusinessTimeseries,
  listBusinessRevenue,
  listBusinessUsage,
  type BusinessGroupBy,
  type BusinessSummary,
  type BusinessTimeseriesPoint,
  type RevenueRecord,
} from '@/lib/business-api'
import type { RequestLogRecord } from '@/lib/request-log-api'

ChartJS.register(CategoryScale, LinearScale, PointElement, LineElement, Filler, Tooltip, Legend)

const adminBaseUrl = useStorage('soloapi.admin.base-url', '')
const adminToken = useStorage('soloapi.admin.token', '')
const { locale } = useI18n()

const summary = ref<BusinessSummary | null>(null)
const series = ref<BusinessTimeseriesPoint[]>([])
const usageRecords = ref<RequestLogRecord[]>([])
const revenueRecords = ref<RevenueRecord[]>([])
const usageTotal = ref(0)
const revenueTotal = ref(0)
const isLoading = ref(false)
const selectedBucket = ref('')
const groupBy = ref<BusinessGroupBy>('day')
const rangeDays = ref(30)
const modelFilter = ref('')
const lossOnly = ref(false)

const connection = computed(() => ({
  baseUrl: adminBaseUrl.value.trim(),
  token: adminToken.value.trim(),
}))

const queryRange = computed(() => {
  const end = new Date()
  const start = new Date(end)
  start.setDate(end.getDate() - rangeDays.value)
  return {
    start_time: Math.floor(start.getTime() / 1000),
    end_time: Math.floor(end.getTime() / 1000),
  }
})

const detailRange = computed(() => {
  if (!selectedBucket.value) return queryRange.value
  const start = new Date(`${selectedBucket.value}T00:00:00`)
  const end = new Date(start)
  if (groupBy.value === 'year') end.setFullYear(end.getFullYear() + 1)
  else if (groupBy.value === 'month') end.setMonth(end.getMonth() + 1)
  else if (groupBy.value === 'week') end.setDate(end.getDate() + 7)
  else end.setDate(end.getDate() + 1)
  return {
    start_time: Math.floor(start.getTime() / 1000),
    end_time: Math.floor(end.getTime() / 1000) - 1,
  }
})

const chartColors = {
  sales: '#2563eb',
  revenue: '#059669',
  cost: '#e11d48',
  profit: '#7c3aed',
}

function formatUsd(v: number | string | null | undefined): string {
  return new Intl.NumberFormat(locale.value, {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: 2,
    maximumFractionDigits: 4,
  }).format(Number(v || 0))
}

function formatCredits(v: number | string | null | undefined): string {
  const n = Number(v || 0)
  if (n >= 10000) return `${(n / 1000).toFixed(1)}K`
  if (n >= 100) return n.toFixed(2)
  if (n >= 1) return n.toFixed(3)
  return n.toFixed(4)
}

function formatPercent(v: number): string {
  return `${(v || 0).toFixed(1)}%`
}

function formatTime(ts: number | null | undefined): string {
  if (!ts) return '-'
  return new Date(ts * 1000).toLocaleString(locale.value)
}

function shortBucket(bucket: string): string {
  if (groupBy.value === 'year') return bucket
  if (groupBy.value === 'month') return bucket.slice(0, 7)
  return bucket.slice(5)
}

const businessChartData = computed<ChartData<'line'>>(() => ({
  labels: series.value.map(item => shortBucket(item.bucket)),
  datasets: [
    {
      label: '销售收入',
      data: series.value.map(item => Number(item.sales_amount_usd || 0)),
      borderColor: chartColors.sales,
      backgroundColor: 'rgba(37, 99, 235, 0.08)',
      pointBackgroundColor: series.value.map(item => (item.bucket === selectedBucket.value ? '#0f172a' : chartColors.sales)),
      pointBorderColor: '#ffffff',
      pointHoverRadius: 6,
      pointRadius: series.value.map(item => (item.bucket === selectedBucket.value ? 5 : 3)),
      tension: 0.32,
      fill: true,
    },
    {
      label: '折算收入',
      data: series.value.map(item => Number(item.recognized_revenue_usd || 0)),
      borderColor: chartColors.revenue,
      backgroundColor: 'rgba(5, 150, 105, 0.06)',
      pointBackgroundColor: series.value.map(item => (item.bucket === selectedBucket.value ? '#0f172a' : chartColors.revenue)),
      pointBorderColor: '#ffffff',
      pointHoverRadius: 6,
      pointRadius: series.value.map(item => (item.bucket === selectedBucket.value ? 5 : 3)),
      tension: 0.32,
      fill: true,
    },
    {
      label: '上游成本',
      data: series.value.map(item => Number(item.cost_usd || 0)),
      borderColor: chartColors.cost,
      backgroundColor: 'rgba(225, 29, 72, 0.05)',
      pointBackgroundColor: series.value.map(item => (item.bucket === selectedBucket.value ? '#0f172a' : chartColors.cost)),
      pointBorderColor: '#ffffff',
      pointHoverRadius: 6,
      pointRadius: series.value.map(item => (item.bucket === selectedBucket.value ? 5 : 3)),
      tension: 0.32,
      fill: false,
    },
    {
      label: '毛利',
      data: series.value.map(item => Number(item.gross_profit_usd || 0)),
      borderColor: chartColors.profit,
      backgroundColor: 'rgba(124, 58, 237, 0.05)',
      pointBackgroundColor: series.value.map(item => (item.bucket === selectedBucket.value ? '#0f172a' : chartColors.profit)),
      pointBorderColor: '#ffffff',
      pointHoverRadius: 6,
      pointRadius: series.value.map(item => (item.bucket === selectedBucket.value ? 5 : 3)),
      tension: 0.32,
      fill: false,
    },
  ],
}))

const businessChartOptions = computed<ChartOptions<'line'>>(() => ({
  responsive: true,
  maintainAspectRatio: false,
  interaction: {
    mode: 'index',
    intersect: false,
  },
  plugins: {
    legend: {
      align: 'end',
      labels: {
        boxHeight: 8,
        boxWidth: 8,
        color: '#475569',
        font: { size: 12 },
        usePointStyle: true,
      },
    },
    tooltip: {
      backgroundColor: '#0f172a',
      borderColor: 'rgba(148, 163, 184, 0.2)',
      borderWidth: 1,
      callbacks: {
        title: items => {
          const index = items[0]?.dataIndex ?? 0
          return series.value[index]?.bucket || ''
        },
        label: item => `${item.dataset.label}: ${formatUsd(item.parsed.y)}`,
        afterBody: items => {
          const index = items[0]?.dataIndex ?? 0
          const point = series.value[index]
          if (!point) return []
          return [
            `消费积分: ${formatCredits(point.charged_credits)}`,
            `请求数: ${Number(point.requests || 0).toLocaleString()}`,
            `毛利率: ${formatPercent(point.gross_margin)}`,
          ]
        },
      },
    },
  },
  scales: {
    x: {
      grid: { display: false },
      ticks: {
        color: '#64748b',
        autoSkip: true,
        maxRotation: 0,
      },
    },
    y: {
      beginAtZero: true,
      border: { display: false },
      grid: { color: 'rgba(148, 163, 184, 0.18)' },
      ticks: {
        color: '#64748b',
        callback: value => formatUsd(Number(value)),
      },
    },
  },
  onClick: (_event: ChartEvent, elements: ActiveElement[]) => {
    const index = elements[0]?.index
    if (index === undefined) return
    const bucket = series.value[index]?.bucket
    if (bucket) selectBucket(bucket)
  },
}))

async function fetchBusiness() {
  isLoading.value = true
  try {
    const base = { ...queryRange.value, group_by: groupBy.value }
    const [summaryResult, seriesResult] = await Promise.all([
      getBusinessSummary(connection.value, base),
      getBusinessTimeseries(connection.value, base),
    ])
    summary.value = summaryResult
    series.value = seriesResult.items
    await fetchDetails()
  } finally {
    isLoading.value = false
  }
}

async function fetchDetails() {
  const params = {
    ...detailRange.value,
    page: 1,
    page_size: 20,
    model: modelFilter.value || undefined,
    loss_only: lossOnly.value,
  }
  const [usage, revenue] = await Promise.all([
    listBusinessUsage(connection.value, params),
    listBusinessRevenue(connection.value, { ...detailRange.value, page: 1, page_size: 10 }),
  ])
  usageRecords.value = usage.items
  usageTotal.value = usage.total
  revenueRecords.value = revenue.items
  revenueTotal.value = revenue.total
}

function selectBucket(bucket: string) {
  selectedBucket.value = selectedBucket.value === bucket ? '' : bucket
  fetchDetails()
}

function resetBucket() {
  selectedBucket.value = ''
  fetchDetails()
}

function changeRange(days: number) {
  rangeDays.value = days
  selectedBucket.value = ''
  fetchBusiness()
}

function changeGroup(value: BusinessGroupBy) {
  groupBy.value = value
  selectedBucket.value = ''
  fetchBusiness()
}

onMounted(fetchBusiness)
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-wrap items-center justify-between gap-4">
      <div>
        <h1 class="text-xl font-semibold tracking-tight text-slate-900">经营管理</h1>
        <p class="mt-0.5 text-sm text-slate-500">查看平台销售收入、积分消耗、上游成本、毛利和经营明细。</p>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <div class="inline-flex rounded-lg border border-slate-200 bg-white p-1">
          <button v-for="days in [30, 90, 365]" :key="days" :class="['rounded-md px-3 py-1.5 text-xs', rangeDays === days ? 'bg-slate-900 text-white' : 'text-slate-500 hover:bg-slate-50']" @click="changeRange(days)">
            {{ days === 365 ? '1Y' : `${days}D` }}
          </button>
        </div>
        <div class="inline-flex rounded-lg border border-slate-200 bg-white p-1">
          <button v-for="item in ['day', 'week', 'month', 'year']" :key="item" :class="['rounded-md px-3 py-1.5 text-xs', groupBy === item ? 'bg-slate-900 text-white' : 'text-slate-500 hover:bg-slate-50']" @click="changeGroup(item as BusinessGroupBy)">
            {{ item }}
          </button>
        </div>
        <Button variant="outline" size="sm" class="border-slate-200 bg-white" :disabled="isLoading" @click="fetchBusiness">
          <RefreshCw class="mr-2 size-3.5" />
          刷新
        </Button>
      </div>
    </div>

    <div v-if="isLoading && !summary" class="flex items-center justify-center py-20">
      <LoaderCircle class="size-6 animate-spin text-slate-300" />
    </div>

    <template v-if="summary">
      <div class="grid grid-cols-2 gap-3 xl:grid-cols-6">
        <div class="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
          <div class="flex items-center gap-2 text-xs text-slate-500"><WalletCards class="size-4 text-blue-600" /> 销售收入</div>
          <p class="mt-2 text-xl font-bold text-slate-900">{{ formatUsd(summary.sales_amount_usd) }}</p>
          <p class="mt-1 text-[11px] text-slate-400">充值 {{ formatCredits(summary.recharged_credits) }} 积分</p>
        </div>
        <div class="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
          <div class="flex items-center gap-2 text-xs text-slate-500"><CircleDollarSign class="size-4 text-emerald-600" /> 折算收入</div>
          <p class="mt-2 text-xl font-bold text-emerald-600">{{ formatUsd(summary.recognized_revenue_usd) }}</p>
          <p class="mt-1 text-[11px] text-slate-400">消耗 {{ formatCredits(summary.charged_credits) }} 积分</p>
        </div>
        <div class="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
          <div class="flex items-center gap-2 text-xs text-slate-500"><TrendingDown class="size-4 text-rose-600" /> 上游成本</div>
          <p class="mt-2 text-xl font-bold text-rose-600">{{ formatUsd(summary.cost_usd) }}</p>
          <p class="mt-1 text-[11px] text-slate-400">{{ summary.requests.toLocaleString() }} requests</p>
        </div>
        <div class="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
          <div class="flex items-center gap-2 text-xs text-slate-500"><BarChart3 class="size-4 text-violet-600" /> 毛利</div>
          <p :class="['mt-2 text-xl font-bold', summary.gross_profit_usd >= 0 ? 'text-emerald-600' : 'text-rose-600']">{{ formatUsd(summary.gross_profit_usd) }}</p>
          <p class="mt-1 text-[11px] text-slate-400">毛利率 {{ formatPercent(summary.gross_margin) }}</p>
        </div>
        <div class="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
          <p class="text-xs text-slate-500">成功请求</p>
          <p class="mt-2 text-xl font-bold text-slate-900">{{ summary.success.toLocaleString() }}</p>
          <p class="mt-1 text-[11px] text-slate-400">总请求 {{ summary.requests.toLocaleString() }}</p>
        </div>
        <div class="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
          <p class="text-xs text-slate-500">当前明细范围</p>
          <p class="mt-2 text-sm font-semibold text-slate-900">{{ selectedBucket || '全部范围' }}</p>
          <button v-if="selectedBucket" class="mt-2 text-xs text-blue-600 hover:underline" @click="resetBucket">清除选择</button>
        </div>
      </div>

      <Card class="border-border/60 shadow-sm">
        <CardHeader class="flex flex-row items-center justify-between">
          <CardTitle class="text-base font-medium">收入 / 成本 / 毛利趋势</CardTitle>
          <div class="flex items-center gap-3 text-xs text-slate-500">
            <span v-if="selectedBucket">已选择 {{ selectedBucket }}</span>
            <button v-if="selectedBucket" class="text-blue-600 hover:underline" @click="resetBucket">清除</button>
          </div>
        </CardHeader>
        <CardContent>
          <div class="h-[320px] w-full rounded-lg border border-slate-100 bg-white p-4">
            <Line v-if="series.length" :data="businessChartData" :options="businessChartOptions" />
            <div v-else class="flex h-full items-center justify-center text-sm text-slate-500">暂无趋势数据</div>
          </div>
        </CardContent>
      </Card>

      <div class="grid gap-5 xl:grid-cols-[minmax(0,2fr)_minmax(360px,1fr)]">
        <Card class="border-border/60 shadow-sm">
          <CardHeader class="space-y-4">
            <div class="flex flex-wrap items-center justify-between gap-3">
              <CardTitle class="text-base font-medium">消费明细</CardTitle>
              <div class="flex items-center gap-2">
                <Input v-model="modelFilter" class="h-9 w-[220px]" placeholder="筛选模型" @keyup.enter="fetchDetails" />
                <button :class="['h-9 rounded-md border px-3 text-xs', lossOnly ? 'border-rose-200 bg-rose-50 text-rose-700' : 'border-slate-200 bg-white text-slate-500']" @click="lossOnly = !lossOnly; fetchDetails()">只看亏损</button>
                <Button variant="outline" size="sm" @click="fetchDetails">筛选</Button>
              </div>
            </div>
            <p class="text-xs text-slate-500">{{ usageTotal.toLocaleString() }} 条记录</p>
          </CardHeader>
          <CardContent>
            <div class="w-full overflow-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>时间</TableHead>
                    <TableHead>用户</TableHead>
                    <TableHead>模型</TableHead>
                    <TableHead>积分</TableHead>
                    <TableHead>收入</TableHead>
                    <TableHead>成本</TableHead>
                    <TableHead>毛利</TableHead>
                    <TableHead>状态</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  <TableRow v-for="log in usageRecords" :key="log.id">
                    <TableCell class="whitespace-nowrap text-xs text-slate-500">{{ formatTime(log.created_at) }}</TableCell>
                    <TableCell class="text-sm">{{ log.username || '-' }}</TableCell>
                    <TableCell class="font-mono text-xs">{{ log.model || '-' }}</TableCell>
                    <TableCell class="font-mono text-xs">{{ formatCredits(log.charged_credits) }}</TableCell>
                    <TableCell class="font-mono text-xs">{{ formatUsd(log.revenue_amount_usd) }}</TableCell>
                    <TableCell class="font-mono text-xs">{{ formatUsd(log.total_cost_usd) }}</TableCell>
                    <TableCell :class="['font-mono text-xs', Number(log.gross_profit_usd || 0) >= 0 ? 'text-emerald-600' : 'text-rose-600']">{{ formatUsd(log.gross_profit_usd) }}</TableCell>
                    <TableCell><Badge variant="outline" class="font-mono text-xs">{{ log.charge_mode || log.status_code }}</Badge></TableCell>
                  </TableRow>
                  <TableRow v-if="!usageRecords.length">
                    <TableCell colspan="8" class="py-12 text-center text-sm text-slate-500">暂无消费明细</TableCell>
                  </TableRow>
                </TableBody>
              </Table>
            </div>
          </CardContent>
        </Card>

        <Card class="border-border/60 shadow-sm">
          <CardHeader>
            <CardTitle class="text-base font-medium">收入明细</CardTitle>
            <p class="text-xs text-slate-500">{{ revenueTotal.toLocaleString() }} 条记录</p>
          </CardHeader>
          <CardContent>
            <div class="space-y-3">
              <div v-for="tx in revenueRecords" :key="tx.id" class="rounded-lg border border-slate-200 p-3">
                <div class="flex items-center justify-between gap-3">
                  <div>
                    <p class="text-sm font-medium text-slate-900">{{ tx.username || tx.user_id }}</p>
                    <p class="text-xs text-slate-500">{{ formatTime(tx.created_at) }}</p>
                  </div>
                  <p class="font-mono text-sm font-semibold text-emerald-600">{{ formatUsd(tx.base_amount_usd) }}</p>
                </div>
                <div class="mt-2 grid grid-cols-2 gap-2 text-xs text-slate-500">
                  <span>积分 {{ formatCredits(tx.amount) }}</span>
                  <span>{{ tx.payment_provider || '-' }}</span>
                  <span>{{ tx.payment_currency || '-' }} {{ tx.payment_amount }}</span>
                  <span>{{ tx.payment_status || '-' }}</span>
                </div>
              </div>
              <div v-if="!revenueRecords.length" class="py-12 text-center text-sm text-slate-500">暂无收入明细</div>
            </div>
          </CardContent>
        </Card>
      </div>
    </template>
  </div>
</template>
