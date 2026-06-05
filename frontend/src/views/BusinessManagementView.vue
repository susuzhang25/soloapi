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
import {
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  CircleX,
  CircleDollarSign,
  LoaderCircle,
  PencilLine,
  Plus,
  ReceiptText,
  RefreshCw,
  TrendingDown,
  WalletCards,
} from 'lucide-vue-next'
import { computed, onMounted, reactive, ref } from 'vue'
import { Line } from 'vue-chartjs'
import { useI18n } from 'vue-i18n'
import { useRoute } from 'vue-router'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Textarea } from '@/components/ui/textarea'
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
import { listModelPricing, type ModelPricingRecord } from '@/lib/model-pricing-api'
import { formatRoutedModel } from '@/lib/request-log-display'
import type { RequestLogRecord } from '@/lib/request-log-api'
import {
  createAdminCreditPackage,
  createMembershipTier,
  createAdminPlan,
  cancelRechargeOrder,
  deleteAdminPlan,
  deleteMembershipTier,
  listAdminCreditPackages,
  listMembershipTiers,
  listAdminPlans,
  listAdminRechargeOrders,
  markRechargeOrderPaid,
  updateMembershipTier,
  updateAdminPlan,
  updateAdminCreditPackage,
  type BillingPlan,
  type BillingPlanPayload,
  type CreditPackage,
  type CreditPackagePayload,
  type MembershipTier,
  type MembershipTierPayload,
  type RechargeOrder,
} from '@/lib/user-api'

ChartJS.register(CategoryScale, LinearScale, PointElement, LineElement, Filler, Tooltip, Legend)

const adminBaseUrl = useStorage('soloapi.admin.base-url', '')
const adminToken = useStorage('soloapi.admin.token', '')
const { locale, t } = useI18n()
const route = useRoute()

const summary = ref<BusinessSummary | null>(null)
const series = ref<BusinessTimeseriesPoint[]>([])
const usageRecords = ref<RequestLogRecord[]>([])
const revenueRecords = ref<RevenueRecord[]>([])
const creditPackages = ref<CreditPackage[]>([])
const billingPlans = ref<BillingPlan[]>([])
const membershipTiers = ref<MembershipTier[]>([])
const rechargeOrders = ref<RechargeOrder[]>([])
const usageTotal = ref(0)
const revenueTotal = ref(0)
const isLoading = ref(false)
const isBillingLoading = ref(false)
const isPackageDialogOpen = ref(false)
const isPlanDialogOpen = ref(false)
const isTierDialogOpen = ref(false)
const isSubmittingPackage = ref(false)
const isSubmittingPlan = ref(false)
const isSubmittingTier = ref(false)
const orderActionId = ref<string | null>(null)
const selectedBucket = ref('')
const groupBy = ref<BusinessGroupBy>('day')
const rangeDays = ref(30)
const modelFilter = ref('')
const lossOnly = ref(false)
const editingPackage = ref<CreditPackage | null>(null)
const editingPlan = ref<BillingPlan | null>(null)
const editingTier = ref<MembershipTier | null>(null)
const packageStatusTarget = ref<CreditPackage | null>(null)
const planDeleteTarget = ref<BillingPlan | null>(null)
const tierDeleteTarget = ref<MembershipTier | null>(null)
const packageManagementTab = ref<'subscription' | 'one_off'>('subscription')
const orderStatusFilter = ref('all')
const orderUserFilter = ref('')
const orderSearch = ref('')
const feedback = ref<{ type: 'success' | 'error'; message: string } | null>(null)

// Model scope selector
const availableModels = ref<ModelPricingRecord[]>([])
const modelSearchQuery = ref('')
const isModelDropdownOpen = ref(false)

const filteredModels = computed(() => {
  const query = modelSearchQuery.value.trim().toLowerCase()
  const models = availableModels.value.filter(m => m.is_active)
  if (!query) return models
  return models.filter(m =>
    m.model_id.toLowerCase().includes(query) ||
    (m.display_name && m.display_name.toLowerCase().includes(query))
  )
})

const selectedModelIds = computed(() => {
  const scope = packageForm.model_scope.trim()
  if (scope === '*' || scope === '') return new Set<string>()
  return new Set(scope.split(',').map(s => s.trim()).filter(Boolean))
})

const isAllModelsSelected = computed(() => {
  const activeModels = availableModels.value.filter(m => m.is_active)
  return activeModels.length > 0 && selectedModelIds.value.size >= activeModels.length
})

function toggleAllModels() {
  if (isAllModelsSelected.value) {
    packageForm.model_scope = ''
  } else {
    packageForm.model_scope = availableModels.value.filter(m => m.is_active).map(m => m.model_id).join(',')
  }
}

function toggleModel(modelId: string) {
  const current = selectedModelIds.value
  if (current.has(modelId)) {
    current.delete(modelId)
  } else {
    current.add(modelId)
  }
  packageForm.model_scope = current.size === 0 ? '' : Array.from(current).join(',')
}

function scopeDisplayName(scope: string): string {
  if (scope === '*' || scope === '') return t('business.allModels')
  const ids = scope.split(',').map(s => s.trim()).filter(Boolean)
  if (ids.length === 0) return t('business.allModels')
  if (ids.length >= availableModels.value.filter(m => m.is_active).length && availableModels.value.length > 0) return t('business.allModels')
  if (ids.length <= 3) return ids.join(', ')
  return `${ids.length} ${t('business.modelsCount')}`
}

async function fetchAvailableModels() {
  try {
    const models = await listModelPricing(connection.value)
    availableModels.value = models
  } catch {
    // ignore - fallback to manual input
  }
}

const packageForm = reactive({
  name: '',
  description: '',
  package_type: 'mixed' as CreditPackage['package_type'],
  price_amount: '',
  price_currency: 'CNY',
  payment_provider: 'wx',
  credit_amount: '',
  request_count: '',
  model_scope: '*',
  valid_days: '',
  is_active: true,
  sort_order: '',
})

const planForm = reactive({
  plan_code: '',
  price_amount: '',
  price_currency: 'USD',
  monthly_credits: '',
  is_active: true,
  sort_order: '',
})

const tierForm = reactive({
  code: '',
  name: '',
  description: '',
  benefits_text: '',
  badge: '',
  highlighted: false,
  annual_discount_percent: '16.67',
  activity_discount_percent: '0',
  is_active: true,
  sort_order: '',
})

const currencyOptions = computed(() => [
  { value: 'CNY', label: locale.value.startsWith('zh') ? 'CNY - 人民币' : 'CNY - Chinese yuan' },
  { value: 'USD', label: locale.value.startsWith('zh') ? 'USD - 美元' : 'USD - US dollar' },
])

const connection = computed(() => ({
  baseUrl: adminBaseUrl.value.trim(),
  token: adminToken.value.trim(),
}))

type OperationSection = 'dashboard' | 'packages' | 'orders' | 'ledger'

const operationSection = computed<OperationSection>(() => {
  const path = route.path
  if (path.endsWith('/packages')) return 'packages'
  if (path.endsWith('/orders')) return 'orders'
  if (path.endsWith('/ledger')) return 'ledger'
  return 'dashboard'
})

const operationTitle = computed(() => {
  if (operationSection.value === 'packages') return t('business.packageManagementTitle')
  if (operationSection.value === 'orders') return t('business.orderManagementTitle')
  if (operationSection.value === 'ledger') return t('business.ledgerTitle')
  return t('business.dashboardTitle')
})

const showBusinessRangeControls = computed(() => operationSection.value === 'dashboard' || operationSection.value === 'ledger')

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

function formatMoney(amount: string | number | null | undefined, currency = 'CNY'): string {
  const n = Number(amount || 0)
  return `${n.toFixed(2)} ${currency || 'CNY'}`
}

function packageBenefits(pkg: {
  credit_amount: string | number | null | undefined
  request_count: number
  model_scope?: string | null
  valid_days?: number | null
}): string {
  const parts: string[] = []
  const credits = Number(pkg.credit_amount || 0)
  if (credits > 0) parts.push(`${formatCredits(credits)} ${t('common.credits')}`)
  if (pkg.request_count > 0) parts.push(t('business.requestsUnit', { count: pkg.request_count.toLocaleString() }))
  if (pkg.model_scope && pkg.model_scope !== '*') parts.push(scopeDisplayName(pkg.model_scope))
  if (pkg.valid_days) parts.push(t('business.daysUnit', { count: pkg.valid_days }))
  return parts.join(' / ') || '-'
}

