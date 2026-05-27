<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import {
  AlertTriangle,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  LoaderCircle,
  PencilLine,
  Plus,
  Search,
  Trash2,
  Wallet,
  History,
  KeyRound,
  TicketCheck,
} from 'lucide-vue-next'
import { computed, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'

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
  ScrollArea,
} from '@/components/ui/scroll-area'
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
import { Textarea } from '@/components/ui/textarea'
import {
  listUsers,
  createUser,
  updateUser,
  deleteUser,
  adjustBalance,
  getUserTransactions,
  adminResetUserPassword,
  listAdminUserQuotas,
  grantAdminUserQuota,
  type UserFormValues,
  type UserRecord,
  type UserRole,
  type UserTransaction,
  type UserRequestQuota,
  type GrantQuotaPayload,
} from '@/lib/user-api'

const adminBaseUrl = useStorage('soloapi.admin.base-url', '')
const adminToken = useStorage('soloapi.admin.token', '')
const { t, locale } = useI18n()

const query = ref('')
const roleFilter = ref<'all' | UserRole>('all')
const statusFilter = ref<'all' | 'active' | 'disabled'>('all')
const dialogOpen = ref(false)
const balanceDialogOpen = ref(false)
const transactionsDialogOpen = ref(false)
const isSubmitting = ref(false)
const isLoading = ref(false)
const actionUserId = ref<string | null>(null)

// ── Delete confirm ────────────────────────────────────────────────────────────
const deleteTarget = ref<UserRecord | null>(null)
const isDeleting = ref(false)
const editingUser = ref<UserRecord | null>(null)
const balanceUser = ref<UserRecord | null>(null)
const transactions = ref<UserTransaction[]>([])
const transactionsPage = ref(1)
const transactionsPageSize = ref(10)
const transactionsTotal = ref(0)
const loadingTransactions = ref(false)
const users = ref<UserRecord[]>([])
const feedback = ref<{ type: 'success' | 'error'; message: string } | null>(null)

const form = reactive<UserFormValues>({
  username: '',
  display_name: '',
  email: '',
  role: 'user',
  notes: '',
  password: '',
})

const balanceForm = reactive({
  amount: '',
  description: '',
})

// Reset-password dialog state. ``resetUser`` doubles as both the open flag
// and the target — null means closed, populated means show dialog for user.
const resetUser = ref<UserRecord | null>(null)
const resetPasswordValue = ref('')

// ── Quota dialog state ──────────────────────────────────────────────────────
const quotasDialogOpen = ref(false)
const quotas = ref<UserRequestQuota[]>([])
const loadingQuotas = ref(false)
const grantForm = reactive({
  model_scope: '',
  total_count: '',
  starts_at: '',
  expires_at: '',
  notes: '',
})
const isGranting = ref(false)

const connection = computed(() => ({
  baseUrl: adminBaseUrl.value.trim(),
  token: adminToken.value.trim(),
}))

const filteredUsers = computed(() => {
  const keyword = query.value.trim().toLowerCase()

  return users.value.filter((user) => {
    if (roleFilter.value !== 'all' && user.role !== roleFilter.value) return false
    if (statusFilter.value !== 'all' && user.status !== statusFilter.value) return false

    if (!keyword) return true

    const haystack = [user.username, user.display_name, user.email, user.notes]
      .filter(Boolean)
      .join(' ')
      .toLowerCase()

    return haystack.includes(keyword)
  })
})

const userStats = computed(() => {
  const total = users.value.length
  const active = users.value.filter((u) => u.status === 'active').length
  const admins = users.value.filter((u) => u.role === 'admin').length
  const totalBalance = users.value.reduce((sum, u) => sum + Number(u.balance || 0), 0)
  return { total, active, admins, totalBalance }
})

const transactionsTotalPages = computed(() => Math.max(1, Math.ceil(transactionsTotal.value / transactionsPageSize.value)))

const transactionsPageNumbers = computed(() => {
  const total = transactionsTotalPages.value
  const current = transactionsPage.value
  let start = Math.max(1, current - 2)
  let end = Math.min(total, start + 4)
  start = Math.max(1, end - 4)

  const pages: number[] = []
  for (let page = start; page <= end; page += 1) pages.push(page)
  return pages
})

