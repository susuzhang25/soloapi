<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import {
  ArrowRight,
  Check,
  CircleX,
  Download,
  LoaderCircle,
  PackageCheck,
  ReceiptText,
  RefreshCw,
  ShoppingCart,
} from 'lucide-vue-next'
import type { PayOrderResult } from '@/lib/user-api'
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'

import ConfirmDialog from '@/components/ConfirmDialog.vue'
import { Button } from '@/components/ui/button'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import {
  cancelMyRechargeOrder,
  createBillingCheckout,
  createMyRechargeOrder,
  getMe,
  getBillingCatalog,
  getMyRechargeOrderReceipt,
  getUserMembership,
  listMyRechargeOrders,
  listPaymentMethods,
  type BillingPlan,
  payMyRechargeOrder,
  syncMyRechargeOrder,
  type CreditPackage,
  type RechargeOrder,
  type UserMembership,
} from '@/lib/user-api'
import { cn } from '@/lib/utils'

declare global {
  interface Window {
    Paddle?: {
      Environment?: { set: (environment: 'sandbox') => void }
      Initialize: (options: { token: string; eventCallback?: (event: { name?: string }) => void }) => void
      Checkout: {
        open: (options: {
          items?: Array<{ priceId: string; quantity: number }>
          transactionId?: string
          customData?: Record<string, string>
          customer?: {
            email: string
            address: {
              countryCode: string
              postalCode?: string
            }
          }
          settings?: {
            successUrl?: string
            displayMode?: 'overlay'
            locale?: string
            theme?: 'light' | 'dark'
            variant?: 'one-page' | 'multi-page'
          }
        }) => void
        close?: () => void
      }
    }
  }
}

const userToken = useStorage('soloapi.user.token', '')
const { t, locale } = useI18n()
const route = useRoute()
const router = useRouter()

const packages = ref<CreditPackage[]>([])
const plans = ref<BillingPlan[]>([])
const orders = ref<RechargeOrder[]>([])
const membership = ref<UserMembership | null>(null)
const isLoading = ref(false)
const packageTab = ref<'subscription' | 'one_off'>('subscription')
const selectedBillingInterval = ref<'month' | 'year'>('month')
const purchasingPackageId = ref<string | null>(null)
const orderActionId = ref<string | null>(null)
const feedback = ref<{ type: 'success' | 'error'; message: string } | null>(null)
const payDialogOrder = ref<RechargeOrder | null>(null)
const payDialogMethods = ref<string[]>([])
const payDialogPayway = ref<string>('wx')
const payDialogLoading = ref(false)
const packagePayDialogPackage = ref<CreditPackage | null>(null)
const packagePayDialogMethods = ref<string[]>([])
const packagePayDialogPayway = ref<string>('paddle')
const packagePayDialogLoading = ref(false)
const checkoutState = ref<{
  status: 'creating' | 'opening' | 'waiting' | 'confirmed' | 'success' | 'error'
  title: string
  description: string
  orderId?: string
  orderNo?: string
} | null>(null)
const commerceAvailable = ref(true)
let checkoutPollTimer: number | null = null
let paddleScriptPromise: Promise<void> | null = null

const connection = computed(() => ({
  baseUrl: '',
  token: userToken.value.trim(),
}))

const showOrders = computed(() => route.path.includes('/recharge-orders'))
const pageTitle = computed(() => (showOrders.value ? t('user.credits.rechargeOrders') : t('user.credits.title')))
const pageDescription = computed(() => (
  showOrders.value ? t('user.credits.ordersDescription') : t('user.credits.description')
))

function creditText(key: string, fallbackZh: string, fallbackEn: string = fallbackZh): string {
  const fullKey = `user.credits.${key}`
  const label = t(fullKey)
  if (label !== fullKey) return label
  return locale.value.startsWith('zh') ? fallbackZh : fallbackEn
}

const visiblePackages = computed(() => {
  const rows = packages.value.filter((pkg) => Number(pkg.credit_amount || 0) > 0 || pkg.request_count > 0)
  return rows.sort((a, b) => {
    if (a.sort_order !== b.sort_order) return a.sort_order - b.sort_order
    return Number(a.price_amount || 0) - Number(b.price_amount || 0)
  })
})

function planGroupKey(plan: BillingPlan): string {
  return (plan.plan_code || plan.slug.replace(/[-_](monthly|month|yearly|year)$/i, '') || plan.name).trim()
}

const planGroups = computed(() => {
  const groups = new Map<string, { key: string; name: string; description: string; benefits: string[]; badge: string; highlighted: boolean; plans: BillingPlan[] }>()
  for (const plan of plans.value) {
    const key = planGroupKey(plan)
    const group = groups.get(key) || {
      key,
      name: plan.tier_name || plan.name,
      description: plan.description,
      benefits: plan.benefits || [],
      badge: plan.badge || '',
      highlighted: !!plan.highlighted,
      plans: [],
    }
    group.plans.push(plan)
    if (plan.tier_name) group.name = plan.tier_name
    if (!group.description && plan.description) group.description = plan.description
    if (!group.benefits.length && plan.benefits?.length) group.benefits = plan.benefits
    if (!group.badge && plan.badge) group.badge = plan.badge
    if (plan.highlighted) group.highlighted = true
    groups.set(key, group)
  }
  return Array.from(groups.values()).map((group) => ({
    ...group,
    plans: group.plans.sort((a, b) => {
      const intervalOrder = (value: string) => (value === 'month' ? 0 : 1)
      return intervalOrder(a.billing_interval) - intervalOrder(b.billing_interval)
    }),
  }))
})