function orderStatusStyle(status: string): string {
  if (status === 'granted') return 'bg-emerald-100 text-emerald-700'
  if (status === 'paid') return 'bg-blue-100 text-blue-700'
  if (status === 'cancelled' || status === 'expired') return 'bg-rose-100 text-rose-700'
  return 'bg-amber-100 text-amber-700'
}

function translatedOption(prefix: string, value: string): string {
  const key = `${prefix}.${value}`
  const label = t(key)
  return label === key ? value : label
}

function setFeedback(type: 'success' | 'error', message: string) {
  feedback.value = { type, message }
}

function resetPackageForm() {
  editingPackage.value = null
  packageForm.name = ''
  packageForm.description = ''
  packageForm.package_type = 'mixed'
  packageForm.price_amount = ''
  packageForm.price_currency = 'CNY'
  packageForm.payment_provider = 'wx'
  packageForm.credit_amount = ''
  packageForm.request_count = ''
  packageForm.model_scope = '*'
  packageForm.valid_days = ''
  packageForm.is_active = true
  packageForm.sort_order = ''
}

function resetPlanForm() {
  editingPlan.value = null
  planForm.plan_code = membershipTiers.value.find(tier => tier.is_active)?.code || membershipTiers.value[0]?.code || ''
  planForm.price_amount = ''
  planForm.price_currency = 'USD'
  planForm.monthly_credits = ''
  planForm.is_active = true
  planForm.sort_order = ''
}

function resetTierForm() {
  editingTier.value = null
  tierForm.code = ''
  tierForm.name = ''
  tierForm.description = ''
  tierForm.benefits_text = ''
  tierForm.badge = ''
  tierForm.highlighted = false
  tierForm.annual_discount_percent = '16.67'
  tierForm.activity_discount_percent = '0'
  tierForm.is_active = true
  tierForm.sort_order = ''
}

function openCreatePackageDialog() {
  resetPackageForm()
  modelSearchQuery.value = ''
  isModelDropdownOpen.value = false
  isPackageDialogOpen.value = true
  fetchAvailableModels()
}

function openCreatePlanDialog() {
  resetPlanForm()
  isPlanDialogOpen.value = true
}

function openCreateTierDialog() {
  resetTierForm()
  isTierDialogOpen.value = true
}

function openEditPackageDialog(pkg: CreditPackage) {
  editingPackage.value = pkg
  packageForm.name = pkg.name
  packageForm.description = pkg.description || ''
  packageForm.package_type = pkg.package_type
  packageForm.price_amount = pkg.price_amount
  packageForm.price_currency = pkg.price_currency || 'CNY'
  packageForm.payment_provider = pkg.payment_provider || 'wx'
  packageForm.credit_amount = pkg.credit_amount
  packageForm.request_count = String(pkg.request_count || 0)
  packageForm.model_scope = pkg.model_scope || '*'
  packageForm.valid_days = pkg.valid_days ? String(pkg.valid_days) : ''
  packageForm.is_active = pkg.is_active
  packageForm.sort_order = String(pkg.sort_order || 0)
  modelSearchQuery.value = ''
  isModelDropdownOpen.value = false
  isPackageDialogOpen.value = true
  fetchAvailableModels()
}

function openEditPlanDialog(plan: BillingPlan) {
  if (plan.billing_interval !== 'month' || plan.auto_generated) return
  editingPlan.value = plan
  planForm.plan_code = plan.plan_code || plan.slug
  planForm.price_amount = plan.price_amount
  planForm.price_currency = plan.price_currency || 'USD'
  planForm.monthly_credits = plan.monthly_credits
  planForm.is_active = plan.is_active
  planForm.sort_order = String(plan.sort_order || 0)
  isPlanDialogOpen.value = true
}

function openEditTierDialog(tier: MembershipTier) {
  editingTier.value = tier
  tierForm.code = tier.code
  tierForm.name = tier.name
  tierForm.description = tier.description || ''
  tierForm.benefits_text = (tier.benefits || []).join('\n')
  tierForm.badge = tier.badge || ''
  tierForm.highlighted = !!tier.highlighted
  tierForm.annual_discount_percent = tier.annual_discount_percent || '16.67'
  tierForm.activity_discount_percent = tier.activity_discount_percent || '0'
  tierForm.is_active = tier.is_active
  tierForm.sort_order = String(tier.sort_order || 0)
  isTierDialogOpen.value = true
}

function toText(value: unknown): string {
  return value === null || value === undefined ? '' : String(value)
}

function buildPackagePayload(): CreditPackagePayload {
  const requestCountText = toText(packageForm.request_count).trim()
  const validDaysText = toText(packageForm.valid_days).trim()
  const sortOrderText = toText(packageForm.sort_order).trim()
  const requestCount = requestCountText ? Number(requestCountText) : 0
  const validDays = validDaysText ? Number(validDaysText) : null
  const sortOrder = sortOrderText ? Number(sortOrderText) : 0
  const modelScope = toText(packageForm.model_scope).trim() || '*'
  const creditAmount = Number(toText(packageForm.credit_amount).trim() || 0)
  const packageType = creditAmount > 0 && requestCount > 0
    ? 'mixed'
    : requestCount > 0
      ? 'request_quota'
      : 'credit'
  return {
    name: toText(packageForm.name).trim(),
    description: toText(packageForm.description).trim(),
    package_type: packageType,
    price_amount: toText(packageForm.price_amount).trim() || '0',
    price_currency: toText(packageForm.price_currency).trim() || 'CNY',
    payment_provider: toText(packageForm.payment_provider).trim() || 'wx',
    credit_amount: toText(packageForm.credit_amount).trim() || '0',
    request_count: Number.isFinite(requestCount) ? Math.trunc(requestCount) : 0,
    model_scope: modelScope,
    valid_days: validDays !== null && Number.isFinite(validDays) ? Math.trunc(validDays) : null,
    is_active: packageForm.is_active,
    sort_order: Number.isFinite(sortOrder) ? Math.trunc(sortOrder) : 0,
  }
}

function buildPlanPayload(): BillingPlanPayload {
  const sortOrderText = toText(planForm.sort_order).trim()
  const sortOrder = sortOrderText ? Number(sortOrderText) : 0
  const planCode = toText(planForm.plan_code).trim()
  const tier = membershipTiers.value.find(item => item.code === planCode)
  const slug = `${planCode}-monthly`
  const name = `${tier?.name || planCode}`
  return {
    slug,
    name,
    description: tier?.description || '',
    plan_code: planCode,
    billing_interval: 'month',
    price_amount: toText(planForm.price_amount).trim() || '0',
    price_currency: toText(planForm.price_currency).trim() || 'USD',
    monthly_credits: toText(planForm.monthly_credits).trim() || '0',
    is_active: planForm.is_active,
    sort_order: Number.isFinite(sortOrder) ? Math.trunc(sortOrder) : 0,
  }
}

function buildTierPayload(): MembershipTierPayload {
  const sortOrderText = toText(tierForm.sort_order).trim()
  const sortOrder = sortOrderText ? Number(sortOrderText) : 0
  return {
    code: toText(tierForm.code).trim().toLowerCase(),
    name: toText(tierForm.name).trim(),
    description: toText(tierForm.description).trim(),
    benefits: toText(tierForm.benefits_text).split('\n').map(item => item.trim()).filter(Boolean),
    badge: toText(tierForm.badge).trim(),
    highlighted: tierForm.highlighted,
    annual_discount_percent: toText(tierForm.annual_discount_percent).trim() || '0',
    activity_discount_percent: toText(tierForm.activity_discount_percent).trim() || '0',
    is_active: tierForm.is_active,
    sort_order: Number.isFinite(sortOrder) ? Math.trunc(sortOrder) : 0,
  }
}

function planTierName(plan: BillingPlan): string {
  return plan.tier_name || plan.plan_code || plan.name
}

function planIntervalLabel(plan: BillingPlan): string {
  return plan.billing_interval === 'year' ? t('business.yearly') : t('business.monthly')
}

function editableMonthlyPlan(plans: BillingPlan[]): BillingPlan | null {
  return plans.find(plan => plan.billing_interval === 'month' && !plan.auto_generated) || null
}