function resetForm() {
  form.username = ''
  form.display_name = ''
  form.email = ''
  form.role = 'user'
  form.notes = ''
  form.password = ''
  editingUser.value = null
}

function openCreateDialog() {
  resetForm()
  dialogOpen.value = true
}

function openEditDialog(user: UserRecord) {
  editingUser.value = user
  form.username = user.username
  form.display_name = user.display_name ?? ''
  form.email = user.email ?? ''
  form.role = user.role
  form.notes = user.notes ?? ''
  // We never edit existing passwords through the standard form — admins use
  // the dedicated reset dialog so the input never round-trips the old hash.
  form.password = ''
  dialogOpen.value = true
}

function openResetPasswordDialog(user: UserRecord) {
  resetUser.value = user
  resetPasswordValue.value = ''
}

async function submitResetPassword() {
  if (!resetUser.value) return
  if (resetPasswordValue.value.length < 4) {
    setFeedback('error', t('users.passwordTooShort'))
    return
  }
  isSubmitting.value = true
  try {
    await adminResetUserPassword(connection.value, resetUser.value.id, resetPasswordValue.value)
    setFeedback('success', t('users.passwordReset', { name: resetUser.value.display_name }))
    resetUser.value = null
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : t('users.passwordResetFailed'))
  } finally {
    isSubmitting.value = false
  }
}

function openBalanceDialog(user: UserRecord) {
  balanceUser.value = user
  balanceForm.amount = ''
  balanceForm.description = ''
  balanceDialogOpen.value = true
}

async function openTransactionsDialog(user: UserRecord) {
  balanceUser.value = user
  transactionsDialogOpen.value = true
  transactions.value = []
  transactionsPage.value = 1
  transactionsTotal.value = 0
  await fetchTransactions(1)
}

async function fetchTransactions(page = transactionsPage.value) {
  if (!balanceUser.value) return
  loadingTransactions.value = true
  try {
    const result = await getUserTransactions(connection.value, balanceUser.value.id, {
      page,
      page_size: transactionsPageSize.value,
    })
    transactions.value = result.items
    transactionsPage.value = result.page
    transactionsTotal.value = result.total
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : t('users.transactionLoadFailed'))
  } finally {
    loadingTransactions.value = false
  }
}

function loadTransactionsPage(page: number) {
  if (loadingTransactions.value) return
  const nextPage = Math.min(Math.max(page, 1), transactionsTotalPages.value)
  if (nextPage === transactionsPage.value) return
  fetchTransactions(nextPage)
}

function setFeedback(type: 'success' | 'error', message: string) {
  feedback.value = { type, message }
}

async function openQuotasDialog(user: UserRecord) {
  balanceUser.value = user
  quotasDialogOpen.value = true
  grantForm.model_scope = ''
  grantForm.total_count = ''
  grantForm.starts_at = ''
  grantForm.expires_at = ''
  grantForm.notes = ''
  loadingQuotas.value = true
  quotas.value = []
  try {
    quotas.value = await listAdminUserQuotas(connection.value, user.id)
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : t('users.quotaLoadFailed'))
  } finally {
    loadingQuotas.value = false
  }
}

async function handleGrantQuota() {
  if (!balanceUser.value || !grantForm.model_scope || !grantForm.total_count) return
  const startsAt = grantForm.starts_at ? Date.parse(grantForm.starts_at) : null
  const expiresAt = grantForm.expires_at ? Date.parse(grantForm.expires_at) : null
  if ((grantForm.starts_at && Number.isNaN(startsAt)) || (grantForm.expires_at && Number.isNaN(expiresAt))) {
    setFeedback('error', t('users.invalidQuotaDate'))
    return
  }
  if (startsAt !== null && expiresAt !== null && expiresAt <= startsAt) {
    setFeedback('error', t('users.invalidQuotaDateRange'))
    return
  }
  isGranting.value = true
  try {
    const payload: GrantQuotaPayload = {
      model_scope: grantForm.model_scope,
      total_count: Number(grantForm.total_count),
    }
    if (startsAt !== null) payload.starts_at = Math.floor(startsAt / 1000)
    if (expiresAt !== null) payload.expires_at = Math.floor(expiresAt / 1000)
    if (grantForm.notes) payload.notes = grantForm.notes
    await grantAdminUserQuota(connection.value, balanceUser.value.id, payload)
    setFeedback('success', t('users.grantSuccess'))
    quotas.value = await listAdminUserQuotas(connection.value, balanceUser.value.id)
    grantForm.model_scope = ''
    grantForm.total_count = ''
    grantForm.starts_at = ''
    grantForm.expires_at = ''
    grantForm.notes = ''
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : t('users.grantFailed'))
  } finally {
    isGranting.value = false
  }
}

