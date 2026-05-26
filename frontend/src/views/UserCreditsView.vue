<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import { CircleDollarSign, LoaderCircle, PackageCheck, RefreshCw, ShoppingCart, TicketCheck, TrendingDown } from 'lucide-vue-next'
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import {
  createMyRechargeOrder,
  getUserDashboard,
  listMyRechargeOrders,
  listMyRequestQuotas,
  listUserCreditPackages,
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
const isOrdering = ref(false)
const feedback = ref<{ type: 'success' | 'error'; message: string } | null>(null)

const connection = computed(() => ({
  baseUrl: adminBaseUrl.value.trim(),
  token: adminToken.value.trim(),
}))

const activeQuotaCount = computed(() => quotas.value.filter(q => q.status === 'active').length)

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

function usagePercent(q: UserRequestQuota): number {
  if (q.total_count <= 0) return 0
  return Math.round((q.used_count / q.total_count) * 100)
}

function quotaStatusStyle(status: string): string {
  if (status === 'active') return 'bg-emerald-100 text-emerald-700'
  if (status === 'expired') return 'bg-rose-100 text-rose-700'
  return 'bg-amber-100 text-amber-700'
}

function quotaStatusLabel(status: string): string {
  if (status === 'active') return t('user.credits.active')
  if (status === 'expired') return t('user.credits.expired')
  return t('user.credits.upcoming')
}

function packageBenefits(pkg: CreditPackage): string {
  const parts: string[] = []
  const credits = Number(pkg.credit_amount || 0)
  if (credits > 0) parts.push(`${formatCredits(credits)} ${t('common.credits')}`)
  if (pkg.request_count > 0) parts.push(`${pkg.request_count} requests`)
  return parts.join(' + ') || '-'
}

function orderStatusStyle(status: string): string {
  if (status === 'granted') return 'bg-emerald-100 text-emerald-700'
  if (status === 'paid') return 'bg-blue-100 text-blue-700'
  if (status === 'cancelled' || status === 'expired' || status === 'refunded') return 'bg-rose-100 text-rose-700'
  return 'bg-amber-100 text-amber-700'
}

function setFeedback(type: 'success' | 'error', message: string) {
  feedback.value = { type, message }
}

async function fetchDashboard() {
  try {
    dashStats.value = await getUserDashboard(connection.value)
  } catch { /* silent */ }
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

async function createOrder(pkg: CreditPackage) {
  isOrdering.value = true
  feedback.value = null
  try {
    const order = await createMyRechargeOrder(connection.value, pkg.id)
    orders.value = [order, ...orders.value]
    setFeedback('success', `Order ${order.order_no} created`)
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    isOrdering.value = false
  }
}

function refresh() {
  feedback.value = null
  fetchDashboard()
  fetchQuotas()
  fetchRechargeData()
}

onMounted(refresh)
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
              <p class="text-xl font-bold text-emerald-600">{{ dashStats.balance.toFixed(4) }}</p>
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

    <div class="grid gap-4 xl:grid-cols-[1fr_1.2fr]">
      <Card class="border-border/60 shadow-sm">
        <CardHeader>
          <CardTitle class="flex items-center gap-2 text-base font-medium">
            <PackageCheck class="size-4" />
            Recharge packages
          </CardTitle>
        </CardHeader>
        <CardContent>
          <div class="grid gap-3 sm:grid-cols-2">
            <div
              v-for="pkg in packages"
              :key="pkg.id"
              class="rounded-lg border border-border/70 p-4"
            >
              <div class="flex items-start justify-between gap-3">
                <div>
                  <div class="font-medium">{{ pkg.name }}</div>
                  <div class="mt-1 text-xs text-muted-foreground">{{ packageBenefits(pkg) }}</div>
                </div>
                <div class="whitespace-nowrap text-right font-mono text-sm font-semibold">
                  {{ pkg.price_amount }} {{ pkg.price_currency }}
                </div>
              </div>
              <div v-if="pkg.request_count > 0" class="mt-3 text-xs text-muted-foreground">
                {{ pkg.model_scope }} · {{ pkg.valid_days ? `${pkg.valid_days} days` : 'No expiry' }}
              </div>
              <Button class="mt-4 w-full" size="sm" :disabled="isOrdering" @click="createOrder(pkg)">
                <ShoppingCart class="mr-2 size-4" />
                Create order
              </Button>
            </div>
            <div v-if="!packages.length" class="col-span-full py-10 text-center text-sm text-muted-foreground">
              No active packages
            </div>
          </div>
        </CardContent>
      </Card>

      <Card class="border-border/60 shadow-sm">
        <CardHeader>
          <CardTitle class="text-base font-medium">Recharge orders</CardTitle>
        </CardHeader>
        <CardContent>
          <div class="w-full overflow-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Order</TableHead>
                  <TableHead>Package</TableHead>
                  <TableHead>Amount</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Created</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                <TableRow v-for="order in orders" :key="order.id">
                  <TableCell class="font-mono text-xs">{{ order.order_no }}</TableCell>
                  <TableCell>
                    <div class="text-sm font-medium">{{ order.package_name }}</div>
                    <div class="text-xs text-muted-foreground">{{ packageBenefits(order as unknown as CreditPackage) }}</div>
                  </TableCell>
                  <TableCell class="font-mono text-sm">{{ order.price_amount }} {{ order.price_currency }}</TableCell>
                  <TableCell>
                    <span :class="['inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium', orderStatusStyle(order.status)]">
                      {{ order.status }}
                    </span>
                  </TableCell>
                  <TableCell class="whitespace-nowrap text-xs text-muted-foreground">{{ formatTime(order.created_at) }}</TableCell>
                </TableRow>
                <TableRow v-if="!orders.length">
                  <TableCell colspan="5" class="py-10 text-center text-sm text-muted-foreground">
                    No recharge orders
                  </TableCell>
                </TableRow>
              </TableBody>
            </Table>
          </div>
        </CardContent>
      </Card>
    </div>

    <!-- Quotas Table -->
    <Card class="border-border/60 shadow-sm">
      <CardHeader>
        <CardTitle class="text-base font-medium">{{ t('user.credits.quotasCardTitle') }}</CardTitle>
      </CardHeader>
      <CardContent>
        <div class="w-full overflow-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{{ t('user.credits.modelScope') }}</TableHead>
                <TableHead>{{ t('user.credits.totalCount') }}</TableHead>
                <TableHead>{{ t('user.credits.usedCount') }}</TableHead>
                <TableHead>{{ t('user.credits.remainingCount') }}</TableHead>
                <TableHead>{{ t('user.credits.progress') }}</TableHead>
                <TableHead>{{ t('user.credits.status') }}</TableHead>
                <TableHead>{{ t('user.credits.startsAt') }}</TableHead>
                <TableHead>{{ t('user.credits.expiresAt') }}</TableHead>
                <TableHead>{{ t('user.credits.notes') }}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              <TableRow v-for="q in quotas" :key="q.id">
                <TableCell class="font-mono text-sm">{{ q.model_scope }}</TableCell>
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
                <TableCell class="max-w-[150px] truncate text-xs text-muted-foreground">
                  {{ q.notes || '—' }}
                </TableCell>
              </TableRow>

              <TableRow v-if="!isLoading && !quotas.length">
                <TableCell colspan="9" class="py-14 text-center text-sm text-muted-foreground">
                  {{ t('user.credits.noQuotas') }}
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
        </div>
      </CardContent>
    </Card>
  </div>
</template>
