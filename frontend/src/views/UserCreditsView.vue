<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import {
  ArrowUpDown,
  CheckCircle2,
  CircleDollarSign,
  CircleX,
  Clock3,
  Layers3,
  LoaderCircle,
  PackageCheck,
  RefreshCw,
  ShoppingCart,
  TicketCheck,
  TrendingDown,
} from 'lucide-vue-next'
import type { PayOrderResult } from '@/lib/user-api'
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import {
  cancelMyRechargeOrder,
  createMyRechargeOrder,
  getUserDashboard,
  listMyRechargeOrders,
  listMyRequestQuotas,
  listPaymentMethods,
  listUserCreditPackages,
  payMyRechargeOrder,
  type CreditPackage,
  type RechargeOrder,
  type UserDashboardStats,
  type UserRequestQuota,
} from '@/lib/user-api'

const adminBaseUrl = useStorage('soloapi.admin.base-url', '')
const adminToken = useStorage('soloapi.admin.token', '')
const { t, locale } = useI18n()

const dashStats = ref<UserDashboardStats | null>(null)
const quotas = ref<UserRequestQuota[]>([])
const packages = ref<CreditPackage[]>([])
const orders = ref<RechargeOrder[]>([])
const isLoading = ref(false)
const purchasingPackageId = ref<string | null>(null)
const orderActionId = ref<string | null>(null)
const feedback = ref<{ type: 'success' | 'error'; message: string } | null>(null)
const payDialogOrder = ref<RechargeOrder | null>(null)
const payDialogMethods = ref<string[]>([])
const payDialogPayway = ref<string>('wx')
const payDialogLoading = ref(false)
const checkoutState = ref<{
  status: 'creating' | 'opening' | 'waiting' | 'success' | 'error'
  title: string
  description: string
  orderId?: string
  orderNo?: string
} | null>(null)
let checkoutPollTimer: number | null = null

type PackageSort = 'recommended' | 'price_asc' | 'requests_desc' | 'duration_asc' | 'scope_all'
type QuotaSort = 'consume_order' | 'expires_asc' | 'remaining_desc' | 'scope'

const packageSort = ref<PackageSort>('recommended')
const quotaSort = ref<QuotaSort>('consume_order')

const connection = computed(() => ({
  baseUrl: adminBaseUrl.value.trim(),
  token: adminToken.value.trim(),
}))

const activeQuotaCount = computed(() => quotas.value.filter(q => q.status === 'active').length)

const sortedPackages = computed(() => {
  const items = [...packages.value]
  return items.sort((a, b) => {
    if (packageSort.value === 'price_asc') return packagePrice(a) - packagePrice(b)
    if (packageSort.value === 'requests_desc') return b.request_count - a.request_count
    if (packageSort.value === 'duration_asc') return packageDurationDays(a) - packageDurationDays(b)
    if (packageSort.value === 'scope_all') {
      const scopeDelta = Number(!isAllModelScope(a.model_scope)) - Number(!isAllModelScope(b.model_scope))
      if (scopeDelta !== 0) return scopeDelta
    }
    if (a.sort_order !== b.sort_order) return a.sort_order - b.sort_order
    return packagePrice(a) - packagePrice(b)
  })
})

const sortedQuotas = computed(() => {
  const items = [...quotas.value]
  return items.sort((a, b) => {
    if (quotaSort.value === 'remaining_desc') return b.remaining_count - a.remaining_count
    if (quotaSort.value === 'scope') {
      const scopeDelta = scopeDisplayName(a.model_scope).localeCompare(scopeDisplayName(b.model_scope))
      if (scopeDelta !== 0) return scopeDelta
    }
    if (quotaSort.value === 'consume_order' && a.status !== b.status) {
      if (a.status === 'active') return -1
      if (b.status === 'active') return 1
    }
    return quotaExpiryValue(a) - quotaExpiryValue(b)
  })
})

function formatCredits(credits: number): string {
  if (credits >= 10000) return `${(credits / 1000).toFixed(1)}K`
  if (credits >= 100) return credits.toFixed(2)
  if (credits >= 1) return credits.toFixed(3)
  return credits.toFixed(4)
}

function formatTime(ts: number | null): string {
  if (!ts) return '-'
  return new Date(ts * 1000).toLocaleString(locale.value)
}