async function fetchUsers() {
  isLoading.value = true
  feedback.value = null
  try {
    users.value = await listUsers(connection.value)
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : t('users.loadFailed'))
  } finally {
    isLoading.value = false
  }
}

async function submitForm() {
  isSubmitting.value = true
  feedback.value = null
  try {
    if (editingUser.value) {
      await updateUser(connection.value, editingUser.value.id, {
        display_name: form.display_name,
        email: form.email || undefined,
        role: form.role,
        notes: form.notes || undefined,
      })
      setFeedback('success', t('users.updated', { name: form.display_name }))
    } else {
      if (!form.password || form.password.length < 4) {
        setFeedback('error', t('users.passwordTooShort'))
        isSubmitting.value = false
        return
      }
      await createUser(connection.value, {
        username: form.username,
        display_name: form.display_name,
        email: form.email,
        role: form.role,
        notes: form.notes,
        password: form.password,
      })
      setFeedback('success', t('users.created', { name: form.display_name }))
    }
    dialogOpen.value = false
    resetForm()
    await fetchUsers()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : t('users.saveFailed'))
  } finally {
    isSubmitting.value = false
  }
}

async function handleDelete(user: UserRecord) {
  deleteTarget.value = user
}

async function confirmDelete() {
  if (!deleteTarget.value) return
  const user = deleteTarget.value
  isDeleting.value = true
  actionUserId.value = user.id
  feedback.value = null
  try {
    await deleteUser(connection.value, user.id)
    users.value = users.value.filter((item) => item.id !== user.id)
    setFeedback('success', t('users.deleted', { name: user.display_name }))
    deleteTarget.value = null
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : t('users.deleteFailed'))
  } finally {
    isDeleting.value = false
    actionUserId.value = null
  }
}

async function handleAdjustBalance() {
  if (!balanceUser.value) return
  isSubmitting.value = true
  feedback.value = null
  try {
    const result = await adjustBalance(
      connection.value,
      balanceUser.value.id,
      balanceForm.amount,
      balanceForm.description || undefined,
    )
    balanceDialogOpen.value = false
    setFeedback('success', t('users.balanceAdjusted', { amount: balanceForm.amount, balance: result.balance }))
    await fetchUsers()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : t('users.adjustFailed'))
  } finally {
    isSubmitting.value = false
  }
}

async function handleToggleStatus(user: UserRecord) {
  actionUserId.value = user.id
  feedback.value = null
  try {
    const nextStatus = user.status === 'active' ? 'disabled' : 'active'
    await updateUser(connection.value, user.id, { status: nextStatus })
    user.status = nextStatus as 'active' | 'disabled'
    setFeedback('success', t('users.statusUpdated', { name: user.display_name, status: nextStatus === 'active' ? t('common.enabled') : t('common.disabled') }))
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : t('users.statusFailed'))
  } finally {
    actionUserId.value = null
  }
}

fetchUsers()
</script>

