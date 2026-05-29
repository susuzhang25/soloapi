<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import {
  AlertTriangle,
  CheckCircle2,
  Copy,
  Eye,
  EyeOff,
  LoaderCircle,
  Plus,
  RefreshCw,
  Trash2,
} from 'lucide-vue-next'
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { copyTextToClipboard } from '@/lib/clipboard'
import { listMyKeys, createMyKey, deleteMyKey, type UserApiKey, type UserApiKeyCreated } from '@/lib/user-api'

const adminBaseUrl = useStorage('soloapi.admin.base-url', '')
const adminToken = useStorage('soloapi.admin.token', '')
const { t, locale } = useI18n()

const keys = ref<UserApiKey[]>([])
const isLoading = ref(false)
const feedback = ref<{ type: 'success' | 'error'; message: string } | null>(null)

const showNewKeyForm = ref(false)
const newKeyName = ref('')
const newKeyDailyLimit = ref('')
const isCreating = ref(false)
const justCreated = ref<UserApiKeyCreated | null>(null)
const copiedCreated = ref(false)

const copiedKeyId = ref<string | null>(null)
const revealedKeyIds = ref<Set<string>>(new Set())

const connection = computed(() => ({
  baseUrl: adminBaseUrl.value.trim(),
  token: adminToken.value.trim(),
}))

function setFeedback(type: 'success' | 'error', message: string) {
  feedback.value = { type, message }
}

async function fetchKeys() {
  isLoading.value = true
  feedback.value = null
  try {
    keys.value = await listMyKeys(connection.value)
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : 'Failed to load keys')
  } finally {
    isLoading.value = false
  }
}

async function handleCreate() {
  if (!newKeyName.value.trim()) return
  isCreating.value = true
  feedback.value = null
  try {
    const limit = newKeyDailyLimit.value.trim() || undefined
    justCreated.value = await createMyKey(connection.value, newKeyName.value.trim(), limit)
    setFeedback('success', `${t('common.key')} ${t('common.create')} ${t('common.success')}`)
    newKeyName.value = ''
    newKeyDailyLimit.value = ''
    await fetchKeys()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : 'Failed to create key')
  } finally {
    isCreating.value = false
  }
}

async function handleDelete(keyId: string) {
  feedback.value = null
  try {
    await deleteMyKey(connection.value, keyId)
    setFeedback('success', t('common.deleted'))
    await fetchKeys()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : 'Failed to delete key')
  }
}

async function copyToClipboard(text: string, keyId?: string) {
  try {
    await copyTextToClipboard(text)
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : 'Failed to copy')
    return
  }

  if (keyId) {
    copiedKeyId.value = keyId
    setTimeout(() => { copiedKeyId.value = null }, 2000)
  } else {
    copiedCreated.value = true
    setTimeout(() => { copiedCreated.value = false }, 2000)
  }
}

function toggleReveal(keyId: string) {
  const s = new Set(revealedKeyIds.value)
  if (s.has(keyId)) {
    s.delete(keyId)
  } else {
    s.add(keyId)
  }
  revealedKeyIds.value = s
}

function maskKey(keyValue: string | null): string {
  if (!keyValue) return '—'
  if (keyValue.length <= 8) return '****'
  return keyValue.slice(0, 12) + '****' + keyValue.slice(-4)
}

function formatTime(ts: number | null): string {
  if (!ts) return '—'
  return new Date(ts * 1000).toLocaleString(locale.value)
}