function packagePrice(pkg: CreditPackage): number {
  return Number(pkg.price_amount || 0)
}

function packageDurationDays(pkg: Pick<CreditPackage, 'valid_days'>): number {
  return pkg.valid_days ?? 999999
}

function normalizedScope(scope: string | null | undefined): string {
  const value = (scope || '*').trim()
  return value || '*'
}

function scopeModels(scope: string | null | undefined): string[] {
  const value = normalizedScope(scope)
  if (value === '*') return []
  return value.split(/[,，\n]+/).map(item => item.trim()).filter(Boolean)
}

function isAllModelScope(scope: string | null | undefined): boolean {
  return normalizedScope(scope) === '*'
}

function scopeTitle(scope: string | null | undefined): string {
  if (isAllModelScope(scope)) return t('user.credits.allModels')
  const models = scopeModels(scope)
  if (models.length <= 1) return t('user.credits.singleModel')
  return t('user.credits.specificModels', { count: models.length })
}

function scopeDetail(scope: string | null | undefined): string {
  const models = scopeModels(scope)
  if (!models.length) return t('user.credits.allModelsDescription')
  const visibleModels = models.slice(0, 3).join(' / ')
  if (models.length > 3) return `${visibleModels} +${models.length - 3}`
  return visibleModels
}

function validityLabel(days: number | null | undefined): string {
  if (!days) return t('user.credits.noExpiry')
  if (days === 1) return t('user.credits.dayPass')
  return t('user.credits.daysUnit', { count: days })
}

function packageDescription(pkg: CreditPackage): string {
  if (pkg.description?.trim()) return pkg.description.trim()
  if (pkg.package_type === 'credit') return t('user.credits.creditPackageHint')
  if (isAllModelScope(pkg.model_scope)) return t('user.credits.allModelQuotaHint')
  return t('user.credits.specificModelQuotaHint')
}

function packageMetricValue(value: string | number | null | undefined): string {
  const numeric = Number(value || 0)
  if (numeric <= 0) return '-'
  return formatCredits(numeric)
}

function packageFeatureRows(pkg: CreditPackage): Array<{ label: string; value: string }> {
  return [
    { label: t('common.credits'), value: packageMetricValue(pkg.credit_amount) },
    { label: t('user.credits.requests'), value: pkg.request_count > 0 ? pkg.request_count.toLocaleString() : '-' },
    { label: t('user.credits.modelScope'), value: scopeTitle(pkg.model_scope) },
    { label: t('user.credits.validity'), value: validityLabel(pkg.valid_days) },
  ]
}

function packageHighlights(pkg: CreditPackage): string[] {
  const items: string[] = []
  if (pkg.request_count > 0) items.push(t('user.credits.quotaAppliesTo', { scope: scopeTitle(pkg.model_scope) }))
  if (Number(pkg.credit_amount || 0) > 0) items.push(t('user.credits.creditAppliesToAllBilling'))
  items.push(t('user.credits.validUntil', { duration: validityLabel(pkg.valid_days) }))
  return items
}

function quotaExpiryValue(q: UserRequestQuota): number {
  return q.expires_at ?? Number.MAX_SAFE_INTEGER
}

function usagePercent(q: UserRequestQuota): number {
  if (q.total_count <= 0) return 0
  return Math.round((q.used_count / q.total_count) * 100)
}

function quotaStatusStyle(status: string): string {
  if (status === 'active') return 'bg-emerald-100 text-emerald-700'
  if (status === 'depleted' || status === 'disabled') return 'bg-slate-100 text-slate-600'
  if (status === 'expired') return 'bg-rose-100 text-rose-700'
  return 'bg-amber-100 text-amber-700'
}

function quotaStatusLabel(status: string): string {
  if (status === 'active') return t('user.credits.active')
  if (status === 'depleted') return t('user.credits.depleted')
  if (status === 'disabled') return t('user.credits.disabled')
  if (status === 'expired') return t('user.credits.expired')
  return t('user.credits.upcoming')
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
  if (pkg.request_count > 0) parts.push(t('user.credits.requestsUnit', { count: pkg.request_count.toLocaleString() }))
  return parts.join(' + ') || '-'
}

function orderStatusStyle(status: string): string {
  if (status === 'granted') return 'bg-emerald-100 text-emerald-700'
  if (status === 'paid') return 'bg-blue-100 text-blue-700'
  if (status === 'cancelled' || status === 'expired') return 'bg-rose-100 text-rose-700'
  return 'bg-amber-100 text-amber-700'
}