const billingPlanGroups = computed(() => {
  const groups = new Map<string, BillingPlan[]>()
  for (const plan of billingPlans.value) {
    const key = plan.plan_code || plan.slug
    groups.set(key, [...(groups.get(key) || []), plan])
  }
  return Array.from(groups.entries())
    .map(([key, plans]) => ({
      key,
      tierName: planTierName(plans[0]),
      description: plans.find(plan => plan.description)?.description || '',
      highlighted: plans.some(plan => plan.highlighted),
      badge: plans.find(plan => plan.badge)?.badge || '',
      plans: plans.sort((a, b) => (a.billing_interval === 'month' ? 0 : 1) - (b.billing_interval === 'month' ? 0 : 1)),
    }))
    .sort((a, b) => (a.plans[0]?.sort_order || 0) - (b.plans[0]?.sort_order || 0))
})

function packageToPayload(pkg: CreditPackage): CreditPackagePayload {
  return {
    name: pkg.name,
    description: pkg.description || '',
    package_type: pkg.package_type,
    price_amount: pkg.price_amount,
    price_currency: pkg.price_currency,
    payment_provider: pkg.payment_provider || 'wx',
    credit_amount: pkg.credit_amount,
    request_count: pkg.request_count,
    model_scope: pkg.model_scope,
    valid_days: pkg.valid_days,
    is_active: pkg.is_active,
    sort_order: pkg.sort_order,
  }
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
      label: t('business.sales'),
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
      label: t('business.recognizedRevenue'),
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
      label: t('business.cost'),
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
      label: t('business.grossProfit'),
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
            `${t('business.chargedCredits')}: ${formatCredits(point.charged_credits)}`,
            `${t('business.requestCountLabel')}: ${Number(point.requests || 0).toLocaleString()}`,
            `${t('business.grossMarginLabel')}: ${formatPercent(point.gross_margin)}`,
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

const filteredRechargeOrders = computed(() => {
  const query = orderSearch.value.trim().toLowerCase()
  if (!query) return rechargeOrders.value
  return rechargeOrders.value.filter(order => [
    order.order_no,
    order.username || '',
    order.user_id,
    order.package_name,
    order.payment_trade_no || '',
  ].some(value => value.toLowerCase().includes(query)))
})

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

async function fetchBillingManagement() {
  isBillingLoading.value = true
  try {
    const [tiersResult, plansResult, packagesResult, ordersResult] = await Promise.all([
      listMembershipTiers(connection.value),
      listAdminPlans(connection.value),
      listAdminCreditPackages(connection.value),
      listAdminRechargeOrders(connection.value, {
        status: orderStatusFilter.value === 'all' ? undefined : orderStatusFilter.value,
        user_id: orderUserFilter.value.trim() || undefined,
        limit: 50,
      }),
    ])
    membershipTiers.value = tiersResult
    billingPlans.value = plansResult
    creditPackages.value = packagesResult
    rechargeOrders.value = ordersResult
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    isBillingLoading.value = false
  }
}

async function submitPlanForm() {
  if (!toText(planForm.plan_code).trim()) {
    setFeedback('error', t('business.tierRequired'))
    return
  }
  const sortOrderText = toText(planForm.sort_order).trim()
  if (
    !Number.isFinite(Number(toText(planForm.price_amount).trim() || 0)) ||
    !Number.isFinite(Number(toText(planForm.monthly_credits).trim() || 0)) ||
    (sortOrderText && !Number.isFinite(Number(sortOrderText)))
  ) {
    setFeedback('error', t('business.packageNumberInvalid'))
    return
  }
  isSubmittingPlan.value = true
  feedback.value = null
  try {
    const payload = buildPlanPayload()
    if (editingPlan.value) {
      const updated = await updateAdminPlan(connection.value, editingPlan.value.id, payload)
      setFeedback('success', t('business.packageUpdated', { name: updated.name }))
    } else {
      const created = await createAdminPlan(connection.value, payload)
      setFeedback('success', t('business.packageCreated', { name: created.name }))
    }
    await fetchBillingManagement()
    isPlanDialogOpen.value = false
    resetPlanForm()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    isSubmittingPlan.value = false
  }
}

async function submitTierForm() {
  if (!toText(tierForm.code).trim() || !toText(tierForm.name).trim()) {
    setFeedback('error', t('business.tierNameRequired'))
    return
  }
  const sortOrderText = toText(tierForm.sort_order).trim()
  if (
    !Number.isFinite(Number(toText(tierForm.annual_discount_percent).trim() || 0)) ||
    !Number.isFinite(Number(toText(tierForm.activity_discount_percent).trim() || 0)) ||
    (sortOrderText && !Number.isFinite(Number(sortOrderText)))
  ) {
    setFeedback('error', t('business.packageNumberInvalid'))
    return
  }
  isSubmittingTier.value = true
  feedback.value = null
  try {
    const payload = buildTierPayload()
    if (editingTier.value) {
      const updated = await updateMembershipTier(connection.value, editingTier.value.id, payload)
      setFeedback('success', t('business.packageUpdated', { name: updated.name }))
    } else {
      const created = await createMembershipTier(connection.value, payload)
      setFeedback('success', t('business.packageCreated', { name: created.name }))
    }
    await fetchBillingManagement()
    isTierDialogOpen.value = false
    resetTierForm()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    isSubmittingTier.value = false
  }
}

async function submitPackageForm() {
  if (!toText(packageForm.name).trim()) {
    setFeedback('error', t('business.packageNameRequired'))
    return
  }
  const requestCountText = toText(packageForm.request_count).trim()
  const validDaysText = toText(packageForm.valid_days).trim()
  const sortOrderText = toText(packageForm.sort_order).trim()
  const requestCount = requestCountText ? Number(requestCountText) : 0
  const validDays = validDaysText ? Number(validDaysText) : null
  const sortOrder = sortOrderText ? Number(sortOrderText) : 0
  if (
    !Number.isFinite(Number(toText(packageForm.price_amount).trim() || 0)) ||
    !Number.isFinite(Number(toText(packageForm.credit_amount).trim() || 0)) ||
    !Number.isFinite(requestCount) ||
    (validDays !== null && !Number.isFinite(validDays)) ||
    !Number.isFinite(sortOrder)
  ) {
    setFeedback('error', t('business.packageNumberInvalid'))
    return
  }

  isSubmittingPackage.value = true
  feedback.value = null
  try {
    const payload = buildPackagePayload()
    if (editingPackage.value) {
      const updated = await updateAdminCreditPackage(connection.value, editingPackage.value.id, payload)
      creditPackages.value = creditPackages.value.map(item => (item.id === updated.id ? updated : item))
      setFeedback('success', t('business.packageUpdated', { name: updated.name }))
    } else {
      const created = await createAdminCreditPackage(connection.value, payload)
      creditPackages.value = [created, ...creditPackages.value]
      setFeedback('success', t('business.packageCreated', { name: created.name }))
    }
    isPackageDialogOpen.value = false
    resetPackageForm()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    isSubmittingPackage.value = false
  }
}

function openPackageStatusConfirm(pkg: CreditPackage) {
  packageStatusTarget.value = pkg
}

function openPlanDeleteConfirm(plan: BillingPlan) {
  if (plan.billing_interval !== 'month' || plan.auto_generated) return
  planDeleteTarget.value = plan
}

function openTierDeleteConfirm(tier: MembershipTier) {
  tierDeleteTarget.value = tier
}

async function togglePackageStatus() {
  const pkg = packageStatusTarget.value
  if (!pkg) return
  orderActionId.value = pkg.id
  feedback.value = null
  try {
    const updated = await updateAdminCreditPackage(connection.value, pkg.id, {
      ...packageToPayload(pkg),
      is_active: !pkg.is_active,
    })
    creditPackages.value = creditPackages.value.map(item => (item.id === updated.id ? updated : item))
    setFeedback('success', t('business.packageStatusUpdated', {
      name: updated.name,
      status: updated.is_active ? t('common.enabled') : t('common.disabled'),
    }))
    packageStatusTarget.value = null
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    orderActionId.value = null
  }
}

async function confirmDeletePlan() {
  const plan = planDeleteTarget.value
  if (!plan) return
  orderActionId.value = plan.id
  feedback.value = null
  try {
    await deleteAdminPlan(connection.value, plan.id)
    await fetchBillingManagement()
    setFeedback('success', t('business.planDeleted', { name: plan.name }))
    planDeleteTarget.value = null
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    orderActionId.value = null
  }
}

async function confirmDeleteTier() {
  const tier = tierDeleteTarget.value
  if (!tier) return
  orderActionId.value = tier.id
  feedback.value = null
  try {
    await deleteMembershipTier(connection.value, tier.id)
    await fetchBillingManagement()
    setFeedback('success', t('business.tierDeleted', { name: tier.name }))
    tierDeleteTarget.value = null
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    orderActionId.value = null
  }
}

async function handleMarkPaid(order: RechargeOrder) {
  orderActionId.value = order.id
  feedback.value = null
  try {
    const updated = await markRechargeOrderPaid(connection.value, order.id)
    rechargeOrders.value = rechargeOrders.value.map(item => (item.id === updated.id ? updated : item))
    setFeedback('success', t('business.orderGranted', { order: updated.order_no }))
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    orderActionId.value = null
  }
}

async function handleCancelOrder(order: RechargeOrder) {
  orderActionId.value = order.id
  feedback.value = null
  try {
    const updated = await cancelRechargeOrder(connection.value, order.id)
    rechargeOrders.value = rechargeOrders.value.map(item => (item.id === updated.id ? updated : item))
    setFeedback('success', t('business.orderCancelled', { order: updated.order_no }))
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    orderActionId.value = null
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

function refreshAll() {
  feedback.value = null
  fetchBusiness()
  fetchBillingManagement()
}

function onDialogPointerDownOutside(event: { target: EventTarget | null }) {
  const target = event.target as HTMLElement | null
  if (target?.closest('.model-scope-dropdown')) return
  isModelDropdownOpen.value = false
}

onMounted(refreshAll)
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-wrap items-center justify-between gap-4">
      <div>
        <h1 class="text-xl font-semibold tracking-tight text-slate-900">{{ operationTitle }}</h1>
        <p class="mt-0.5 text-sm text-slate-500">{{ t('business.description') }}</p>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <div v-if="showBusinessRangeControls" class="inline-flex rounded-lg border border-slate-200 bg-white p-1">
          <button v-for="days in [30, 90, 365]" :key="days" :class="['rounded-md px-3 py-1.5 text-xs', rangeDays === days ? 'bg-slate-900 text-white' : 'text-slate-500 hover:bg-slate-50']" @click="changeRange(days)">
            {{ days === 365 ? '1Y' : `${days}D` }}
          </button>
        </div>
        <div v-if="showBusinessRangeControls" class="inline-flex rounded-lg border border-slate-200 bg-white p-1">
          <button v-for="item in ['day', 'week', 'month', 'year']" :key="item" :class="['rounded-md px-3 py-1.5 text-xs', groupBy === item ? 'bg-slate-900 text-white' : 'text-slate-500 hover:bg-slate-50']" @click="changeGroup(item as BusinessGroupBy)">
            {{ item }}
          </button>
        </div>
        <Button variant="outline" size="sm" class="border-slate-200 bg-white" :disabled="isLoading || isBillingLoading" @click="refreshAll">
          <RefreshCw class="mr-2 size-3.5" />
          {{ t('business.refresh') }}
        </Button>
      </div>
    </div>

    <div v-if="isLoading && !summary" class="flex items-center justify-center py-20">
      <LoaderCircle class="size-6 animate-spin text-slate-300" />
    </div>

    <div
      v-if="feedback"
      :class="[
        'flex items-start gap-3 rounded-lg border px-4 py-3 text-sm',
        feedback.type === 'success'
          ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
          : 'border-rose-200 bg-rose-50 text-rose-800',
      ]"
    >
      <CheckCircle2 v-if="feedback.type === 'success'" class="mt-0.5 size-4 shrink-0" />
      <AlertTriangle v-else class="mt-0.5 size-4 shrink-0" />
      <span>{{ feedback.message }}</span>
    </div>

    <template v-if="summary && operationSection === 'dashboard'">
      <div class="grid grid-cols-2 gap-3 xl:grid-cols-6">
        <div class="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
          <div class="flex items-center gap-2 text-xs text-slate-500"><WalletCards class="size-4 text-blue-600" /> {{ t('business.sales') }}</div>
          <p class="mt-2 text-xl font-bold text-slate-900">{{ formatUsd(summary.sales_amount_usd) }}</p>
          <p class="mt-1 text-[11px] text-slate-400">{{ t('business.rechargedCredits', { credits: formatCredits(summary.recharged_credits) }) }}</p>
        </div>
        <div class="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
          <div class="flex items-center gap-2 text-xs text-slate-500"><CircleDollarSign class="size-4 text-emerald-600" /> {{ t('business.recognizedRevenue') }}</div>
          <p class="mt-2 text-xl font-bold text-emerald-600">{{ formatUsd(summary.recognized_revenue_usd) }}</p>
          <p class="mt-1 text-[11px] text-slate-400">{{ t('business.consumedCredits', { credits: formatCredits(summary.charged_credits) }) }}</p>
        </div>
        <div class="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
          <div class="flex items-center gap-2 text-xs text-slate-500"><TrendingDown class="size-4 text-rose-600" /> {{ t('business.cost') }}</div>
          <p class="mt-2 text-xl font-bold text-rose-600">{{ formatUsd(summary.cost_usd) }}</p>
          <p class="mt-1 text-[11px] text-slate-400">{{ t('business.requestCount', { count: summary.requests.toLocaleString() }) }}</p>
        </div>
        <div class="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
          <div class="flex items-center gap-2 text-xs text-slate-500"><BarChart3 class="size-4 text-violet-600" /> {{ t('business.grossProfit') }}</div>
          <p :class="['mt-2 text-xl font-bold', summary.gross_profit_usd >= 0 ? 'text-emerald-600' : 'text-rose-600']">{{ formatUsd(summary.gross_profit_usd) }}</p>
          <p class="mt-1 text-[11px] text-slate-400">{{ t('business.grossMargin', { percent: formatPercent(summary.gross_margin) }) }}</p>
        </div>
        <div class="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
          <p class="text-xs text-slate-500">{{ t('business.successRequests') }}</p>
          <p class="mt-2 text-xl font-bold text-slate-900">{{ summary.success.toLocaleString() }}</p>
          <p class="mt-1 text-[11px] text-slate-400">{{ t('business.totalRequests', { count: summary.requests.toLocaleString() }) }}</p>
        </div>
        <div class="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
          <p class="text-xs text-slate-500">{{ t('business.currentRange') }}</p>
          <p class="mt-2 text-sm font-semibold text-slate-900">{{ selectedBucket || t('business.allRange') }}</p>
          <button v-if="selectedBucket" class="mt-2 text-xs text-blue-600 hover:underline" @click="resetBucket">{{ t('business.clearSelection') }}</button>
        </div>
      </div>

      <Card class="border-border/60 shadow-sm">
        <CardHeader class="flex flex-row items-center justify-between">
          <CardTitle class="text-base font-medium">{{ t('business.revenueCostTrend') }}</CardTitle>
          <div class="flex items-center gap-3 text-xs text-slate-500">
            <span v-if="selectedBucket">{{ t('business.selectedBucket', { bucket: selectedBucket }) }}</span>
            <button v-if="selectedBucket" class="text-blue-600 hover:underline" @click="resetBucket">{{ t('business.clear') }}</button>
          </div>
        </CardHeader>
        <CardContent>
          <div class="h-[320px] w-full rounded-lg border border-slate-100 bg-white p-4">
            <Line v-if="series.length" :data="businessChartData" :options="businessChartOptions" />
            <div v-else class="flex h-full items-center justify-center text-sm text-slate-500">{{ t('business.noTrendData') }}</div>
          </div>
        </CardContent>
      </Card>
    </template>

    <div v-if="operationSection === 'packages' || operationSection === 'orders'" class="grid gap-5">
        <Card v-if="operationSection === 'packages'" class="border-border/60 shadow-sm">
          <CardHeader class="space-y-4">
            <div class="flex flex-wrap items-center justify-between gap-3">
              <CardTitle class="flex items-center gap-2 text-base font-medium">
                <WalletCards class="size-4" />
                {{ packageManagementTab === 'subscription' ? t('business.subscriptionPlans') : t('business.oneOffPackages') }}
              </CardTitle>
              <div class="inline-flex rounded-lg border border-slate-200 bg-white p-1">
                <button
                  :class="['rounded-md px-3 py-1.5 text-xs', packageManagementTab === 'subscription' ? 'bg-slate-900 text-white' : 'text-slate-500 hover:bg-slate-50']"
                  @click="packageManagementTab = 'subscription'"
                >
                  {{ t('business.subscriptionPlans') }}
                </button>
                <button
                  :class="['rounded-md px-3 py-1.5 text-xs', packageManagementTab === 'one_off' ? 'bg-slate-900 text-white' : 'text-slate-500 hover:bg-slate-50']"
                  @click="packageManagementTab = 'one_off'"
                >
                  {{ t('business.oneOffPackages') }}
                </button>
              </div>
              <Button v-if="packageManagementTab === 'subscription'" size="sm" @click="openCreatePlanDialog">
                <Plus class="mr-2 size-4" />
                {{ t('business.newSubscriptionPlan') }}
              </Button>
              <Button v-else size="sm" @click="openCreatePackageDialog">
                <Plus class="mr-2 size-4" />
                {{ t('business.newPackage') }}
              </Button>
            </div>
          </CardHeader>
          <CardContent>
            <div v-if="packageManagementTab === 'subscription'" class="space-y-5">
              <div class="rounded-lg border border-slate-200 bg-slate-50/60 p-4">
                <div class="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <div class="text-sm font-medium text-slate-900">{{ t('business.tierManagement') }}</div>
                    <p class="mt-1 text-xs text-slate-500">{{ t('business.tierManagementDescription') }}</p>
                  </div>
                  <Button variant="outline" size="sm" @click="openCreateTierDialog">
                    <Plus class="mr-2 size-4" />
                    {{ t('business.newTier') }}
                  </Button>
                </div>
                <div class="mt-4 grid gap-3 md:grid-cols-3">
                  <div v-for="tier in membershipTiers" :key="tier.id" class="rounded-lg border border-slate-200 bg-white p-3">
                    <div class="flex items-start justify-between gap-2">
                      <div class="min-w-0">
                        <div class="flex items-center gap-2">
                          <span class="font-medium text-slate-950">{{ tier.name }}</span>
                          <span v-if="tier.badge" class="rounded-full bg-blue-50 px-2 py-0.5 text-[11px] font-medium text-blue-700">{{ tier.badge }}</span>
                        </div>
                        <div class="mt-1 font-mono text-xs text-slate-500">{{ tier.code }}</div>
                      </div>
                      <span :class="['shrink-0 rounded-full px-2 py-0.5 text-[11px]', tier.is_active ? 'bg-emerald-100 text-emerald-700' : 'bg-slate-100 text-slate-600']">
                        {{ tier.is_active ? t('common.active') : t('common.disabled') }}
                      </span>
                    </div>
                    <p v-if="tier.description" class="mt-2 line-clamp-2 text-xs text-slate-500">{{ tier.description }}</p>
                    <div class="mt-3 grid grid-cols-2 gap-2 text-xs text-slate-500">
                      <span>{{ t('business.annualDiscount') }} {{ tier.annual_discount_percent }}%</span>
                      <span>{{ t('business.activityDiscount') }} {{ tier.activity_discount_percent }}%</span>
                    </div>
                    <div class="mt-3 flex justify-end gap-2">
                      <Button variant="secondary" size="sm" @click="openEditTierDialog(tier)">
                        <PencilLine class="mr-2 size-4" />
                        {{ t('common.edit') }}
                      </Button>
                      <Button variant="outline" size="sm" class="text-destructive hover:text-destructive" @click="openTierDeleteConfirm(tier)">
                        <CircleX class="mr-2 size-4" />
                        {{ t('common.delete') }}
                      </Button>
                    </div>
                  </div>
                </div>
              </div>

              <div class="w-full overflow-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>{{ t('common.name') }}</TableHead>
                    <TableHead>{{ t('business.billingInterval') }}</TableHead>
                    <TableHead>{{ t('business.price') }}</TableHead>
                    <TableHead>{{ t('business.benefits') }}</TableHead>
                    <TableHead>{{ t('common.status') }}</TableHead>
                    <TableHead class="text-right">{{ t('common.actions') }}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  <TableRow v-for="group in billingPlanGroups" :key="group.key">
                    <TableCell>
                      <div class="flex items-center gap-2">
                        <span class="font-medium text-slate-900">{{ group.tierName }}</span>
                        <span v-if="group.badge" class="rounded-full bg-blue-50 px-2 py-0.5 text-[11px] font-medium text-blue-700">{{ group.badge }}</span>
                        <span v-if="group.highlighted" class="rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-700">{{ t('business.highlighted') }}</span>
                      </div>
                      <div class="mt-1 font-mono text-xs text-slate-500">{{ group.key }}</div>
                      <div v-if="group.description" class="mt-1 max-w-[260px] truncate text-xs text-slate-500">{{ group.description }}</div>
                    </TableCell>
                    <TableCell>
                      <div class="flex flex-wrap gap-1.5">
                        <span v-for="plan in group.plans" :key="plan.id" class="rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-700">
                          {{ planIntervalLabel(plan) }}
                        </span>
                      </div>
                    </TableCell>
                    <TableCell>
                      <div class="space-y-1 font-mono text-xs">
                        <div v-for="plan in group.plans" :key="plan.id">
                          {{ planIntervalLabel(plan) }}: {{ formatMoney(plan.price_amount, plan.price_currency) }}
                        </div>
                      </div>
                    </TableCell>
                    <TableCell>
                      <div class="space-y-1 text-xs text-slate-500">
                        <div v-for="plan in group.plans" :key="plan.id">
                          {{ planIntervalLabel(plan) }}: {{ formatCredits(plan.monthly_credits) }} {{ t('business.monthlyCredits') }}
                        </div>
                        <div v-if="group.plans[0]?.benefits?.length" class="pt-1 text-slate-400">
                          {{ group.plans[0].benefits.slice(0, 2).join(' / ') }}
                        </div>
                      </div>
                    </TableCell>
                    <TableCell>
                      <div class="flex flex-wrap gap-1.5">
                        <span
                          v-for="plan in group.plans"
                          :key="plan.id"
                          :class="['inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium', plan.is_active ? 'bg-emerald-100 text-emerald-700' : 'bg-slate-100 text-slate-600']"
                        >
                          <span :class="['size-1.5 rounded-full', plan.is_active ? 'bg-emerald-500' : 'bg-slate-400']" />
                          {{ planIntervalLabel(plan) }} {{ plan.is_active ? t('common.active') : t('common.disabled') }}
                        </span>
                      </div>
                    </TableCell>
                    <TableCell class="text-right">
                      <div class="flex justify-end gap-2">
                        <Button v-if="editableMonthlyPlan(group.plans)" variant="secondary" size="sm" @click="openEditPlanDialog(editableMonthlyPlan(group.plans)!)">
                          <PencilLine class="mr-2 size-4" />
                          {{ t('common.edit') }}
                        </Button>
                        <Button v-if="editableMonthlyPlan(group.plans)" variant="outline" size="sm" class="text-destructive hover:text-destructive" @click="openPlanDeleteConfirm(editableMonthlyPlan(group.plans)!)">
                          <CircleX class="mr-2 size-4" />
                          {{ t('common.delete') }}
                        </Button>
                      </div>
                    </TableCell>
                  </TableRow>
                  <TableRow v-if="!billingPlanGroups.length">
                    <TableCell colspan="6" class="py-12 text-center text-sm text-slate-500">
                      {{ isBillingLoading ? t('business.loadingPackages') : t('business.noSubscriptionPlans') }}
                    </TableCell>
                  </TableRow>
                </TableBody>
              </Table>
              </div>
            </div>
            <div v-else class="w-full overflow-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>{{ t('common.name') }}</TableHead>
                    <TableHead>{{ t('business.price') }}</TableHead>
                    <TableHead>{{ t('business.benefits') }}</TableHead>
                    <TableHead>{{ t('common.status') }}</TableHead>
                    <TableHead class="text-right">{{ t('common.actions') }}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  <TableRow v-for="pkg in creditPackages" :key="pkg.id">
                    <TableCell>
                      <div class="font-medium text-slate-900">{{ pkg.name }}</div>
                      <div v-if="pkg.description" class="mt-1 max-w-[220px] truncate text-xs text-slate-500">{{ pkg.description }}</div>
                    </TableCell>
                    <TableCell class="font-mono text-sm">{{ formatMoney(pkg.price_amount, pkg.price_currency) }}</TableCell>
                    <TableCell class="min-w-[190px] text-xs text-slate-500">{{ packageBenefits(pkg) }}</TableCell>
                    <TableCell>
                      <button
                        :class="[
                          'inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium transition-colors',
                          pkg.is_active
                            ? 'bg-emerald-100 text-emerald-700 hover:bg-emerald-200'
                            : 'bg-slate-100 text-slate-600 hover:bg-slate-200',
                        ]"
                        :disabled="orderActionId === pkg.id"
                        @click="openPackageStatusConfirm(pkg)"
                      >
                        <span :class="['size-1.5 rounded-full', pkg.is_active ? 'bg-emerald-500' : 'bg-slate-400']" />
                        {{ pkg.is_active ? t('common.active') : t('common.disabled') }}
                      </button>
                    </TableCell>
                    <TableCell class="text-right">
                      <Button variant="secondary" size="sm" @click="openEditPackageDialog(pkg)">
                        <PencilLine class="mr-2 size-4" />
                        {{ t('common.edit') }}
                      </Button>
                    </TableCell>
                  </TableRow>
                  <TableRow v-if="!creditPackages.length">
                    <TableCell colspan="5" class="py-12 text-center text-sm text-slate-500">
                      {{ isBillingLoading ? t('business.loadingPackages') : t('business.noCreditPackages') }}
                    </TableCell>
                  </TableRow>
                </TableBody>
              </Table>
            </div>
          </CardContent>
        </Card>

        <Card v-if="operationSection === 'orders'" class="border-border/60 shadow-sm">
          <CardHeader class="space-y-4">
            <div class="flex flex-wrap items-center justify-between gap-3">
              <CardTitle class="flex items-center gap-2 text-base font-medium">
                <ReceiptText class="size-4" />
                {{ t('business.rechargeOrders') }}
              </CardTitle>
              <div class="flex flex-wrap items-center gap-2">
                <Input
                  v-model="orderUserFilter"
                  class="h-9 w-[180px]"
                  :placeholder="t('business.filterUserId')"
                  @keyup.enter="fetchBillingManagement"
                />
                <Input
                  v-model="orderSearch"
                  class="h-9 w-[220px]"
                  :placeholder="t('business.searchOrders')"
                />
                <Select v-model="orderStatusFilter" @update:model-value="fetchBillingManagement">
                  <SelectTrigger class="h-9 w-[150px]">
                    <SelectValue :placeholder="t('common.status')" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="all">{{ t('common.all') }}</SelectItem>
                    <SelectItem value="pending">{{ t('business.orderStatus.pending') }}</SelectItem>
                    <SelectItem value="paid">{{ t('business.orderStatus.paid') }}</SelectItem>
                    <SelectItem value="granted">{{ t('business.orderStatus.granted') }}</SelectItem>
                    <SelectItem value="cancelled">{{ t('business.orderStatus.cancelled') }}</SelectItem>
                    <SelectItem value="expired">{{ t('business.orderStatus.expired') }}</SelectItem>
                  </SelectContent>
                </Select>
                <Button variant="outline" size="sm" :disabled="isBillingLoading" @click="fetchBillingManagement">
                  <RefreshCw class="mr-2 size-3.5" />
                  {{ t('business.reload') }}
                </Button>
              </div>
            </div>
          </CardHeader>
          <CardContent>
            <div class="w-full overflow-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>{{ t('business.order') }}</TableHead>
                    <TableHead>{{ t('common.user') }}</TableHead>
                    <TableHead>{{ t('business.package') }}</TableHead>
                    <TableHead>{{ t('business.amount') }}</TableHead>
                    <TableHead>{{ t('common.status') }}</TableHead>
                    <TableHead>{{ t('common.createdAt') }}</TableHead>
                    <TableHead>{{ t('business.expiresAt') }}</TableHead>
                    <TableHead class="text-right">{{ t('common.actions') }}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  <TableRow v-for="order in filteredRechargeOrders" :key="order.id">
                    <TableCell class="font-mono text-xs">{{ order.order_no }}</TableCell>
                    <TableCell>
                      <div class="text-sm font-medium">{{ order.username || order.user_id }}</div>
                      <div v-if="order.payment_trade_no" class="mt-1 font-mono text-[11px] text-slate-500">{{ order.payment_trade_no }}</div>
                    </TableCell>
                    <TableCell>
                      <div class="text-sm font-medium">{{ order.package_name }}</div>
                      <div class="text-xs text-slate-500">{{ packageBenefits(order) }}</div>
                    </TableCell>
                    <TableCell class="font-mono text-sm">{{ formatMoney(order.price_amount, order.price_currency) }}</TableCell>
                    <TableCell>
                      <span :class="['inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium', orderStatusStyle(order.status)]">
                        {{ translatedOption('business.orderStatus', order.status) }}
                      </span>
                    </TableCell>
                    <TableCell class="whitespace-nowrap text-xs text-slate-500">{{ formatTime(order.created_at) }}</TableCell>
                    <TableCell class="whitespace-nowrap text-xs text-slate-500">{{ formatTime(order.expires_at) }}</TableCell>
                    <TableCell class="text-right">
                      <div class="flex justify-end gap-2">
                        <Button
                          variant="secondary"
                          size="sm"
                          :disabled="order.status !== 'pending' || orderActionId === order.id"
                          @click="handleMarkPaid(order)"
                        >
                          <CheckCircle2 class="mr-2 size-4" />
                          {{ t('business.markPaid') }}
                        </Button>
                        <Button
                          variant="outline"
                          size="sm"
                          class="text-destructive hover:text-destructive"
                          :disabled="order.status !== 'pending' || orderActionId === order.id"
                          @click="handleCancelOrder(order)"
                        >
                          <CircleX class="mr-2 size-4" />
                          {{ t('business.cancelOrder') }}
                        </Button>
                      </div>
                    </TableCell>
                  </TableRow>
                  <TableRow v-if="!filteredRechargeOrders.length">
                    <TableCell colspan="8" class="py-12 text-center text-sm text-slate-500">
                      {{ isBillingLoading ? t('business.loadingOrders') : t('business.noRechargeOrders') }}
                    </TableCell>
                  </TableRow>
                </TableBody>
              </Table>
            </div>
          </CardContent>
        </Card>
    </div>

    <template v-if="summary && operationSection === 'ledger'">
      <div class="grid gap-5 xl:grid-cols-[minmax(0,2fr)_minmax(360px,1fr)]">
        <Card class="border-border/60 shadow-sm">
          <CardHeader class="space-y-4">
            <div class="flex flex-wrap items-center justify-between gap-3">
              <CardTitle class="text-base font-medium">{{ t('business.usageDetail') }}</CardTitle>
              <div class="flex items-center gap-2">
                <Input v-model="modelFilter" class="h-9 w-[220px]" :placeholder="t('business.filterModel')" @keyup.enter="fetchDetails" />
                <button :class="['h-9 rounded-md border px-3 text-xs', lossOnly ? 'border-rose-200 bg-rose-50 text-rose-700' : 'border-slate-200 bg-white text-slate-500']" @click="lossOnly = !lossOnly; fetchDetails()">{{ t('business.lossOnly') }}</button>
                <Button variant="outline" size="sm" @click="fetchDetails">{{ t('business.filter') }}</Button>
              </div>
            </div>
            <p class="text-xs text-slate-500">{{ t('business.recordCount', { count: usageTotal.toLocaleString() }) }}</p>
          </CardHeader>
          <CardContent>
            <div class="w-full overflow-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>{{ t('business.time') }}</TableHead>
                    <TableHead>{{ t('business.user') }}</TableHead>
                    <TableHead>{{ t('business.model') }}</TableHead>
                    <TableHead>{{ t('business.credits') }}</TableHead>
                    <TableHead>{{ t('business.revenue') }}</TableHead>
                    <TableHead>{{ t('business.costLabel') }}</TableHead>
                    <TableHead>{{ t('business.profit') }}</TableHead>
                    <TableHead>{{ t('business.status') }}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  <TableRow v-for="log in usageRecords" :key="log.id">
                    <TableCell class="whitespace-nowrap text-xs text-slate-500">{{ formatTime(log.created_at) }}</TableCell>
                    <TableCell class="text-sm">{{ log.username || '-' }}</TableCell>
                    <TableCell class="font-mono text-xs">{{ formatRoutedModel(log) || '-' }}</TableCell>
                    <TableCell class="font-mono text-xs">{{ formatCredits(log.charged_credits) }}</TableCell>
                    <TableCell class="font-mono text-xs">{{ formatUsd(log.revenue_amount_usd) }}</TableCell>
                    <TableCell class="font-mono text-xs">{{ formatUsd(log.total_cost_usd) }}</TableCell>
                    <TableCell :class="['font-mono text-xs', Number(log.gross_profit_usd || 0) >= 0 ? 'text-emerald-600' : 'text-rose-600']">{{ formatUsd(log.gross_profit_usd) }}</TableCell>
                    <TableCell><Badge variant="outline" class="font-mono text-xs">{{ log.charge_mode || log.status_code }}</Badge></TableCell>
                  </TableRow>
                  <TableRow v-if="!usageRecords.length">
                    <TableCell colspan="8" class="py-12 text-center text-sm text-slate-500">{{ t('business.noUsageData') }}</TableCell>
                  </TableRow>
                </TableBody>
              </Table>
            </div>
          </CardContent>
        </Card>

        <Card class="border-border/60 shadow-sm">
          <CardHeader>
            <CardTitle class="text-base font-medium">{{ t('business.revenueDetail') }}</CardTitle>
            <p class="text-xs text-slate-500">{{ t('business.recordCount', { count: revenueTotal.toLocaleString() }) }}</p>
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
                  <span>{{ t('business.creditsAmount', { amount: formatCredits(tx.amount) }) }}</span>
                  <span>{{ tx.payment_provider || '-' }}</span>
                  <span>{{ tx.payment_currency || '-' }} {{ tx.payment_amount }}</span>
                  <span>{{ tx.payment_status || '-' }}</span>
                </div>
              </div>
              <div v-if="!revenueRecords.length" class="py-12 text-center text-sm text-slate-500">{{ t('business.noRevenueData') }}</div>
            </div>
          </CardContent>
        </Card>
      </div>
    </template>

    <Dialog v-model:open="isPlanDialogOpen">
      <DialogContent class="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{{ editingPlan ? t('business.editSubscriptionPlan') : t('business.newSubscriptionPlan') }}</DialogTitle>
          <DialogDescription>
            {{ t('business.subscriptionPlanDialogDescription') }}
          </DialogDescription>
        </DialogHeader>

        <div class="grid gap-4 py-2">
          <div class="space-y-2">
            <Label>{{ t('business.selectTier') }}</Label>
            <Select v-model="planForm.plan_code">
              <SelectTrigger>
                <SelectValue :placeholder="t('business.selectTier')" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem v-for="tier in membershipTiers" :key="tier.code" :value="tier.code">
                  {{ tier.name }}
                </SelectItem>
              </SelectContent>
            </Select>
          </div>

          <div class="grid gap-3 sm:grid-cols-3">
            <div class="space-y-2">
              <Label for="plan-price">{{ t('business.monthlyPrice') }}</Label>
              <Input id="plan-price" v-model="planForm.price_amount" type="number" min="0" step="0.01" placeholder="19.00" />
            </div>
            <div class="space-y-2">
              <Label for="plan-monthly-credits">{{ t('business.monthlyCredits') }}</Label>
              <Input id="plan-monthly-credits" v-model="planForm.monthly_credits" type="number" min="0" step="0.0001" placeholder="1000" />
            </div>
            <div class="space-y-2">
              <Label for="plan-sort">{{ t('business.sortOrder') }}</Label>
              <Input id="plan-sort" v-model="planForm.sort_order" type="number" step="1" placeholder="0" />
            </div>
          </div>

          <button
            type="button"
            :class="[
              'inline-flex w-fit items-center gap-2 rounded-full px-3 py-1.5 text-xs font-medium transition-colors',
              planForm.is_active ? 'bg-emerald-100 text-emerald-700' : 'bg-slate-100 text-slate-600',
            ]"
            @click="planForm.is_active = !planForm.is_active"
          >
            <span :class="['size-1.5 rounded-full', planForm.is_active ? 'bg-emerald-500' : 'bg-slate-400']" />
            {{ planForm.is_active ? t('business.activeOnStorefront') : t('business.hiddenFromStorefront') }}
          </button>
        </div>

        <DialogFooter>
          <Button variant="secondary" @click="isPlanDialogOpen = false">{{ t('common.cancel') }}</Button>
          <Button :disabled="isSubmittingPlan" @click="submitPlanForm">
            <LoaderCircle v-if="isSubmittingPlan" class="mr-2 size-4 animate-spin" />
            {{ editingPlan ? t('common.saveChanges') : t('business.createPackage') }}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <Dialog v-model:open="isTierDialogOpen">
      <DialogContent class="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{{ editingTier ? t('business.editTier') : t('business.newTier') }}</DialogTitle>
          <DialogDescription>
            {{ t('business.tierDialogDescription') }}
          </DialogDescription>
        </DialogHeader>

        <div class="grid gap-4 py-2">
          <div class="grid gap-3 sm:grid-cols-2">
            <div class="space-y-2">
              <Label for="tier-code">{{ t('business.tierCode') }}</Label>
              <Input id="tier-code" v-model="tierForm.code" class="font-mono text-xs" placeholder="plus" />
            </div>
            <div class="space-y-2">
              <Label for="tier-name-input">{{ t('business.tierName') }}</Label>
              <Input id="tier-name-input" v-model="tierForm.name" placeholder="Plus" />
            </div>
          </div>

          <div class="grid gap-3 sm:grid-cols-2">
            <div class="space-y-2">
              <Label for="tier-badge">{{ t('business.badge') }}</Label>
              <Input id="tier-badge" v-model="tierForm.badge" :placeholder="t('business.badgePlaceholder')" />
            </div>
            <div class="space-y-2">
              <Label for="tier-sort">{{ t('business.sortOrder') }}</Label>
              <Input id="tier-sort" v-model="tierForm.sort_order" type="number" step="1" placeholder="0" />
            </div>
          </div>

          <div class="space-y-2">
            <Label for="tier-description">{{ t('business.packageDescription') }}</Label>
            <Textarea id="tier-description" v-model="tierForm.description" rows="2" :placeholder="t('business.packageDescriptionPlaceholder')" />
          </div>

          <div class="space-y-2">
            <Label for="tier-benefits">{{ t('business.benefits') }}</Label>
            <Textarea id="tier-benefits" v-model="tierForm.benefits_text" rows="4" :placeholder="t('business.benefitsPlaceholder')" />
          </div>

          <div class="grid gap-3 sm:grid-cols-2">
            <div class="space-y-2">
              <Label for="tier-annual-discount">{{ t('business.annualDiscount') }}</Label>
              <Input id="tier-annual-discount" v-model="tierForm.annual_discount_percent" type="number" min="0" max="100" step="0.01" placeholder="16.67" />
            </div>
            <div class="space-y-2">
              <Label for="tier-activity-discount">{{ t('business.activityDiscount') }}</Label>
              <Input id="tier-activity-discount" v-model="tierForm.activity_discount_percent" type="number" min="0" max="100" step="0.01" placeholder="0" />
            </div>
          </div>

          <div class="flex flex-wrap gap-2">
            <button
              type="button"
              :class="[
                'inline-flex w-fit items-center gap-2 rounded-full px-3 py-1.5 text-xs font-medium transition-colors',
                tierForm.is_active ? 'bg-emerald-100 text-emerald-700' : 'bg-slate-100 text-slate-600',
              ]"
              @click="tierForm.is_active = !tierForm.is_active"
            >
              <span :class="['size-1.5 rounded-full', tierForm.is_active ? 'bg-emerald-500' : 'bg-slate-400']" />
              {{ tierForm.is_active ? t('common.active') : t('common.disabled') }}
            </button>
            <button
              type="button"
              :class="[
                'inline-flex w-fit items-center gap-2 rounded-full px-3 py-1.5 text-xs font-medium transition-colors',
                tierForm.highlighted ? 'bg-amber-100 text-amber-700' : 'bg-slate-100 text-slate-600',
              ]"
              @click="tierForm.highlighted = !tierForm.highlighted"
            >
              <span :class="['size-1.5 rounded-full', tierForm.highlighted ? 'bg-amber-500' : 'bg-slate-400']" />
              {{ tierForm.highlighted ? t('business.highlighted') : t('business.notHighlighted') }}
            </button>
          </div>
        </div>

        <DialogFooter>
          <Button variant="secondary" @click="isTierDialogOpen = false">{{ t('common.cancel') }}</Button>
          <Button :disabled="isSubmittingTier" @click="submitTierForm">
            <LoaderCircle v-if="isSubmittingTier" class="mr-2 size-4 animate-spin" />
            {{ editingTier ? t('common.saveChanges') : t('business.createTier') }}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <Dialog v-model:open="isPackageDialogOpen">
      <DialogContent class="sm:max-w-2xl" @pointerDownOutside="onDialogPointerDownOutside" @interactOutside="onDialogPointerDownOutside">
        <DialogHeader>
          <DialogTitle>{{ editingPackage ? t('business.editPackage') : t('business.newCreditPackage') }}</DialogTitle>
          <DialogDescription>
            {{ t('business.packageDialogDescription') }}
          </DialogDescription>
        </DialogHeader>

        <div class="grid gap-4 py-2">
          <div class="grid gap-3 sm:grid-cols-2">
            <div class="space-y-2">
              <Label for="package-name">{{ t('common.name') }}</Label>
              <Input id="package-name" v-model="packageForm.name" :placeholder="t('business.packageNamePlaceholder')" />
            </div>
            <div class="space-y-2">
              <Label for="package-sort-top">{{ t('business.sortOrder') }}</Label>
              <Input id="package-sort-top" v-model="packageForm.sort_order" type="number" step="1" placeholder="0" />
            </div>
          </div>

          <div class="space-y-2">
            <Label for="package-description">{{ t('business.packageDescription') }}</Label>
            <Textarea id="package-description" v-model="packageForm.description" rows="3" :placeholder="t('business.packageDescriptionPlaceholder')" />
          </div>

          <div class="grid gap-3 sm:grid-cols-2">
            <div class="space-y-2">
              <Label for="package-price">{{ t('business.price') }}</Label>
              <Input id="package-price" v-model="packageForm.price_amount" type="number" min="0" step="0.01" placeholder="9.99" />
            </div>
            <div class="space-y-2">
              <Label for="package-currency">{{ t('business.currency') }}</Label>
              <Select v-model="packageForm.price_currency">
                <SelectTrigger id="package-currency">
                  <SelectValue :placeholder="t('business.currency')" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem v-for="currency in currencyOptions" :key="currency.value" :value="currency.value">
                    {{ currency.label }}
                  </SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>

          <div class="grid gap-3 sm:grid-cols-2">
            <div class="space-y-2">
              <Label for="package-credits">{{ t('business.creditAmount') }}</Label>
              <Input id="package-credits" v-model="packageForm.credit_amount" type="number" min="0" step="0.0001" placeholder="100" />
            </div>
            <div class="space-y-2">
              <Label for="package-requests">{{ t('business.requestQuota') }}</Label>
              <Input id="package-requests" v-model="packageForm.request_count" type="number" min="0" step="1" placeholder="1000" />
            </div>
          </div>

          <div class="grid gap-3 sm:grid-cols-2">
            <div class="space-y-2">
              <Label>{{ t('business.modelScope') }}</Label>
              <div class="relative">
                <button
                  type="button"
                  class="flex h-9 w-full items-center justify-between rounded-md border border-slate-200 bg-white px-3 py-2 text-sm ring-offset-white focus:outline-none focus:ring-2 focus:ring-slate-950 focus:ring-offset-2"
                  @click.stop="isModelDropdownOpen = !isModelDropdownOpen"
                >
                  <span class="truncate">{{ scopeDisplayName(packageForm.model_scope) }}</span>
                  <svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" class="ml-2 shrink-0 opacity-50"><path d="m6 9 6 6 6-6"/></svg>
                </button>
                <!-- Invisible backdrop to close dropdown when clicking outside -->
                <div v-if="isModelDropdownOpen" class="fixed inset-0 z-40" @click="isModelDropdownOpen = false" />
                <div v-if="isModelDropdownOpen" class="model-scope-dropdown absolute left-0 top-full z-50 mt-1 w-full min-w-[280px] rounded-md border border-slate-200 bg-white p-0 shadow-lg" @click.stop>
                  <div class="flex items-center gap-2 border-b border-slate-100 px-3 py-2">
                    <input
                      type="text"
                      :value="modelSearchQuery"
                      class="h-7 flex-1 rounded border border-slate-200 px-2 text-xs outline-none focus:border-violet-400"
                      :placeholder="t('business.searchModels')"
                      @input="modelSearchQuery = ($event.target as HTMLInputElement).value"
                      @click.stop
                      @keydown.stop
                    />
                    <button
                      type="button"
                      :class="[
                        'shrink-0 rounded px-2 py-1 text-xs font-medium transition-colors',
                        isAllModelsSelected ? 'bg-violet-100 text-violet-700' : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                      ]"
                      @click="toggleAllModels"
                    >
                      {{ isAllModelsSelected ? t('business.deselectAll') : t('business.selectAll') }}
                    </button>
                  </div>
                  <div class="max-h-[240px] overflow-y-auto p-1">
                    <label
                      v-for="model in filteredModels"
                      :key="model.model_id"
                      class="flex cursor-pointer items-center gap-2 rounded px-2 py-1.5 text-sm hover:bg-slate-50"
                    >
                      <input
                        type="checkbox"
                        :checked="selectedModelIds.has(model.model_id)"
                        class="size-3.5 rounded border-slate-300 text-violet-600 focus:ring-violet-500"
                        @click.stop
                        @change="toggleModel(model.model_id)"
                      />
                      <span class="font-mono text-xs text-slate-700">{{ model.model_id }}</span>
                      <span v-if="model.display_name && model.display_name !== model.model_id" class="text-xs text-slate-400">{{ model.display_name }}</span>
                    </label>
                    <div v-if="!filteredModels.length" class="px-2 py-3 text-center text-xs text-slate-400">
                      {{ modelSearchQuery ? t('business.noMatchingModels') : t('business.noModelsAvailable') }}
                    </div>
                  </div>
                </div>
              </div>
            </div>
            <div class="space-y-2">
              <Label for="package-valid-days">{{ t('business.validDays') }}</Label>
              <Input id="package-valid-days" v-model="packageForm.valid_days" type="number" min="1" step="1" :placeholder="t('business.validDaysPlaceholder')" />
            </div>
          </div>

          <button
            type="button"
            :class="[
              'inline-flex w-fit items-center gap-2 rounded-full px-3 py-1.5 text-xs font-medium transition-colors',
              packageForm.is_active ? 'bg-emerald-100 text-emerald-700' : 'bg-slate-100 text-slate-600',
            ]"
            @click="packageForm.is_active = !packageForm.is_active"
          >
            <span :class="['size-1.5 rounded-full', packageForm.is_active ? 'bg-emerald-500' : 'bg-slate-400']" />
            {{ packageForm.is_active ? t('business.activeOnStorefront') : t('business.hiddenFromStorefront') }}
          </button>
        </div>

        <DialogFooter>
          <Button variant="secondary" @click="isPackageDialogOpen = false">{{ t('common.cancel') }}</Button>
          <Button :disabled="isSubmittingPackage" @click="submitPackageForm">
            <LoaderCircle v-if="isSubmittingPackage" class="mr-2 size-4 animate-spin" />
            {{ editingPackage ? t('common.saveChanges') : t('business.createPackage') }}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <ConfirmDialog
      :open="!!packageStatusTarget"
      :title="t('business.togglePackageTitle')"
      :description="t('business.togglePackageDescription', { name: packageStatusTarget?.name, action: packageStatusTarget?.is_active ? t('common.disable') : t('common.enable') })"
      :confirm-label="packageStatusTarget?.is_active ? t('common.disable') : t('common.enable')"
      :cancel-label="t('common.cancel')"
      :loading="!!packageStatusTarget && orderActionId === packageStatusTarget.id"
      @confirm="togglePackageStatus"
      @cancel="packageStatusTarget = null"
    />
    <ConfirmDialog
      :open="!!planDeleteTarget"
      :title="t('business.deletePlanTitle')"
      :description="t('business.deletePlanDescription', { name: planDeleteTarget?.name })"
      :confirm-label="t('common.delete')"
      :cancel-label="t('common.cancel')"
      :loading="!!planDeleteTarget && orderActionId === planDeleteTarget.id"
      @confirm="confirmDeletePlan"
      @cancel="planDeleteTarget = null"
    />
    <ConfirmDialog
      :open="!!tierDeleteTarget"
      :title="t('business.deleteTierTitle')"
      :description="t('business.deleteTierDescription', { name: tierDeleteTarget?.name })"
      :confirm-label="t('common.delete')"
      :cancel-label="t('common.cancel')"
      :loading="!!tierDeleteTarget && orderActionId === tierDeleteTarget.id"
      @confirm="confirmDeleteTier"
      @cancel="tierDeleteTarget = null"
    />
  </div>
</template>