onMounted(fetchKeys)
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-wrap items-center justify-between gap-4">
      <div>
        <h1 class="text-xl font-semibold tracking-tight">{{ t('user.keys.title') }}</h1>
        <p class="mt-0.5 text-sm text-muted-foreground">{{ t('user.keys.description') }}</p>
      </div>
      <div class="flex items-center gap-2">
        <Button variant="outline" size="sm" @click="fetchKeys">
          <RefreshCw class="mr-2 size-4" />
          {{ t('common.refresh') }}
        </Button>
        <Button size="sm" @click="showNewKeyForm = !showNewKeyForm; justCreated = null">
          <Plus class="mr-2 size-4" />
          {{ t('common.create') }}
        </Button>
      </div>
    </div>

    <!-- New key form -->
    <Card v-if="showNewKeyForm" class="border-border/60 shadow-sm">
      <CardHeader>
        <CardTitle class="text-base font-medium">{{ t('user.keys.addTitle') }}</CardTitle>
      </CardHeader>
      <CardContent class="space-y-3">
        <div v-if="justCreated" class="space-y-3">
          <div class="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-900">
            <div class="mb-2 font-medium">{{ t('user.keys.createdSuccess') }}</div>
            <div class="flex items-center gap-2 font-mono text-xs">
              <code class="flex-1 break-all rounded bg-white px-2 py-1 border">{{ justCreated.raw_key }}</code>
              <Button variant="outline" size="sm" @click="copyToClipboard(justCreated.raw_key)">
                <Copy class="mr-1 size-3" />
                {{ copiedCreated ? t('common.copied') : t('common.copy') }}
              </Button>
            </div>
          </div>
          <Button variant="ghost" size="sm" @click="showNewKeyForm = false; justCreated = null">
            {{ t('common.close') }}
          </Button>
        </div>
        <div v-else class="space-y-3">
          <div>
            <label class="mb-1 block text-sm font-medium">{{ t('common.name') }}</label>
            <Input v-model="newKeyName" :placeholder="t('user.keys.namePlaceholder')" />
          </div>
          <div>
            <label class="mb-1 block text-sm font-medium">{{ t('user.keys.dailyLimit') }}</label>
            <Input
              v-model="newKeyDailyLimit"
              :placeholder="t('user.keys.dailyLimitPlaceholder')"
              @keydown.enter="handleCreate"
            />
          </div>
          <div class="flex items-center gap-2">
            <Button :disabled="isCreating || !newKeyName.trim()" @click="handleCreate">
              <LoaderCircle v-if="isCreating" class="mr-2 size-4 animate-spin" />
              {{ t('common.confirm') }}
            </Button>
            <Button variant="ghost" size="sm" @click="showNewKeyForm = false">{{ t('common.cancel') }}</Button>
          </div>
        </div>
      </CardContent>
    </Card>

    <!-- Feedback -->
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

    <!-- Key list -->
    <Card class="border-border/60 shadow-sm">
      <CardContent>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>{{ t('common.name') }}</TableHead>
              <TableHead>{{ t('user.keys.keyLabel') }}</TableHead>
              <TableHead>{{ t('common.status') }}</TableHead>
              <TableHead>{{ t('user.keys.dailyLimit') }}</TableHead>
              <TableHead>{{ t('common.requests') }}</TableHead>
              <TableHead>{{ t('common.createdAt') }}</TableHead>
              <TableHead>{{ t('user.keys.lastUsedAt') }}</TableHead>
              <TableHead>{{ t('common.actions') }}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            <TableRow v-for="k in keys" :key="k.id">
              <TableCell class="font-medium">{{ k.name || '—' }}</TableCell>
              <TableCell>
                <div class="flex items-center gap-1">
                  <code class="max-w-[220px] truncate rounded bg-muted px-2 py-0.5 font-mono text-xs">
                    {{ revealedKeyIds.has(k.id) ? (k.key_value || '—') : maskKey(k.key_value) }}
                  </code>
                  <Button variant="ghost" size="icon" class="size-7" @click="toggleReveal(k.id)">
                    <EyeOff v-if="revealedKeyIds.has(k.id)" class="size-3.5" />
                    <Eye v-else class="size-3.5" />
                  </Button>
                  <Button variant="ghost" size="icon" class="size-7" @click="copyToClipboard(k.key_value || '', k.id)">
                    <Copy class="size-3.5" :class="copiedKeyId === k.id ? 'text-emerald-500' : ''" />
                  </Button>
                </div>
              </TableCell>
              <TableCell>
                <Badge :variant="k.is_active ? 'default' : 'secondary'" class="text-xs">
                  {{ k.is_active ? t('common.active') : t('common.disabled') }}
                </Badge>
              </TableCell>
              <TableCell class="text-sm">{{ k.daily_limit_usd ? `$${k.daily_limit_usd}` : '—' }}</TableCell>
              <TableCell class="text-sm">{{ k.total_requests }}</TableCell>
              <TableCell class="text-sm text-muted-foreground">{{ formatTime(k.created_at) }}</TableCell>
              <TableCell class="text-sm text-muted-foreground">{{ formatTime(k.last_used_at) }}</TableCell>
              <TableCell>
                <Button variant="ghost" size="sm" class="text-rose-600" @click="handleDelete(k.id)">
                  <Trash2 class="size-4" />
                </Button>
              </TableCell>
            </TableRow>
            <TableRow v-if="!isLoading && !keys.length">
              <TableCell colspan="8" class="py-14 text-center text-sm text-muted-foreground">
                {{ t('user.keys.noKeys') }}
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
      </CardContent>
    </Card>
  </div>
</template>