function orderStatusLabel(status: string): string {
  const key = `user.credits.orderStatus.${status}`
  const label = t(key)
  return label === key ? status : label
}

function setFeedback(type: 'success' | 'error', message: string) {
  feedback.value = { type, message }
}

function quotaPackageName(q: { notes: string | null }): string {
  if (!q.notes) return ''
  const colonIdx = q.notes.indexOf(': ')
  if (colonIdx === -1) return ''
  return q.notes.slice(colonIdx + 2).trim()
}

function scopeDisplayName(scope: string): string {
  if (isAllModelScope(scope)) return t('user.credits.allModels')
  return scope
}

async function fetchDashboard() {
  try {
    dashStats.value = await getUserDashboard(connection.value)
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  }
}

async function fetchQuotas() {
  isLoading.value = true
  try {
    quotas.value = await listMyRequestQuotas(connection.value)
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    isLoading.value = false
  }
}

async function fetchRechargeData() {
  try {
    const [packageRows, orderRows] = await Promise.all([
      listUserCreditPackages(connection.value),
      listMyRechargeOrders(connection.value),
    ])
    packages.value = packageRows
    orders.value = orderRows
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  }
}

function upsertOrder(order: RechargeOrder) {
  orders.value = [order, ...orders.value.filter(item => item.id !== order.id)]
}

function clearCheckoutPoll() {
  if (checkoutPollTimer !== null) {
    window.clearInterval(checkoutPollTimer)
    checkoutPollTimer = null
  }
}

function writePaymentWindowMessage(target: Window, message: string) {
  target.document.open()
  target.document.write('<!doctype html><html><head><title>SoloAPI Payment</title><style>body{font-family:system-ui,sans-serif;margin:0;display:grid;min-height:100vh;place-items:center;background:#f8fafc;color:#0f172a}main{max-width:360px;padding:32px;text-align:center}p{color:#64748b}</style></head><body><main><h1>SoloAPI</h1><p></p></main></body></html>')
  target.document.close()
  const messageEl = target.document.querySelector('p')
  if (messageEl) messageEl.textContent = message
}

function openPaymentResult(result: PayOrderResult, target: Window) {
  if (result.pay_url) {
    target.location.href = result.pay_url
    return
  }
  if (result.pay_html) {
    target.document.open()
    target.document.write(result.pay_html)
    target.document.close()
    return
  }
  throw new Error(t('user.credits.noPaymentMethods'))
}

function startCheckoutPolling(orderId: string) {
  clearCheckoutPoll()
  let attempts = 0
  checkoutPollTimer = window.setInterval(async () => {
    attempts += 1
    try {
      const updatedOrders = await listMyRechargeOrders(connection.value)
      orders.value = updatedOrders
      const updated = updatedOrders.find(o => o.id === orderId)
      if (!updated) return
      if (updated.status === 'granted') {
        checkoutState.value = {
          status: 'success',
          title: t('user.credits.paymentCompletedTitle'),
          description: t('user.credits.paymentCompletedDescription', { order: updated.order_no }),
          orderId: updated.id,
          orderNo: updated.order_no,
        }
        clearCheckoutPoll()
        fetchDashboard()
        fetchQuotas()
        return
      }
      if (updated.status === 'cancelled' || updated.status === 'expired') {
        checkoutState.value = {
          status: 'error',
          title: orderStatusLabel(updated.status),
          description: t('user.credits.orderCancelled', { order: updated.order_no }),
          orderId: updated.id,
          orderNo: updated.order_no,
        }
        clearCheckoutPoll()
      }
      if (attempts >= 60 && checkoutState.value?.status === 'waiting') {
        checkoutState.value = {
          ...checkoutState.value,
          description: t('user.credits.paymentStillWaiting'),
        }
        clearCheckoutPoll()
      }
    } catch {
      // Keep waiting; the user can still refresh manually.
    }
  }, 5000)
}

function preferredPayway(methods: string[]) {
  if (methods.includes('alipay')) return 'alipay'
  if (methods.includes('wx')) return 'wx'
  return methods[0]
}