<template>
  <div class="space-y-5">
    <!-- Page Header -->
    <div class="flex flex-wrap items-center justify-between gap-4">
      <div>
        <h1 class="text-xl font-semibold tracking-tight">{{ t('users.title') }}</h1>
        <p class="mt-0.5 text-sm text-muted-foreground">{{ t('users.description') }}</p>
      </div>
      <div class="flex items-center gap-6 text-sm">
        <div class="text-center">
          <div class="text-lg font-semibold">{{ userStats.total }}</div>
          <div class="text-xs text-muted-foreground">{{ t('common.total') }}</div>
        </div>
        <div class="text-center">
          <div class="text-lg font-semibold text-emerald-600">{{ userStats.active }}</div>
          <div class="text-xs text-muted-foreground">{{ t('common.active') }}</div>
        </div>
        <div class="text-center">
          <div class="text-lg font-semibold">{{ userStats.admins }}</div>
          <div class="text-xs text-muted-foreground">{{ t('common.admin') }}</div>
        </div>
        <div class="text-center">
          <div class="text-lg font-semibold">{{ userStats.totalBalance.toFixed(2) }}</div>
          <div class="text-xs text-muted-foreground">{{ t('users.totalBalance') }}</div>
        </div>
      </div>
    </div>

    <section>
      <Card class="border-border/60 shadow-sm">
        <CardHeader class="space-y-4">
          <div class="flex flex-wrap items-start justify-between gap-3">
            <CardTitle class="text-base font-medium">{{ t('users.cardTitle') }}</CardTitle>
            <Button @click="openCreateDialog">
              <Plus class="mr-2 size-4" />
              {{ t('users.newUser') }}
            </Button>
          </div>

          <div class="grid gap-3 lg:grid-cols-[minmax(0,1fr)_160px_160px]">
            <div class="relative">
              <Search class="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
              <Input v-model="query" class="pl-9" :placeholder="t('users.searchPlaceholder')" />
            </div>

            <Select v-model="roleFilter">
              <SelectTrigger>
                <SelectValue :placeholder="t('common.filterByRole')" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">{{ t('users.allRoles') }}</SelectItem>
                <SelectItem value="user">{{ t('users.normalUser') }}</SelectItem>
                <SelectItem value="admin">{{ t('common.admin') }}</SelectItem>
              </SelectContent>
            </Select>

            <Select v-model="statusFilter">
              <SelectTrigger>
                <SelectValue :placeholder="t('common.filterByStatus')" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">{{ t('users.allStatuses') }}</SelectItem>
                <SelectItem value="active">{{ t('common.active') }}</SelectItem>
                <SelectItem value="disabled">{{ t('common.disabled') }}</SelectItem>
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
          <ScrollArea class="w-full whitespace-nowrap">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>{{ t('users.username') }}</TableHead>
                  <TableHead>{{ t('users.displayName') }}</TableHead>
                  <TableHead>{{ t('common.email') }}</TableHead>
                  <TableHead>{{ t('common.role') }}</TableHead>
                  <TableHead>{{ t('common.status') }}</TableHead>
                  <TableHead>{{ t('common.balance') }}</TableHead>
                  <TableHead>{{ t('common.createdAt') }}</TableHead>
                  <TableHead class="text-right">{{ t('common.actions') }}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                <TableRow v-for="user in filteredUsers" :key="user.id">
                  <TableCell class="align-top font-medium">{{ user.username }}</TableCell>
                  <TableCell class="min-w-[140px] align-top">{{ user.display_name }}</TableCell>
                  <TableCell class="align-top text-muted-foreground">
                    {{ user.email || '—' }}
                  </TableCell>
                  <TableCell class="align-top">
                    <Badge :variant="user.role === 'admin' ? 'default' : 'secondary'">
                      {{ user.role === 'admin' ? t('common.admin') : t('common.user') }}
                    </Badge>
                  </TableCell>
                  <TableCell class="align-top">
                    <button
                      :class="[
                        'inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium transition-colors',
                        user.status === 'active'
                          ? 'bg-emerald-100 text-emerald-700 hover:bg-emerald-200'
                          : 'bg-rose-100 text-rose-700 hover:bg-rose-200',
                      ]"
                      :disabled="actionUserId === user.id"
                      @click="handleToggleStatus(user)"
                    >
                      <span :class="['size-1.5 rounded-full', user.status === 'active' ? 'bg-emerald-500' : 'bg-rose-500']" />
                      {{ user.status === 'active' ? t('common.active') : t('common.disabled') }}
                    </button>
                  </TableCell>
                  <TableCell class="align-top font-mono text-sm">
                    {{ Number(user.balance || 0).toFixed(2) }}
                  </TableCell>
                  <TableCell class="align-top text-xs text-muted-foreground">
                    {{ user.created_at ? new Date(user.created_at * 1000).toLocaleString(locale) : '—' }}
                  </TableCell>
                  <TableCell class="min-w-[280px] text-right align-top">
                    <div class="flex justify-end gap-2">
                      <Button variant="secondary" size="sm" @click="openTransactionsDialog(user)">
                        <History class="mr-2 size-4" /> {{ t('users.transactions') }}
                      </Button>
                      <Button variant="secondary" size="sm" @click="openQuotasDialog(user)">
                        <TicketCheck class="mr-2 size-4" /> {{ t('users.quotas') }}
                      </Button>
                      <Button variant="secondary" size="sm" @click="openBalanceDialog(user)">
                        <Wallet class="mr-2 size-4" /> {{ t('users.adjustBalance') }}
                      </Button>
                      <Button variant="secondary" size="sm" @click="openEditDialog(user)">
                        <PencilLine class="mr-2 size-4" /> {{ t('common.edit') }}
                      </Button>
                      <Button variant="secondary" size="sm" @click="openResetPasswordDialog(user)">
                        <KeyRound class="mr-2 size-4" /> {{ t('users.resetPasswordButton') }}
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        class="text-destructive hover:text-destructive"
                        :disabled="actionUserId === user.id"
                        @click="handleDelete(user)"
                      >
                        <Trash2 class="mr-2 size-4" /> {{ t('common.delete') }}
                      </Button>
                    </div>
                  </TableCell>
                </TableRow>

                <TableRow v-if="!filteredUsers.length">
                  <TableCell colspan="8" class="py-14 text-center text-sm text-muted-foreground">
                    {{ isLoading ? t('users.loadingUsers') : t('users.noUsers') }}
                  </TableCell>
                </TableRow>
              </TableBody>
            </Table>
          </ScrollArea>
        </CardContent>
      </Card>
    </section>

    <!-- Create / Edit Dialog -->
    <Dialog v-model:open="dialogOpen">
      <DialogContent class="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{{ editingUser ? t('users.editTitle') : t('users.createTitle') }}</DialogTitle>
          <DialogDescription>
            {{ editingUser ? t('users.editDescription') : t('users.createDescription') }}
          </DialogDescription>
        </DialogHeader>

        <div class="grid gap-4 py-2">
          <div class="space-y-2">
            <Label for="username">{{ t('users.username') }}</Label>
            <Input
              id="username"
              v-model="form.username"
              :placeholder="t('users.usernamePlaceholder')"
              :disabled="!!editingUser"
            />
          </div>

          <div class="space-y-2">
            <Label for="display-name">{{ t('users.displayName') }}</Label>
            <Input id="display-name" v-model="form.display_name" :placeholder="t('users.displayNamePlaceholder')" />
          </div>

          <div class="space-y-2">
            <Label for="email">{{ t('common.email') }}</Label>
            <Input id="email" v-model="form.email" type="email" placeholder="user@example.com" />
          </div>

          <div class="space-y-2">
            <Label>{{ t('common.role') }}</Label>
            <Select v-model="form.role">
              <SelectTrigger>
                <SelectValue :placeholder="t('users.selectRole')" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="user">{{ t('users.normalUser') }}</SelectItem>
                <SelectItem value="admin">{{ t('common.admin') }}</SelectItem>
              </SelectContent>
            </Select>
          </div>

          <div v-if="!editingUser" class="space-y-2">
            <Label for="password">{{ t('users.passwordLabel') }}</Label>
            <Input
              id="password"
              v-model="form.password"
              type="password"
              autocomplete="new-password"
              :placeholder="t('users.passwordPlaceholder')"
            />
            <p class="text-xs text-muted-foreground">{{ t('users.passwordHint') }}</p>
          </div>

          <div class="space-y-2">
            <Label for="notes">{{ t('users.notes') }}</Label>
            <Textarea id="notes" v-model="form.notes" rows="3" :placeholder="t('users.notesPlaceholder')" />
          </div>
        </div>

        <DialogFooter>
          <Button variant="secondary" @click="dialogOpen = false">{{ t('common.cancel') }}</Button>
          <Button :disabled="isSubmitting" @click="submitForm">
            <LoaderCircle v-if="isSubmitting" class="mr-2 size-4 animate-spin" />
            {{ editingUser ? t('common.saveChanges') : t('users.createButton') }}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <!-- Reset Password Dialog -->
    <Dialog :open="!!resetUser" @update:open="(v) => !v && (resetUser = null)">
      <DialogContent class="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{{ t('users.resetPasswordTitle', { name: resetUser?.display_name }) }}</DialogTitle>
          <DialogDescription>{{ t('users.resetPasswordDescription') }}</DialogDescription>
        </DialogHeader>

        <div class="grid gap-4 py-2">
          <div class="space-y-2">
            <Label for="reset-password">{{ t('users.passwordLabel') }}</Label>
            <Input
              id="reset-password"
              v-model="resetPasswordValue"
              type="password"
              autocomplete="new-password"
              :placeholder="t('users.passwordPlaceholder')"
              @keydown.enter="submitResetPassword"
            />
            <p class="text-xs text-muted-foreground">{{ t('users.passwordHint') }}</p>
          </div>
        </div>

        <DialogFooter>
          <Button variant="secondary" @click="resetUser = null">{{ t('common.cancel') }}</Button>
          <Button :disabled="isSubmitting" @click="submitResetPassword">
            <LoaderCircle v-if="isSubmitting" class="mr-2 size-4 animate-spin" />
            {{ t('users.resetPasswordSubmit') }}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <!-- Balance Adjustment Dialog -->
    <Dialog v-model:open="balanceDialogOpen">
      <DialogContent class="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{{ t('users.balanceTitle', { name: balanceUser?.display_name }) }}</DialogTitle>
          <DialogDescription>
            {{ t('users.balanceDescription', { balance: Number(balanceUser?.balance || 0).toFixed(2) }) }}
          </DialogDescription>
        </DialogHeader>

        <div class="grid gap-4 py-2">
          <div class="space-y-2">
            <Label for="balance-amount">{{ t('users.amount') }}</Label>
            <Input id="balance-amount" v-model="balanceForm.amount" type="text" :placeholder="t('users.amountPlaceholder')" />
            <p class="text-xs text-muted-foreground">{{ t('users.amountHelp') }}</p>
          </div>
          <div class="space-y-2">
            <Label for="balance-desc">{{ t('users.descriptionLabel') }}</Label>
            <Input id="balance-desc" v-model="balanceForm.description" :placeholder="t('users.descriptionPlaceholder')" />
          </div>
        </div>

        <DialogFooter>
          <Button variant="secondary" @click="balanceDialogOpen = false">{{ t('common.cancel') }}</Button>
          <Button :disabled="isSubmitting" @click="handleAdjustBalance">
            <LoaderCircle v-if="isSubmitting" class="mr-2 size-4 animate-spin" />
            {{ t('users.confirmAdjust') }}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <!-- Transactions Dialog -->
    <Dialog v-model:open="transactionsDialogOpen">
      <DialogContent class="w-[calc(100vw-2rem)] overflow-hidden sm:max-w-4xl">
        <DialogHeader>
          <DialogTitle>{{ t('users.transactionTitle', { name: balanceUser?.display_name }) }}</DialogTitle>
          <DialogDescription>
            {{ t('users.currentBalance', { balance: Number(balanceUser?.balance || 0).toFixed(2) }) }}
          </DialogDescription>
        </DialogHeader>

        <div class="max-h-[55vh] overflow-auto rounded-md border">
          <Table class="min-w-[820px] table-fixed">
            <TableHeader>
              <TableRow>
                <TableHead class="w-[120px]">{{ t('common.type') }}</TableHead>
                <TableHead class="w-[110px]">{{ t('users.amount') }}</TableHead>
                <TableHead class="w-[120px]">{{ t('users.balanceBefore') }}</TableHead>
                <TableHead class="w-[120px]">{{ t('users.balanceAfter') }}</TableHead>
                <TableHead class="w-[220px]">{{ t('users.descriptionLabel') }}</TableHead>
                <TableHead class="w-[150px]">{{ t('logs.time') }}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              <TableRow v-for="txn in transactions" :key="txn.id">
                <TableCell>
                  <Badge :variant="txn.type === 'deduction' ? 'destructive' : txn.type === 'admin_grant' ? 'default' : 'secondary'">
                    {{ txn.type }}
                  </Badge>
                </TableCell>
                <TableCell :class="['font-mono text-sm', Number(txn.amount) >= 0 ? 'text-emerald-600' : 'text-rose-600']">
                  {{ Number(txn.amount) >= 0 ? '+' : '' }}{{ txn.amount }}
                </TableCell>
                <TableCell class="font-mono text-sm">{{ Number(txn.balance_before).toFixed(2) }}</TableCell>
                <TableCell class="font-mono text-sm">{{ Number(txn.balance_after).toFixed(2) }}</TableCell>
                <TableCell class="whitespace-normal break-words text-muted-foreground">
                  {{ txn.description || '—' }}
                </TableCell>
                <TableCell class="whitespace-nowrap text-xs text-muted-foreground">
                  {{ txn.created_at ? new Date(txn.created_at * 1000).toLocaleString(locale) : '—' }}
                </TableCell>
              </TableRow>

              <TableRow v-if="!loadingTransactions && !transactions.length">
                <TableCell colspan="6" class="py-10 text-center text-sm text-muted-foreground">
                  {{ t('users.noTransactions') }}
                </TableCell>
              </TableRow>

              <TableRow v-if="loadingTransactions">
                <TableCell colspan="6" class="py-10 text-center text-sm text-muted-foreground">
                  <LoaderCircle class="mr-2 inline size-4 animate-spin" />
                  {{ t('common.loading') }}
                </TableCell>
              </TableRow>
            </TableBody>
          </Table>
        </div>

        <div v-if="transactionsTotal > transactionsPageSize" class="flex flex-wrap items-center justify-between gap-3">
          <div class="text-sm text-muted-foreground">
            {{ t('logs.pagination', { total: transactionsTotal, current: transactionsPage, pages: transactionsTotalPages }) }}
          </div>
          <div class="flex flex-wrap items-center justify-end gap-1.5">
            <Button
              variant="outline"
              size="sm"
              class="h-8 w-8 p-0"
              :disabled="transactionsPage <= 1 || loadingTransactions"
              @click="loadTransactionsPage(transactionsPage - 1)"
            >
              <ChevronLeft class="size-4" />
            </Button>
            <Button
              v-for="page in transactionsPageNumbers"
              :key="page"
              :variant="page === transactionsPage ? 'default' : 'outline'"
              size="sm"
              class="h-8 min-w-8 px-2"
              :disabled="loadingTransactions"
              @click="loadTransactionsPage(page)"
            >
              {{ page }}
            </Button>
            <Button
              variant="outline"
              size="sm"
              class="h-8 w-8 p-0"
              :disabled="transactionsPage >= transactionsTotalPages || loadingTransactions"
              @click="loadTransactionsPage(transactionsPage + 1)"
            >
              <ChevronRight class="size-4" />
            </Button>
          </div>
        </div>

        <DialogFooter>
          <Button variant="secondary" @click="transactionsDialogOpen = false">{{ t('common.close') }}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <!-- Quotas Dialog -->
    <Dialog v-model:open="quotasDialogOpen">
      <DialogContent class="sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>{{ t('users.quotaTitle', { name: balanceUser?.display_name }) }}</DialogTitle>
        </DialogHeader>

        <ScrollArea class="max-h-[250px]">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{{ t('user.credits.modelScope') }}</TableHead>
                <TableHead>{{ t('user.credits.totalCount') }}</TableHead>
                <TableHead>{{ t('user.credits.usedCount') }}</TableHead>
                <TableHead>{{ t('user.credits.remainingCount') }}</TableHead>
                <TableHead>{{ t('user.credits.status') }}</TableHead>
                <TableHead>{{ t('user.credits.expiresAt') }}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              <TableRow v-for="q in quotas" :key="q.id">
                <TableCell class="font-mono text-sm">{{ q.model_scope }}</TableCell>
                <TableCell class="font-mono text-sm">{{ q.total_count }}</TableCell>
                <TableCell class="font-mono text-sm">{{ q.used_count }}</TableCell>
                <TableCell class="font-mono text-sm">{{ q.remaining_count }}</TableCell>
                <TableCell>
                  <span
                    :class="[
                      'inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium',
                      q.status === 'active' ? 'bg-emerald-100 text-emerald-700' :
                      q.status === 'expired' ? 'bg-rose-100 text-rose-700' :
                      'bg-amber-100 text-amber-700',
                    ]"
                  >{{ q.status }}</span>
                </TableCell>
                <TableCell class="whitespace-nowrap text-xs text-muted-foreground">
                  {{ q.expires_at ? new Date(q.expires_at * 1000).toLocaleString(locale) : '—' }}
                </TableCell>
              </TableRow>

              <TableRow v-if="!loadingQuotas && !quotas.length">
                <TableCell colspan="6" class="py-10 text-center text-sm text-muted-foreground">
                  {{ t('users.noQuotas') }}
                </TableCell>
              </TableRow>

              <TableRow v-if="loadingQuotas">
                <TableCell colspan="6" class="py-10 text-center text-sm text-muted-foreground">
                  <LoaderCircle class="mr-2 inline size-4 animate-spin" />
                  {{ t('common.loading') }}
                </TableCell>
              </TableRow>
            </TableBody>
          </Table>
        </ScrollArea>

        <div class="mt-4 space-y-3 rounded-lg border p-4">
          <p class="text-sm font-medium">{{ t('users.grantQuotaTitle') }}</p>
          <div class="grid grid-cols-2 gap-3">
            <div class="space-y-1">
              <Label for="quota-scope">{{ t('users.modelScope') }}</Label>
              <Input id="quota-scope" v-model="grantForm.model_scope" :placeholder="t('users.modelScopePlaceholder')" />
            </div>
            <div class="space-y-1">
              <Label for="quota-count">{{ t('users.totalCount') }}</Label>
              <Input id="quota-count" v-model="grantForm.total_count" type="number" :placeholder="t('users.totalCountPlaceholder')" />
            </div>
            <div class="space-y-1">
              <Label for="quota-starts">{{ t('users.startsAt') }}</Label>
              <Input id="quota-starts" v-model="grantForm.starts_at" type="datetime-local" />
            </div>
            <div class="space-y-1">
              <Label for="quota-expires">{{ t('users.expiresAt') }}</Label>
              <Input id="quota-expires" v-model="grantForm.expires_at" type="datetime-local" />
            </div>
          </div>
          <div class="space-y-1">
            <Label for="quota-notes">{{ t('users.quotaNotes') }}</Label>
            <Input id="quota-notes" v-model="grantForm.notes" :placeholder="t('users.quotaNotesPlaceholder')" />
          </div>
          <Button :disabled="isGranting || !grantForm.model_scope || !grantForm.total_count" @click="handleGrantQuota">
            <LoaderCircle v-if="isGranting" class="mr-2 size-4 animate-spin" />
            {{ t('users.grantButton') }}
          </Button>
        </div>

        <DialogFooter>
          <Button variant="secondary" @click="quotasDialogOpen = false">{{ t('common.close') }}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <!-- Delete Confirm Dialog -->
    <ConfirmDialog
      :open="!!deleteTarget"
      :title="t('users.deleteConfirmTitle')"
      :description="t('users.deleteConfirm', { name: deleteTarget?.display_name })"
      :confirm-label="t('common.delete')"
      :cancel-label="t('common.cancel')"
      variant="destructive"
      :loading="isDeleting"
      @confirm="confirmDelete"
      @cancel="deleteTarget = null"
    />
  </div>
</template>