function formatMoney(value: string | number | null | undefined): string {
  const numeric = Number(value || 0)
  if (!Number.isFinite(numeric)) return '0.00'
  return numeric.toLocaleString(locale.value, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

function formatNumber(value: string | number | null | undefined): string {
  const numeric = Number(value || 0)
  if (numeric >= 1000000) return `${(numeric / 1000000).toFixed(1)}M`
  if (numeric >= 10000) return `${(numeric / 1000).toFixed(1)}K`
  return numeric.toLocaleString(locale.value, { maximumFractionDigits: 4 })
}

function defaultTierKey(group: { key: string }): 'go' | 'plus' | 'pro' | '' {
  const key = group.key.trim().toLowerCase()
  if (key === 'go' || key === 'plus' || key === 'pro') return key
  return ''
}

function localizedPlanDescription(group: { key: string; description: string }): string {
  const tier = defaultTierKey(group)
  if (tier) return t(`user.credits.defaultTiers.${tier}.description`)
  return group.description || t('user.credits.subscriptionPlanHint')
}

function localizedPlanBenefits(group: { key: string; benefits: string[] }): string[] {
  const tier = defaultTierKey(group)
  if (!tier) return group.benefits
  return [
    t(`user.credits.defaultTiers.${tier}.benefit1`),
    t(`user.credits.defaultTiers.${tier}.benefit2`),
  ]
}

function localizedBadge(badge: string): string {
  if (!badge) return ''
  if (badge === '推荐' || badge.toLowerCase() === 'recommended') return t('user.credits.recommendedBadge')
  return badge
}

function formatTime(ts: number | null): string {
  if (!ts) return '-'
  return new Date(ts * 1000).toLocaleString(locale.value)
}

function normalizedScope(scope: string | null | undefined): string {
  const value = (scope || '*').trim()
  return value || '*'
}

function scopeModels(scope: string | null | undefined): string[] {
  const value = normalizedScope(scope)
  if (value === '*') return []
  return value.split(/[,，\n]+/).map((item) => item.trim()).filter(Boolean)
}

function paddleLocale(): string {
  if (locale.value.startsWith('zh')) return 'zh-Hans'
  return 'en'
}

function paddleCountryCode(itemType: 'subscription' | 'credit_pack'): string {
  if (itemType === 'credit_pack' && locale.value.startsWith('zh')) return 'CN'
  return 'US'
}

function paddlePostalCode(countryCode: string): string | undefined {
  if (countryCode === 'US') return '10001'
  return undefined
}

function validCheckoutEmail(value: string): string {
  const email = value.trim()
  if (/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email) && !email.toLowerCase().endsWith('.local')) return email
  return ''
}

function checkoutFallbackEmail(accountId: string, username: string): string {
  const host = window.location.hostname || 'soloapi.cloud'
  const domain = host.includes('.') && host !== 'localhost' ? host : 'soloapi.cloud'
  const localPart = (username || accountId || 'soloapi-user')
    .toLowerCase()
    .replace(/[^a-z0-9._-]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 48) || 'soloapi-user'
  return `${localPart}@${domain}`
}

async function paddleCustomer(itemType: 'subscription' | 'credit_pack', accountId: string) {
  let email = ''
  let username = ''
  try {
    const profile = await getMe(connection.value)
    username = profile.username || ''
    email = validCheckoutEmail(profile.email || (profile.username.includes('@') ? profile.username : ''))
  } catch {
    email = ''
  }
  const countryCode = paddleCountryCode(itemType)
  return {
    email: email || checkoutFallbackEmail(accountId, username),
    address: {
      countryCode,
      ...(paddlePostalCode(countryCode) ? { postalCode: paddlePostalCode(countryCode) } : {}),
    },
  }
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
  const duration = days
    ? t('user.credits.daysUnit', { count: days })
    : t('user.credits.noExpiry')
  return t('user.credits.validUntil', { duration })
}

function packageDescription(pkg: CreditPackage): string {
  if (pkg.description?.trim()) return pkg.description.trim()
  if (pkg.package_type === 'credit') return t('user.credits.creditPackageHint')
  if (isAllModelScope(pkg.model_scope)) return t('user.credits.allModelQuotaHint')
  return t('user.credits.specificModelQuotaHint')
}

function primaryMetric(pkg: CreditPackage): { value: string; label: string } {
  return { value: packageBenefits(pkg), label: creditText('includedBenefits', '包含内容', 'Included benefits') }
}

function packageBenefits(pkg: {
  credit_amount: string | number | null | undefined
  request_count: number
}): string {
  const parts: string[] = []
  const credits = Number(pkg.credit_amount || 0)
  if (credits > 0) parts.push(`${formatNumber(credits)} ${t('common.credits')}`)
  if (pkg.request_count > 0) parts.push(t('user.credits.requestsUnit', { count: formatNumber(pkg.request_count) }))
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

function upsertOrder(order: RechargeOrder) {
  orders.value = [order, ...orders.value.filter((item) => item.id !== order.id)]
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

function closePaddleCheckout() {
  try {
    window.Paddle?.Checkout.close?.()
  } catch {
    // Paddle owns the overlay iframe; if it is already closed, no local state needs to change.
  }
}

function routeToRechargeOrders() {
  if (!showOrders.value) {
    void router.replace('/user/recharge-orders')
  }
}

async function handlePaddleCheckoutConfirmed(order?: { id?: string; order_no?: string }) {
  closePaddleCheckout()
  checkoutState.value = {
    status: 'confirmed',
    title: t('user.credits.paymentCompletedTitle'),
    description: t('user.credits.paddleCompletedDescription'),
    orderId: order?.id,
    orderNo: order?.order_no,
  }
  setFeedback('success', checkoutState.value.description)
  if (order?.id) {
    try {
      const synced = await syncMyRechargeOrder(connection.value, order.id)
      orders.value = [synced, ...orders.value.filter((item) => item.id !== synced.id)]
      if (synced.status === 'granted') {
        handlePaddleCheckoutGranted(synced)
        return
      }
    } catch {
    }
  }
  void refreshOrders()
  routeToRechargeOrders()
}

function handlePaddleCheckoutGranted(order: RechargeOrder) {
  closePaddleCheckout()
  clearCheckoutPoll()
  checkoutState.value = {
    status: 'success',
    title: t('user.credits.paymentCompletedTitle'),
    description: t('user.credits.paymentCompletedDescription', { order: order.order_no }),
    orderId: order.id,
    orderNo: order.order_no,
  }
  setFeedback('success', checkoutState.value.description)
  routeToRechargeOrders()
}

function paddleCheckoutRequest(checkout: {
  price_id: string
  transaction_id?: string
  custom_data: Record<string, string>
}, customer: Awaited<ReturnType<typeof paddleCustomer>>) {
  if (checkout.transaction_id) {
    return {
      request: { transactionId: checkout.transaction_id },
      settings: {},
    }
  }
  return {
    request: {
      items: [{ priceId: checkout.price_id, quantity: 1 }],
      customData: checkout.custom_data,
      customer,
    },
    settings: {
      displayMode: 'overlay' as const,
      locale: paddleLocale(),
      theme: 'light' as const,
      variant: 'one-page' as const,
    },
  }
}

function startCheckoutPolling(orderId: string) {
  clearCheckoutPoll()
  let attempts = 0
  checkoutPollTimer = window.setInterval(async () => {
    attempts += 1
    try {
      const updatedOrders = await listMyRechargeOrders(connection.value)
      orders.value = updatedOrders
      const updated = updatedOrders.find((order) => order.id === orderId)
      if (!updated) return
      if (updated.status === 'paid' && checkoutState.value?.status === 'waiting') {
        checkoutState.value = {
          status: 'confirmed',
          title: t('user.credits.paymentCompletedTitle'),
          description: t('user.credits.paddleCompletedDescription'),
          orderId: updated.id,
          orderNo: updated.order_no,
        }
      }
      if (updated.status === 'granted') {
        handlePaddleCheckoutGranted(updated)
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
      if (attempts >= 60) {
        if (checkoutState.value?.status === 'waiting' || checkoutState.value?.status === 'confirmed') {
          checkoutState.value = {
            ...checkoutState.value,
            description: t('user.credits.paymentStillWaiting'),
          }
        }
        clearCheckoutPoll()
      }
    } catch {
      // Keep polling; payment completion can still be reflected on the next pass.
    }
  }, 5000)
}

function preferredPayway(methods: string[]) {
  if (methods.includes('paddle')) return 'paddle'
  if (methods.includes('alipay')) return 'alipay'
  if (methods.includes('wx')) return 'wx'
  return methods[0]
}

function paymentMethodLabel(method: string): string {
  if (method === 'wx') return t('user.credits.payWechat')
  if (method === 'alipay') return t('user.credits.payAlipay')
  if (method === 'paddle') return t('user.credits.payPaddle')
  return method
}

function packagePaymentMethods(pkg: CreditPackage, methods: string[]): string[] {
  const provider = (pkg.payment_provider || '').trim()
  if (provider) return methods.includes(provider) ? [provider] : []
  return methods
}

function loadPaddleScript(): Promise<void> {
  if (window.Paddle) return Promise.resolve()
  if (paddleScriptPromise) return paddleScriptPromise
  paddleScriptPromise = new Promise((resolve, reject) => {
    const existing = document.querySelector<HTMLScriptElement>('script[src="https://cdn.paddle.com/paddle/v2/paddle.js"]')
    if (existing) {
      existing.addEventListener('load', () => resolve(), { once: true })
      existing.addEventListener('error', () => reject(new Error('Paddle.js failed to load')), { once: true })
      return
    }
    const script = document.createElement('script')
    script.src = 'https://cdn.paddle.com/paddle/v2/paddle.js'
    script.async = true
    script.addEventListener('load', () => resolve(), { once: true })
    script.addEventListener('error', () => reject(new Error('Paddle.js failed to load')), { once: true })
    document.head.appendChild(script)
  })
  return paddleScriptPromise
}

async function fetchData() {
  isLoading.value = true
  feedback.value = null
  try {
    const profile = await getMe(connection.value)
    commerceAvailable.value = profile.commerce_enabled !== false
    if (!commerceAvailable.value) {
      await router.replace('/user/dashboard')
      return
    }
    const [catalog, orderRows, membershipState] = await Promise.all([
      getBillingCatalog(connection.value),
      listMyRechargeOrders(connection.value),
      getUserMembership(connection.value),
    ])
    packages.value = catalog.credit_packs
    plans.value = catalog.plans
    orders.value = orderRows
    membership.value = membershipState
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    isLoading.value = false
  }
}

async function refreshOrders(options: { reportErrors?: boolean } = {}) {
  try {
    orders.value = await listMyRechargeOrders(connection.value)
  } catch (error) {
    if (options.reportErrors) {
      setFeedback('error', error instanceof Error ? error.message : String(error))
    }
  }
}

async function openPaddleCheckout(itemType: 'subscription' | 'credit_pack', itemId: string, label: string) {
  checkoutState.value = {
    status: 'creating',
    title: t('user.credits.paymentCreatingOrder'),
    description: t('user.credits.paymentCreatingDescription', { name: label, amount: t('user.credits.payPaddle') }),
  }
  const checkout = await createBillingCheckout(connection.value, itemType, itemId)
  const orderId = checkout.custom_data.soloapi_order_id
  const orderNo = checkout.custom_data.soloapi_order_no
  await loadPaddleScript()
  if (!window.Paddle) throw new Error('Paddle.js failed to initialize')
  if (checkout.environment === 'sandbox') {
    window.Paddle.Environment?.set('sandbox')
  }
  window.Paddle.Initialize({
    token: checkout.client_token,
    eventCallback(event) {
      if (event?.name === 'checkout.completed') {
        void handlePaddleCheckoutConfirmed({ id: orderId, order_no: orderNo })
      }
    },
  })
  checkoutState.value = {
    status: 'opening',
    title: t('user.credits.paymentOpening'),
    description: t('user.credits.paddleOpeningDescription', { name: label }),
  }
  const customer = await paddleCustomer(itemType, checkout.custom_data.soloapi_account_id)
  const paddleRequest = paddleCheckoutRequest(checkout, customer)
  window.Paddle.Checkout.open({
    ...paddleRequest.request,
    ...(Object.keys(paddleRequest.settings).length ? { settings: paddleRequest.settings } : {}),
  })
  checkoutState.value = {
    status: 'waiting',
    title: t('user.credits.paymentWaitingTitle'),
    description: t('user.credits.paddleWaitingDescription'),
    orderId,
    orderNo,
  }
  if (orderId) startCheckoutPolling(orderId)
}

async function openPaddleCheckoutForOrder(order: RechargeOrder) {
  checkoutState.value = {
    status: 'creating',
    title: t('user.credits.paymentCreatingOrder'),
    description: t('user.credits.payDialogDescription', {
      order: order.order_no,
      amount: `${order.price_amount} ${order.price_currency}`,
    }),
    orderId: order.id,
    orderNo: order.order_no,
  }
  const itemType = order.package_type === 'subscription' ? 'subscription' : 'credit_pack'
  const checkout = await createBillingCheckout(connection.value, itemType, order.package_id || undefined, order.id)
  await loadPaddleScript()
  if (!window.Paddle) throw new Error('Paddle.js failed to initialize')
  if (checkout.environment === 'sandbox') {
    window.Paddle.Environment?.set('sandbox')
  }
  window.Paddle.Initialize({
    token: checkout.client_token,
    eventCallback(event) {
      if (event?.name === 'checkout.completed') {
        void handlePaddleCheckoutConfirmed({ id: order.id, order_no: order.order_no })
      }
    },
  })
  const customer = await paddleCustomer(itemType, checkout.custom_data.soloapi_account_id)
  const paddleRequest = paddleCheckoutRequest(checkout, customer)
  window.Paddle.Checkout.open({
    ...paddleRequest.request,
    ...(Object.keys(paddleRequest.settings).length ? { settings: paddleRequest.settings } : {}),
  })
  checkoutState.value = {
    status: 'waiting',
    title: t('user.credits.paymentWaitingTitle'),
    description: t('user.credits.paddleWaitingDescription'),
    orderId: order.id,
    orderNo: order.order_no,
  }
  startCheckoutPolling(order.id)
}

async function purchasePackageWithMethod(pkg: CreditPackage, payway: string) {
  const amount = `${pkg.price_amount} ${pkg.price_currency}`
  purchasingPackageId.value = pkg.id
  feedback.value = null
  try {
    if (payway === 'paddle') {
      await openPaddleCheckout('credit_pack', pkg.id, pkg.name)
      return
    }
    const paymentWindow = window.open('', '_blank')
    if (!paymentWindow) {
      setFeedback('error', t('user.credits.paymentPopupBlocked'))
      return
    }
    writePaymentWindowMessage(paymentWindow, t('user.credits.paymentPreparing'))
    checkoutState.value = {
      status: 'creating',
      title: t('user.credits.paymentCreatingOrder'),
      description: t('user.credits.paymentCreatingDescription', { name: pkg.name, amount }),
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
    const result = await payMyRechargeOrder(connection.value, order.id, payway)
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

async function buyPackage(pkg: CreditPackage) {
  if (purchasingPackageId.value || packagePayDialogLoading.value) return
  feedback.value = null
  try {
    const methodResult = await listPaymentMethods(connection.value)
    const methods = packagePaymentMethods(pkg, methodResult.methods)
    if (!methods.length) throw new Error(t('user.credits.noPaymentMethods'))
    if (methods.length === 1) {
      await purchasePackageWithMethod(pkg, methods[0])
      return
    }
    packagePayDialogPackage.value = pkg
    packagePayDialogMethods.value = methods
    packagePayDialogPayway.value = preferredPayway(methods)
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error)
    checkoutState.value = {
      status: 'error',
      title: t('user.credits.paymentFailedTitle'),
      description: message,
    }
    setFeedback('error', message)
  }
}

async function confirmPackagePay() {
  if (!packagePayDialogPackage.value) return
  const pkg = packagePayDialogPackage.value
  const payway = packagePayDialogPayway.value
  packagePayDialogLoading.value = true
  try {
    packagePayDialogPackage.value = null
    await purchasePackageWithMethod(pkg, payway)
  } finally {
    packagePayDialogLoading.value = false
  }
}

async function buyPlan(plan: BillingPlan) {
  if (purchasingPackageId.value) return
  if (!plan.paddle_price_id) {
    setFeedback('error', t('user.credits.noPaymentMethods'))
    return
  }
  purchasingPackageId.value = plan.id
  feedback.value = null
  try {
    await openPaddleCheckout('subscription', plan.id, plan.name)
  } catch (error) {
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

function selectedPlanForGroup(group: { plans: BillingPlan[] }): BillingPlan {
  const preferred = selectedBillingInterval.value
  return group.plans.find((plan) => plan.billing_interval === preferred) || group.plans[0]
}

function monthlyPlanForGroup(group: { plans: BillingPlan[] }): BillingPlan | null {
  return group.plans.find((plan) => plan.billing_interval === 'month') || null
}

function monthlyCreditsForGroup(group: { plans: BillingPlan[] }): string {
  return monthlyPlanForGroup(group)?.monthly_credits || selectedPlanForGroup(group).monthly_credits
}

function yearlyOriginalTotal(group: { plans: BillingPlan[] }): number {
  const monthly = monthlyPlanForGroup(group)
  if (!monthly) return 0
  return Number(monthly.price_amount || 0) * 12
}

function yearlySavingsPercent(group: { plans: BillingPlan[] }): number {
  const selected = selectedPlanForGroup(group)
  const original = yearlyOriginalTotal(group)
  const current = Number(selected.price_amount || 0)
  if (selected.billing_interval !== 'year' || original <= 0 || current <= 0) return 0
  return Math.max(0, Math.round((1 - current / original) * 100))
}

function planGroupRank(group: { plans: BillingPlan[] }): number {
  const ranks = group.plans.map((plan) => Number(plan.sort_order || 0)).filter(Number.isFinite)
  return ranks.length ? Math.min(...ranks) : 0
}

const activeMembershipRank = computed(() => {
  const current = membership.value
  if (!current || !['active', 'trialing'].includes(current.status) || !current.tier_code) return null
  const group = planGroups.value.find((item) => item.key === current.tier_code)
  return group ? planGroupRank(group) : null
})

function isDowngradeBlocked(group: { key: string; plans: BillingPlan[] }): boolean {
  const current = membership.value
  const rank = activeMembershipRank.value
  if (!current || rank === null || group.key === current.tier_code) return false
  return planGroupRank(group) < rank
}

function subscriptionButtonLabel(group: { key: string; plans: BillingPlan[] }): string {
  return isDowngradeBlocked(group) ? t('user.credits.downgradeUnavailable') : t('user.credits.subscribeNow')
}

async function cancelOrder(order: RechargeOrder) {
  orderActionId.value = order.id
  feedback.value = null
  try {
    const updated = await cancelMyRechargeOrder(connection.value, order.id)
    orders.value = orders.value.map((item) => (item.id === updated.id ? updated : item))
    setFeedback('success', t('user.credits.orderCancelled', { order: updated.order_no }))
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    orderActionId.value = null
  }
}

async function downloadReceipt(order: RechargeOrder) {
  orderActionId.value = order.id
  feedback.value = null
  try {
    const url = await getMyRechargeOrderReceipt(connection.value, order.id)
    window.open(url, '_blank', 'noopener,noreferrer')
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
    const methods = order.payment_provider === 'paddle'
      ? result.methods.filter((method) => method === 'paddle')
      : result.methods
    payDialogMethods.value = methods
    payDialogPayway.value = preferredPayway(methods) || 'wx'
  } catch {
    payDialogMethods.value = []
  }
}

async function confirmPayOrder() {
  if (!payDialogOrder.value) return
  const orderId = payDialogOrder.value.id
  const orderNo = payDialogOrder.value.order_no
  const amount = `${payDialogOrder.value.price_amount} ${payDialogOrder.value.price_currency}`
  if (payDialogPayway.value === 'paddle') {
    const order = payDialogOrder.value
    payDialogLoading.value = true
    feedback.value = null
    try {
      payDialogOrder.value = null
      await openPaddleCheckoutForOrder(order)
    } catch (error) {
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
    return
  }
  const paymentWindow = window.open('', '_blank')
  if (!paymentWindow) {
    setFeedback('error', t('user.credits.paymentPopupBlocked'))
    return
  }
  writePaymentWindowMessage(paymentWindow, t('user.credits.paymentPreparing'))
  payDialogLoading.value = true
  feedback.value = null
  try {
    const result = await payMyRechargeOrder(connection.value, payDialogOrder.value.id, payDialogPayway.value)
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

onMounted(fetchData)
onUnmounted(clearCheckoutPoll)
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-wrap items-center justify-between gap-4">
      <div>
        <h1 class="text-xl font-semibold tracking-tight">{{ pageTitle }}</h1>
        <p class="mt-0.5 text-sm text-muted-foreground">{{ pageDescription }}</p>
      </div>
      <Button variant="outline" size="sm" @click="fetchData">
        <RefreshCw class="mr-2 size-4" />
        {{ t('common.refresh') }}
      </Button>
    </div>

    <div
      v-if="feedback"
      :class="[
        'flex items-start gap-3 rounded-lg border px-4 py-3 text-sm',
        feedback.type === 'error' ? 'border-rose-200 bg-rose-50 text-rose-800' : 'border-emerald-200 bg-emerald-50 text-emerald-800',
      ]"
    >
      <span>{{ feedback.message }}</span>
    </div>

    <div
      v-if="checkoutState"
      :class="[
        'flex flex-wrap items-center justify-between gap-3 rounded-lg border px-4 py-3 text-sm',
        checkoutState.status === 'success' || checkoutState.status === 'confirmed'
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
        <PackageCheck v-else-if="checkoutState.status === 'success' || checkoutState.status === 'confirmed'" class="mt-0.5 size-4 shrink-0" />
        <CircleX v-else class="mt-0.5 size-4 shrink-0" />
        <div class="min-w-0">
          <div class="font-medium">{{ checkoutState.title }}</div>
          <div class="mt-0.5 text-xs opacity-80">{{ checkoutState.description }}</div>
        </div>
      </div>
      <Button variant="outline" size="sm" class="shrink-0" @click="fetchData">
        <RefreshCw class="mr-2 size-4" />
        {{ t('common.refresh') }}
      </Button>
    </div>

    <section v-if="!showOrders" class="space-y-5">
      <div class="mx-auto grid h-10 max-w-sm grid-cols-2 rounded-full bg-slate-200/70 p-1">
        <button
          :class="cn(
            'rounded-full text-sm font-medium transition-all',
            packageTab === 'subscription' ? 'bg-white text-slate-950 shadow-sm' : 'text-slate-500 hover:text-slate-800',
          )"
          @click="packageTab = 'subscription'"
        >
          {{ t('user.credits.subscriptionPlans') }}
        </button>
        <button
          :class="cn(
            'rounded-full text-sm font-medium transition-all',
            packageTab === 'one_off' ? 'bg-white text-slate-950 shadow-sm' : 'text-slate-500 hover:text-slate-800',
          )"
          @click="packageTab = 'one_off'"
        >
          {{ creditText('oneOffPackagesTab', '单独购买', 'One-off') }}
        </button>
      </div>

      <div v-if="packageTab === 'subscription' && isLoading && !planGroups.length" class="flex items-center justify-center py-20 text-slate-400">
        <LoaderCircle class="size-6 animate-spin" />
      </div>
      <div v-else-if="packageTab === 'subscription' && !planGroups.length" class="rounded-lg border border-dashed border-slate-200 bg-white py-14 text-center text-sm text-muted-foreground">
        {{ creditText('noActivePlans', '暂无可用会员订阅', 'No active subscriptions') }}
      </div>
      <div v-else-if="packageTab === 'subscription'" class="space-y-5">
        <div class="mx-auto grid h-9 max-w-[260px] grid-cols-2 rounded-full bg-slate-200/70 p-1">
          <button
            :class="cn(
              'rounded-full text-xs font-medium transition-all',
              selectedBillingInterval === 'month' ? 'bg-white text-slate-950 shadow-sm' : 'text-slate-500 hover:text-slate-800',
            )"
            @click="selectedBillingInterval = 'month'"
          >
            {{ creditText('monthly', '月付', 'Monthly') }}
          </button>
          <button
            :class="cn(
              'rounded-full text-xs font-medium transition-all',
              selectedBillingInterval === 'year' ? 'bg-white text-slate-950 shadow-sm' : 'text-slate-500 hover:text-slate-800',
            )"
            @click="selectedBillingInterval = 'year'"
          >
            {{ creditText('yearly', '年付', 'Yearly') }}
          </button>
        </div>

        <div class="grid gap-5 lg:grid-cols-3">
          <article
            v-for="group in planGroups"
            :key="group.key"
            :class="cn(
              'flex min-h-[420px] flex-col rounded-lg border bg-white p-6 shadow-sm transition-colors',
              group.highlighted ? 'border-slate-950 ring-1 ring-slate-950' : 'border-slate-200 hover:border-slate-300',
            )"
          >
            <div>
              <div class="flex items-center gap-2">
                <div class="text-2xl font-semibold tracking-tight text-slate-950">{{ group.name }}</div>
                <span v-if="localizedBadge(group.badge)" class="rounded-full bg-blue-50 px-2 py-0.5 text-[11px] font-semibold text-blue-700">{{ localizedBadge(group.badge) }}</span>
              </div>
              <p class="mt-3 min-h-[48px] text-sm leading-6 text-slate-600">{{ localizedPlanDescription(group) }}</p>
            </div>

            <div class="mt-7">
              <div class="flex items-baseline gap-1">
                <span class="text-lg text-slate-400">{{ selectedPlanForGroup(group).price_currency === 'USD' ? '$' : '¥' }}</span>
                <span class="text-5xl font-semibold tracking-tight text-slate-950">{{ selectedPlanForGroup(group).price_amount }}</span>
                <span class="text-xs font-medium text-slate-500">{{ selectedPlanForGroup(group).price_currency }} / {{ selectedPlanForGroup(group).billing_interval === 'year' ? creditText('year', '年', 'year') : creditText('month', '月', 'month') }}</span>
              </div>
              <div
                v-if="selectedPlanForGroup(group).billing_interval === 'year' && yearlyOriginalTotal(group) > 0"
                class="mt-3 flex flex-wrap items-center gap-2 text-xs text-slate-500"
              >
                <span class="line-through">
                  {{ selectedPlanForGroup(group).price_currency === 'USD' ? '$' : '¥' }}{{ formatMoney(yearlyOriginalTotal(group)) }}
                </span>
                <span class="rounded-full bg-emerald-50 px-2 py-0.5 font-medium text-emerald-700">
                  {{ t('user.credits.yearlySavings', { percent: yearlySavingsPercent(group) }) }}
                </span>
              </div>
            </div>

            <div class="mt-6 border-t border-slate-100 pt-5">
              <div class="text-sm font-semibold text-slate-950">{{ creditText('includedBenefits', '包含内容', 'Included benefits') }}</div>
              <div class="mt-2 flex items-baseline gap-2">
                <span class="text-4xl font-semibold tracking-tight text-slate-950">{{ formatNumber(monthlyCreditsForGroup(group)) }}</span>
                <span class="text-sm text-slate-500">{{ t('common.credits') }} / {{ creditText('month', '月', 'month') }}</span>
              </div>
              <p
                v-if="selectedPlanForGroup(group).billing_interval === 'year'"
                class="mt-1 text-xs leading-5 text-slate-500"
              >
                {{ t('user.credits.monthlyGrantNote') }}
              </p>
              <ul v-if="localizedPlanBenefits(group).length" class="mt-4 space-y-2 text-sm text-slate-600">
                <li v-for="benefit in localizedPlanBenefits(group)" :key="benefit" class="flex items-start gap-2">
                  <Check class="mt-0.5 size-4 shrink-0 text-emerald-600" />
                  <span>{{ benefit }}</span>
                </li>
              </ul>
            </div>

            <div class="mt-auto pt-8">
              <Button
                :class="cn(
                  'h-10 w-full rounded-full',
                  isDowngradeBlocked(group)
                    ? 'cursor-not-allowed bg-slate-200 text-slate-500 hover:bg-slate-200'
                    : 'bg-slate-950 text-white hover:bg-slate-800',
                )"
                :disabled="!!purchasingPackageId || !selectedPlanForGroup(group).paddle_price_id || isDowngradeBlocked(group)"
                @click="buyPlan(selectedPlanForGroup(group))"
              >
                <LoaderCircle v-if="purchasingPackageId === selectedPlanForGroup(group).id" class="mr-2 size-4 animate-spin" />
                <ShoppingCart v-else class="mr-2 size-4" />
                {{ subscriptionButtonLabel(group) }}
              </Button>
            </div>
          </article>
        </div>
      </div>

      <div v-else-if="isLoading && !packages.length" class="flex items-center justify-center py-20 text-slate-400">
        <LoaderCircle class="size-6 animate-spin" />
      </div>
      <div v-else-if="!visiblePackages.length" class="rounded-lg border border-dashed border-slate-200 bg-white py-14 text-center text-sm text-muted-foreground">
        {{ t('user.credits.noActivePackages') }}
      </div>
      <div v-else class="grid gap-5 lg:grid-cols-3">
        <article
          v-for="pkg in visiblePackages"
          :key="pkg.id"
          class="flex min-h-[520px] flex-col rounded-lg border border-slate-200 bg-white p-6 shadow-sm transition-colors hover:border-slate-300"
        >
          <div>
            <div class="text-2xl font-semibold tracking-tight text-slate-950">{{ pkg.name }}</div>
            <p class="mt-3 min-h-[48px] text-sm leading-6 text-slate-600">{{ packageDescription(pkg) }}</p>
          </div>

          <div class="mt-7">
            <div class="flex items-baseline gap-1">
              <span class="text-lg text-slate-400">{{ pkg.price_currency === 'CNY' ? '¥' : '$' }}</span>
              <span class="text-5xl font-semibold tracking-tight text-slate-950">{{ pkg.price_amount }}</span>
              <span class="text-xs font-medium text-slate-500">{{ pkg.price_currency }}</span>
            </div>
          </div>

          <Button
            class="mt-7 h-10 rounded-full bg-slate-950 text-white hover:bg-slate-800"
            :disabled="!!purchasingPackageId"
            @click="buyPackage(pkg)"
          >
            <LoaderCircle v-if="purchasingPackageId === pkg.id" class="mr-2 size-4 animate-spin" />
            <ShoppingCart v-else class="mr-2 size-4" />
            {{ t('user.credits.buyNow') }}
          </Button>

          <div class="mt-6 border-t border-slate-100 pt-5">
            <div class="text-sm font-semibold text-slate-950">{{ primaryMetric(pkg).label }}</div>
            <div class="mt-2 flex items-baseline gap-2">
              <span class="text-4xl font-semibold tracking-tight text-slate-950">{{ primaryMetric(pkg).value }}</span>
            </div>
          </div>

          <ul class="mt-6 space-y-4 text-sm text-slate-700">
            <li class="flex items-start gap-3">
              <Check class="mt-0.5 size-4 shrink-0 text-slate-950" />
              <span>{{ scopeTitle(pkg.model_scope) }}</span>
            </li>
            <li class="flex items-start gap-3">
              <Check class="mt-0.5 size-4 shrink-0 text-slate-950" />
              <span>{{ scopeDetail(pkg.model_scope) }}</span>
            </li>
            <li class="flex items-start gap-3">
              <Check class="mt-0.5 size-4 shrink-0 text-slate-950" />
              <span>{{ validityLabel(pkg.valid_days) }}</span>
            </li>
            <li v-if="pkg.request_count > 0" class="flex items-start gap-3">
              <Check class="mt-0.5 size-4 shrink-0 text-slate-950" />
              <span>{{ t('user.credits.requestsUnit', { count: formatNumber(pkg.request_count) }) }}</span>
            </li>
            <li v-if="Number(pkg.credit_amount || 0) > 0" class="flex items-start gap-3">
              <Check class="mt-0.5 size-4 shrink-0 text-slate-950" />
              <span>{{ formatNumber(pkg.credit_amount) }} {{ t('common.credits') }}</span>
            </li>
          </ul>
        </article>
      </div>
    </section>

    <section v-else class="rounded-lg border border-slate-200 bg-white shadow-sm">
      <div class="flex items-center gap-2 border-b border-slate-100 px-5 py-4 text-sm font-semibold text-slate-900">
        <ReceiptText class="size-4 text-slate-500" />
        {{ t('user.credits.rechargeOrders') }}
      </div>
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
                    size="sm"
                    class="bg-slate-950 text-white hover:bg-slate-800"
                    @click="openPayDialog(order)"
                  >
                    <ArrowRight class="mr-1.5 size-3" />
                    {{ t('user.credits.continuePay') }}
                  </Button>
                  <Button
                    v-if="order.status === 'pending'"
                    variant="outline"
                    size="sm"
                    class="text-destructive hover:text-destructive"
                    :disabled="orderActionId === order.id"
                    @click="cancelOrder(order)"
                  >
                    <CircleX class="mr-2 size-4" />
                    {{ t('user.credits.cancelOrder') }}
                  </Button>
                  <Button
                    v-else-if="order.status === 'granted' && order.payment_provider === 'paddle' && order.payment_trade_no"
                    variant="outline"
                    size="sm"
                    :disabled="orderActionId === order.id"
                    @click="downloadReceipt(order)"
                  >
                    <LoaderCircle v-if="orderActionId === order.id" class="mr-2 size-4 animate-spin" />
                    <Download v-else class="mr-2 size-4" />
                    {{ t('user.credits.downloadReceipt') }}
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
    </section>

    <ConfirmDialog
      :open="!!packagePayDialogPackage"
      :title="t('user.credits.payDialogTitle')"
      :description="t('user.credits.paymentCreatingDescription', {
        name: packagePayDialogPackage?.name || '',
        amount: packagePayDialogPackage ? `${packagePayDialogPackage.price_amount} ${packagePayDialogPackage.price_currency}` : '',
      })"
      :confirm-label="t('user.credits.payNow')"
      :cancel-label="t('common.cancel')"
      :loading="packagePayDialogLoading"
      :disabled="!packagePayDialogMethods.length"
      @confirm="confirmPackagePay"
      @cancel="packagePayDialogPackage = null"
    >
      <div v-if="packagePayDialogMethods.length" class="grid gap-2 pb-2 sm:grid-cols-3">
        <Button
          v-for="method in packagePayDialogMethods"
          :key="method"
          :variant="packagePayDialogPayway === method ? 'default' : 'outline'"
          size="sm"
          class="min-w-0"
          @click="packagePayDialogPayway = method"
        >
          {{ paymentMethodLabel(method) }}
        </Button>
      </div>
      <p v-else-if="packagePayDialogPackage" class="text-sm text-muted-foreground">
        {{ t('user.credits.noPaymentMethods') }}
      </p>
    </ConfirmDialog>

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
          {{ paymentMethodLabel(method) }}
        </Button>
      </div>
      <p v-else-if="payDialogOrder" class="text-sm text-muted-foreground">
        {{ t('user.credits.noPaymentMethods') }}
      </p>
    </ConfirmDialog>
  </div>
</template>