async function buyPackage(pkg: CreditPackage) {
  if (purchasingPackageId.value) return
  const amount = `${pkg.price_amount} ${pkg.price_currency}`
  const paymentWindow = window.open('', '_blank')
  if (!paymentWindow) {
    setFeedback('error', t('user.credits.paymentPopupBlocked'))
    return
  }
  writePaymentWindowMessage(paymentWindow, t('user.credits.paymentPreparing'))
  purchasingPackageId.value = pkg.id
  feedback.value = null
  checkoutState.value = {
    status: 'creating',
    title: t('user.credits.paymentCreatingOrder'),
    description: t('user.credits.paymentCreatingDescription', { name: pkg.name, amount }),
  }
  try {
    const methodResult = await listPaymentMethods(connection.value)
    if (!methodResult.methods.length) {
      throw new Error(t('user.credits.noPaymentMethods'))
    }
    const order = await createMyRechargeOrder(connection.value, pkg.id)
    upsertOrder(order)
    checkoutState.value = {
      status: 'opening',
      title: t('user.credits.paymentOpening'),
      description: t('user.credits.payDialogDescription', { order: order.order_no, amount }),
      orderId: order.id,
      orderNo: order.order_no,
    }
    const result = await payMyRechargeOrder(connection.value, order.id, preferredPayway(methodResult.methods))
    openPaymentResult(result, paymentWindow)
    checkoutState.value = {
      status: 'waiting',
      title: t('user.credits.paymentWaitingTitle'),
      description: t('user.credits.paymentWaitingDescription', { order: order.order_no }),
      orderId: order.id,
      orderNo: order.order_no,
    }
    setFeedback('success', t('user.credits.paymentPageOpened', { order: order.order_no }))
    startCheckoutPolling(order.id)
  } catch (error) {
    paymentWindow.close()
    const message = error instanceof Error ? error.message : String(error)
    checkoutState.value = {
      status: 'error',
      title: t('user.credits.paymentFailedTitle'),
      description: message,
    }
    setFeedback('error', message)
  } finally {
    purchasingPackageId.value = null
  }
}

async function cancelOrder(order: RechargeOrder) {
  orderActionId.value = order.id
  feedback.value = null
  try {
    const updated = await cancelMyRechargeOrder(connection.value, order.id)
    orders.value = orders.value.map(item => (item.id === updated.id ? updated : item))
    setFeedback('success', t('user.credits.orderCancelled', { order: updated.order_no }))
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    orderActionId.value = null
  }
}

async function openPayDialog(order: RechargeOrder) {
  payDialogOrder.value = order
  payDialogLoading.value = false
  try {
    const result = await listPaymentMethods(connection.value)
    payDialogMethods.value = result.methods
    payDialogPayway.value = preferredPayway(result.methods) || 'wx'
  } catch {
    payDialogMethods.value = []
  }
}

async function confirmPayOrder() {
  if (!payDialogOrder.value) return
  const orderId = payDialogOrder.value.id
  const orderNo = payDialogOrder.value.order_no
  const amount = `${payDialogOrder.value.price_amount} ${payDialogOrder.value.price_currency}`
  const paymentWindow = window.open('', '_blank')
  if (!paymentWindow) {
    setFeedback('error', t('user.credits.paymentPopupBlocked'))
    return
  }
  writePaymentWindowMessage(paymentWindow, t('user.credits.paymentPreparing'))
  payDialogLoading.value = true
  feedback.value = null
  try {
    const result: PayOrderResult = await payMyRechargeOrder(
      connection.value,
      payDialogOrder.value.id,
      payDialogPayway.value,
    )
    openPaymentResult(result, paymentWindow)
    payDialogOrder.value = null
    checkoutState.value = {
      status: 'waiting',
      title: t('user.credits.paymentWaitingTitle'),
      description: t('user.credits.paymentWaitingDescription', { order: orderNo }),
      orderId,
      orderNo,
    }
    setFeedback('success', t('user.credits.paymentPageOpened', { order: orderNo }))
    startCheckoutPolling(orderId)
  } catch (error) {
    paymentWindow.close()
    const message = error instanceof Error ? error.message : String(error)
    checkoutState.value = {
      status: 'error',
      title: t('user.credits.paymentFailedTitle'),
      description: message || amount,
      orderId,
      orderNo,
    }
    setFeedback('error', message)
  } finally {
    payDialogLoading.value = false
  }
}

function refresh() {
  feedback.value = null
  fetchDashboard()
  fetchQuotas()
  fetchRechargeData()
}

onMounted(refresh)
onUnmounted(clearCheckoutPoll)
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-wrap items-center justify-between gap-4">
      <div>
        <h1 class="text-xl font-semibold tracking-tight">{{ t('user.credits.title') }}</h1>
        <p class="mt-0.5 text-sm text-muted-foreground">{{ t('user.credits.description') }}</p>
      </div>
      <Button variant="outline" size="sm" @click="refresh">
        <RefreshCw class="mr-2 size-4" />
        {{ t('common.refresh') }}
      </Button>
    </div>

    <!-- Feedback -->
    <div
      v-if="feedback"
      :class="[
        'flex items-start gap-3 rounded-2xl border px-4 py-3 text-sm',
        feedback.type === 'error' ? 'border-rose-200 bg-rose-50 text-rose-800' : 'border-emerald-200 bg-emerald-50 text-emerald-800',
      ]"
    >
      <span>{{ feedback.message }}</span>
    </div>

    <div
      v-if="checkoutState"
      :class="[
        'flex flex-wrap items-center justify-between gap-3 rounded-lg border px-4 py-3 text-sm',
        checkoutState.status === 'success'
          ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
          : checkoutState.status === 'error'
            ? 'border-rose-200 bg-rose-50 text-rose-800'
            : 'border-blue-200 bg-blue-50 text-blue-800',
      ]"
    >
      <div class="flex min-w-0 items-start gap-3">
        <LoaderCircle
          v-if="checkoutState.status === 'creating' || checkoutState.status === 'opening' || checkoutState.status === 'waiting'"
          class="mt-0.5 size-4 shrink-0 animate-spin"
        />
        <TicketCheck v-else-if="checkoutState.status === 'success'" class="mt-0.5 size-4 shrink-0" />
        <CircleX v-else class="mt-0.5 size-4 shrink-0" />
        <div class="min-w-0">
          <div class="font-medium">{{ checkoutState.title }}</div>
          <div class="mt-0.5 text-xs opacity-80">{{ checkoutState.description }}</div>
        </div>
      </div>
      <Button variant="outline" size="sm" class="shrink-0" @click="refresh">
        <RefreshCw class="mr-2 size-4" />
        {{ t('common.refresh') }}
      </Button>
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
              <p class="text-xs font-medium text-muted-foreground">{{ t('user.credits.balance') }}</p>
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
              <p class="text-xs font-medium text-muted-foreground">{{ t('user.credits.todayCost') }}</p>
              <p class="text-xl font-bold text-rose-600">{{ formatCredits(dashStats.today.charged_credits) }}</p>
            </div>
          </CardContent>
        </Card>

        <Card class="border-border/60 shadow-sm">
          <CardContent class="flex items-center gap-3 p-4">
            <div class="rounded-lg bg-violet-100 p-2.5">
              <TrendingDown class="size-5 text-violet-600" />
            </div>
            <div>
              <p class="text-xs font-medium text-muted-foreground">{{ t('user.credits.totalCost') }}</p>
              <p class="text-xl font-bold text-violet-600">{{ formatCredits(dashStats.total.charged_credits) }}</p>
            </div>
          </CardContent>
        </Card>

        <Card class="border-border/60 shadow-sm">
          <CardContent class="flex items-center gap-3 p-4">
            <div class="rounded-lg bg-blue-100 p-2.5">
              <TicketCheck class="size-5 text-blue-600" />
            </div>
            <div>
              <p class="text-xs font-medium text-muted-foreground">{{ t('user.credits.activeQuotas') }}</p>
              <p class="text-xl font-bold">{{ activeQuotaCount }}</p>
            </div>
          </CardContent>
        </Card>
      </div>
    </template>

    <!-- Packages -->
    <section class="space-y-3">
      <div class="flex flex-wrap items-end justify-between gap-3">
        <div>
          <div class="flex items-center gap-2 text-base font-semibold text-slate-900">
            <PackageCheck class="size-4" />
            {{ t('user.credits.rechargePackages') }}
          </div>
          <p class="mt-1 max-w-2xl text-sm text-muted-foreground">
            {{ t('user.credits.packageSectionDescription') }}
          </p>
        </div>
        <div class="flex items-center gap-2">
          <span class="hidden text-xs text-muted-foreground sm:inline">{{ t('user.credits.packageSortLabel') }}</span>
          <Select v-model="packageSort">
            <SelectTrigger class="h-9 w-[172px] bg-white">
              <ArrowUpDown class="mr-2 size-3.5 text-muted-foreground" />
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="recommended">{{ t('user.credits.sortRecommended') }}</SelectItem>
              <SelectItem value="price_asc">{{ t('user.credits.sortPriceAsc') }}</SelectItem>
              <SelectItem value="requests_desc">{{ t('user.credits.sortRequestsDesc') }}</SelectItem>
              <SelectItem value="duration_asc">{{ t('user.credits.sortDurationAsc') }}</SelectItem>
              <SelectItem value="scope_all">{{ t('user.credits.sortAllModelsFirst') }}</SelectItem>
            </SelectContent>
          </Select>
        </div>
      </div>

      <div v-if="!packages.length" class="rounded-lg border border-dashed border-slate-200 bg-white py-12 text-center text-sm text-muted-foreground">
        {{ t('user.credits.noActivePackages') }}
      </div>
      <div v-else class="grid gap-4 lg:grid-cols-2 2xl:grid-cols-3">
        <article
          v-for="pkg in sortedPackages"
          :key="pkg.id"
          class="flex min-h-[380px] flex-col rounded-lg border border-slate-200 bg-white p-5 shadow-sm transition-colors hover:border-slate-300"
        >
          <div class="flex items-start justify-between gap-4">
            <div class="min-w-0">
              <div class="flex flex-wrap items-center gap-2">
                <span class="rounded bg-slate-100 px-2 py-1 text-[11px] font-medium text-slate-600">
                  {{ t(`user.credits.packageTypes.${pkg.package_type}`) }}
                </span>
                <span
                  :class="[
                    'rounded px-2 py-1 text-[11px] font-medium',
                    isAllModelScope(pkg.model_scope)
                      ? 'bg-emerald-100 text-emerald-700'
                      : 'bg-amber-100 text-amber-700',
                  ]"
                >
                  {{ scopeTitle(pkg.model_scope) }}
                </span>
                <span v-if="pkg.valid_days === 1" class="rounded bg-blue-100 px-2 py-1 text-[11px] font-medium text-blue-700">
                  {{ t('user.credits.dayPass') }}
                </span>
              </div>
              <h2 class="mt-4 break-words text-lg font-semibold text-slate-950">{{ pkg.name }}</h2>
              <p class="mt-2 min-h-[44px] text-sm leading-6 text-slate-500">
                {{ packageDescription(pkg) }}
              </p>
            </div>
            <div class="shrink-0 text-right">
              <div class="text-2xl font-semibold tracking-tight text-slate-950">{{ pkg.price_amount }}</div>
              <div class="mt-0.5 text-xs font-medium uppercase text-slate-400">{{ pkg.price_currency }}</div>
            </div>
          </div>

          <div class="mt-5 grid grid-cols-2 gap-2">
            <div
              v-for="item in packageFeatureRows(pkg)"
              :key="item.label"
              class="rounded-lg border border-slate-100 bg-slate-50 px-3 py-2"
            >
              <div class="text-[11px] text-slate-400">{{ item.label }}</div>
              <div class="mt-1 truncate text-sm font-semibold text-slate-800">{{ item.value }}</div>
            </div>
          </div>

          <div class="mt-5 rounded-lg border border-slate-100 bg-white px-3 py-3">
            <div class="flex items-start gap-2">
              <Layers3 class="mt-0.5 size-4 shrink-0 text-slate-500" />
              <div class="min-w-0">
                <div class="text-xs font-medium text-slate-700">{{ t('user.credits.modelScope') }}</div>
                <div class="mt-1 break-words text-xs leading-5 text-slate-500">{{ scopeDetail(pkg.model_scope) }}</div>
              </div>
            </div>
          </div>

          <ul class="mt-4 space-y-2 text-sm text-slate-600">
            <li v-for="item in packageHighlights(pkg)" :key="item" class="flex items-start gap-2">
              <CheckCircle2 class="mt-0.5 size-4 shrink-0 text-emerald-600" />
              <span class="leading-5">{{ item }}</span>
            </li>
          </ul>

          <Button
            size="sm"
            class="mt-auto h-10 bg-slate-950 text-white hover:bg-slate-800"
            :disabled="!!purchasingPackageId"
            @click="buyPackage(pkg)"
          >
            <LoaderCircle v-if="purchasingPackageId === pkg.id" class="mr-2 size-4 animate-spin" />
            <ShoppingCart v-else class="mr-2 size-4" />
            {{ t('user.credits.buyNow') }}
          </Button>
        </article>
      </div>
    </section>

    <!-- Orders -->
    <Card class="border-border/60 shadow-sm">
      <CardHeader>
        <CardTitle class="text-base font-medium">{{ t('user.credits.rechargeOrders') }}</CardTitle>
      </CardHeader>
      <CardContent>
        <div class="w-full overflow-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{{ t('user.credits.order') }}</TableHead>
                <TableHead>{{ t('user.credits.package') }}</TableHead>
                <TableHead>{{ t('user.credits.amount') }}</TableHead>
                <TableHead>{{ t('user.credits.status') }}</TableHead>
                <TableHead>{{ t('common.createdAt') }}</TableHead>
                <TableHead>{{ t('user.credits.expiresAt') }}</TableHead>
                <TableHead class="text-right">{{ t('common.actions') }}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              <TableRow v-for="order in orders" :key="order.id">
                <TableCell class="font-mono text-xs">{{ order.order_no }}</TableCell>
                <TableCell>
                  <div class="text-sm font-medium">{{ order.package_name }}</div>
                  <div class="text-xs text-muted-foreground">{{ packageBenefits(order) }}</div>
                </TableCell>
                <TableCell class="font-mono text-sm">{{ order.price_amount }} {{ order.price_currency }}</TableCell>
                <TableCell>
                  <span :class="['inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium', orderStatusStyle(order.status)]">
                    {{ orderStatusLabel(order.status) }}
                  </span>
                </TableCell>
                <TableCell class="whitespace-nowrap text-xs text-muted-foreground">{{ formatTime(order.created_at) }}</TableCell>
                <TableCell class="whitespace-nowrap text-xs text-muted-foreground">{{ formatTime(order.expires_at) }}</TableCell>
                <TableCell class="text-right">
                  <div class="flex items-center justify-end gap-1">
                    <Button
                      v-if="order.status === 'pending'"
                      variant="default"
                      size="sm"
                      class="bg-violet-600 hover:bg-violet-700 text-white"
                      @click="openPayDialog(order)"
                    >
                      <ShoppingCart class="mr-1.5 size-3" />
                      {{ t('user.credits.continuePay') }}
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      class="text-destructive hover:text-destructive"
                      :disabled="order.status !== 'pending' || orderActionId === order.id"
                      @click="cancelOrder(order)"
                    >
                      <CircleX class="mr-2 size-4" />
                      {{ t('user.credits.cancelOrder') }}
                    </Button>
                  </div>
                </TableCell>
              </TableRow>
              <TableRow v-if="!orders.length">
                <TableCell colspan="7" class="py-10 text-center text-sm text-muted-foreground">
                  {{ t('user.credits.noRechargeOrders') }}
                </TableCell>
              </TableRow>
            </TableBody>
          </Table>
        </div>
      </CardContent>
    </Card>

    <!-- Quotas Table -->
    <Card class="border-border/60 shadow-sm">
      <CardHeader>
        <div class="flex flex-wrap items-start justify-between gap-3">
          <div>
            <CardTitle class="flex items-center gap-2 text-base font-medium">
              <Clock3 class="size-4" />
              {{ t('user.credits.quotasCardTitle') }}
            </CardTitle>
            <p class="mt-1 max-w-2xl text-xs leading-5 text-muted-foreground">
              {{ t('user.credits.quotaUsageHint') }}
            </p>
          </div>
          <Select v-model="quotaSort">
            <SelectTrigger class="h-9 w-[172px] bg-white">
              <ArrowUpDown class="mr-2 size-3.5 text-muted-foreground" />
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="consume_order">{{ t('user.credits.sortConsumeOrder') }}</SelectItem>
              <SelectItem value="expires_asc">{{ t('user.credits.sortExpiresAsc') }}</SelectItem>
              <SelectItem value="remaining_desc">{{ t('user.credits.sortRemainingDesc') }}</SelectItem>
              <SelectItem value="scope">{{ t('user.credits.sortScope') }}</SelectItem>
            </SelectContent>
          </Select>
        </div>
      </CardHeader>
      <CardContent>
        <div class="w-full overflow-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{{ t('user.credits.packageAndScope') }}</TableHead>
                <TableHead>{{ t('user.credits.totalCount') }}</TableHead>
                <TableHead>{{ t('user.credits.usedCount') }}</TableHead>
                <TableHead>{{ t('user.credits.remainingCount') }}</TableHead>
                <TableHead>{{ t('user.credits.progress') }}</TableHead>
                <TableHead>{{ t('user.credits.status') }}</TableHead>
                <TableHead>{{ t('user.credits.startsAt') }}</TableHead>
                <TableHead>{{ t('user.credits.expiresAt') }}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              <TableRow v-for="q in sortedQuotas" :key="q.id">
                <TableCell>
                  <div v-if="quotaPackageName(q)" class="font-medium text-slate-900">{{ quotaPackageName(q) }}</div>
                  <div :class="['text-sm', q.model_scope === '*' ? 'text-slate-400' : 'font-mono']">{{ scopeDisplayName(q.model_scope) }}</div>
                </TableCell>
                <TableCell class="font-mono text-sm">{{ q.total_count }}</TableCell>
                <TableCell class="font-mono text-sm">{{ q.used_count }}</TableCell>
                <TableCell class="font-mono text-sm">{{ q.remaining_count }}</TableCell>
                <TableCell>
                  <div class="flex items-center gap-2">
                    <div class="h-2 w-20 rounded-full bg-slate-100">
                      <div
                        class="h-2 rounded-full"
                        :class="usagePercent(q) > 80 ? 'bg-rose-500' : usagePercent(q) > 50 ? 'bg-amber-500' : 'bg-emerald-500'"
                        :style="{ width: usagePercent(q) + '%' }"
                      />
                    </div>
                    <span class="text-xs text-muted-foreground">{{ usagePercent(q) }}%</span>
                  </div>
                </TableCell>
                <TableCell>
                  <span :class="['inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium', quotaStatusStyle(q.status)]">
                    {{ quotaStatusLabel(q.status) }}
                  </span>
                </TableCell>
                <TableCell class="whitespace-nowrap text-xs text-muted-foreground">
                  {{ formatTime(q.starts_at) }}
                </TableCell>
                <TableCell class="whitespace-nowrap text-xs text-muted-foreground">
                  {{ formatTime(q.expires_at) }}
                </TableCell>
              </TableRow>

              <TableRow v-if="!isLoading && !quotas.length">
                <TableCell colspan="8" class="py-14 text-center text-sm text-muted-foreground">
                  {{ t('user.credits.noQuotas') }}
                </TableCell>
              </TableRow>

              <TableRow v-if="isLoading">
                <TableCell colspan="8" class="py-14 text-center text-sm text-muted-foreground">
                  <LoaderCircle class="mr-2 inline size-4 animate-spin" />
                  {{ t('common.loading') }}
                </TableCell>
              </TableRow>
            </TableBody>
          </Table>
        </div>
      </CardContent>
    </Card>

    <!-- Pay Dialog -->
    <ConfirmDialog
      :open="!!payDialogOrder"
      :title="t('user.credits.payDialogTitle')"
      :description="t('user.credits.payDialogDescription', { order: payDialogOrder?.order_no || '', amount: payDialogOrder ? `${payDialogOrder.price_amount} ${payDialogOrder.price_currency}` : '' })"
      :confirm-label="t('user.credits.payNow')"
      :cancel-label="t('common.cancel')"
      :loading="payDialogLoading"
      :disabled="!payDialogMethods.length"
      @confirm="confirmPayOrder"
      @cancel="payDialogOrder = null"
    >
      <div v-if="payDialogMethods.length" class="flex gap-3 pb-2">
        <Button
          v-for="method in payDialogMethods"
          :key="method"
          :variant="payDialogPayway === method ? 'default' : 'outline'"
          size="sm"
          class="flex-1"
          @click="payDialogPayway = method"
        >
          {{ method === 'wx' ? t('user.credits.payWechat') : method === 'alipay' ? t('user.credits.payAlipay') : method }}
        </Button>
      </div>
      <p v-else-if="payDialogOrder" class="text-sm text-muted-foreground">
        {{ t('user.credits.noPaymentMethods') }}
      </p>
    </ConfirmDialog>
  </div>
</template>
