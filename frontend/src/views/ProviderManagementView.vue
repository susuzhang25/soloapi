<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import {
  AlertTriangle,
  CheckCircle2,
  Eye,
  EyeOff,
  FlaskConical,
  KeyRound,
  LoaderCircle,
  PencilLine,
  Plus,
  Search,
  ServerCog,
  Trash2,
  X,
  ShieldOff,
} from 'lucide-vue-next'
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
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
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Switch } from '@/components/ui/switch'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { Textarea } from '@/components/ui/textarea'
import { displayProviderName } from '@/lib/provider-display'
import {
  addProviderKey,
  createDefaultProviderForm,
  createProvider,
  deleteProvider,
  deleteProviderKey,
  getProviderHealth,
  listProviderKeys,
  listProviders,
  reloadProviders,
  resetCircuitBreakers,
  revealProviderKey,
  testProvider,
  toProviderFormValues,
  toggleProvider,
  toggleProviderKey,
  updateProvider,
  type ProviderCategory,
  type ProviderFormValues,
  type ProviderHealthEntry,
  type ProviderKeyRecord,
  type ProviderRecord,
  type ProviderType,
  type TestProviderResult,
} from '@/lib/provider-api'

const adminBaseUrl = useStorage('soloapi.admin.base-url', '')
const adminToken = useStorage('soloapi.admin.token', '')
const { t } = useI18n()

const query = ref('')
const enabledFilter = ref<'all' | 'enabled' | 'disabled'>('all')
const dialogOpen = ref(false)
const dialogTab = ref<'info' | 'keys'>('info')
const isSubmitting = ref(false)
const isLoading = ref(false)
const actionProviderId = ref<string | null>(null)

// ── Health status ─────────────────────────────────────────────────────────────
const healthMap = ref<Record<string, ProviderHealthEntry>>({})
let healthTimer: ReturnType<typeof setInterval> | null = null

async function fetchHealth() {
  try {
    const resp = await getProviderHealth(connection.value)
    const map: Record<string, ProviderHealthEntry> = {}
    for (const entry of resp.providers) map[entry.id] = entry
    healthMap.value = map
  } catch (e) {
    // Health is best-effort; log but don't surface to user
    console.warn('[health] fetchHealth failed:', e)
  }
}

function startHealthPolling() {
  fetchHealth()
  if (healthTimer) clearInterval(healthTimer)
  healthTimer = setInterval(fetchHealth, 15_000)
}

function stopHealthPolling() {
  if (healthTimer) { clearInterval(healthTimer); healthTimer = null }
}

// ── Delete confirm dialogs ────────────────────────────────────────────────────
const deleteProviderTarget = ref<ProviderRecord | null>(null)
const isDeletingProvider = ref(false)
const deleteKeyTarget = ref<string | null>(null)
const isDeletingKey = ref(false)
const editingProvider = ref<ProviderRecord | null>(null)
const providers = ref<ProviderRecord[]>([])
const feedback = ref<{ type: 'success' | 'error'; message: string } | null>(null)

// API Key visibility in form
const showFormApiKey = ref(false)

// Provider Keys tab state
const providerKeys = ref<ProviderKeyRecord[]>([])
const keysLoading = ref(false)
const newKeyName = ref('')
const newKeyValue = ref('')
const newKeyAdding = ref(false)
const revealedKeys = ref<Record<string, string>>({})

// Test state
const testResults = ref<Record<string, { loading: boolean; results: TestProviderResult[] | null }>>({})

const form = reactive<ProviderFormValues>(createDefaultProviderForm())

const providerTypeOptions: Array<{ label: string; value: ProviderType }> = [
  { label: 'OpenAI', value: 'openai' },
  { label: 'OpenAI Compatible', value: 'openai_compatible' },
  { label: 'Anthropic', value: 'anthropic' },
  { label: 'Gemini', value: 'gemini' },
  { label: 'Azure', value: 'azure' },
  { label: 'Custom', value: 'custom' },
]

const categoryOptions = computed<Array<{ label: string; value: ProviderCategory }>>(() => [
  { label: t('providers.options.official'), value: 'official' },
  { label: t('providers.options.thirdParty'), value: 'third_party' },
  { label: t('providers.options.chinaOfficial'), value: 'cn_official' },
  { label: t('providers.options.custom'), value: 'custom' },
])

const connection = computed(() => ({
  baseUrl: adminBaseUrl.value.trim(),
  token: adminToken.value.trim(),
}))

const filteredProviders = computed(() => {
  const keyword = query.value.trim().toLowerCase()

  return providers.value.filter((provider) => {
    if (enabledFilter.value === 'enabled' && !provider.is_enabled) return false
    if (enabledFilter.value === 'disabled' && provider.is_enabled) return false
    if (!keyword) return true

    const haystack = [
      provider.name,
      displayProviderName(provider.name, provider.id),
      provider.provider_type,
      provider.base_url,
      provider.default_model,
      ...(provider.supported_models ?? []),
    ]
      .filter(Boolean)
      .join(' ')
      .toLowerCase()

    return haystack.includes(keyword)
  })
})

const providerStats = computed(() => {
  const total = providers.value.length
  const enabled = providers.value.filter((provider) => provider.is_enabled).length
  const failover = providers.value.filter((provider) => provider.in_failover_queue).length
  const official = providers.value.filter((provider) => provider.category === 'official').length
  return { total, enabled, failover, official }
})

// Computed property to parse supported models
const parsedSupportedModels = computed(() => {
  return form.supported_models_text
    .split(/[\n,]/)
    .map(m => m.trim())
    .filter(Boolean)
})

// Get provider model for a platform model (either from custom mapping or auto-generated)
function getProviderModelForPlatform(platformModel: string): string {
  const customMapping = form.model_mappings.find(m => m.platform_model === platformModel)
  if (customMapping) {
    return customMapping.provider_model
  }
  // Auto-generate: find the original model name
  const original = parsedSupportedModels.value.find(m => m.toLowerCase() === platformModel)
  return original || platformModel
}

// Add a new empty model mapping
function addModelMapping() {
  form.model_mappings.push({ platform_model: '', provider_model: '' })
}

// Remove a model mapping
function removeModelMapping(index: number) {
  form.model_mappings.splice(index, 1)
}

function applyFormValues(values: ProviderFormValues) {
  Object.assign(form, values)
}

function resetForm() {
  applyFormValues(createDefaultProviderForm())
  editingProvider.value = null
}

function openCreateDialog() {
  resetForm()
  dialogTab.value = 'info'
  showFormApiKey.value = false
  dialogOpen.value = true
}

function openEditDialog(provider: ProviderRecord) {
  editingProvider.value = provider
  applyFormValues(toProviderFormValues(provider))
  dialogTab.value = 'info'
  showFormApiKey.value = false
  providerKeys.value = []
  revealedKeys.value = {}
  newKeyName.value = ''
  newKeyValue.value = ''
  dialogOpen.value = true
  // load keys in background
  loadProviderKeys(provider.id)
}

function closeDialog() {
  dialogOpen.value = false
}

async function loadProviderKeys(providerId: string) {
  keysLoading.value = true
  try {
    providerKeys.value = await listProviderKeys(connection.value, providerId)
  } catch {
    // silent
  } finally {
    keysLoading.value = false
  }
}

async function handleRevealKey(keyId: string) {
  if (revealedKeys.value[keyId]) {
    delete revealedKeys.value[keyId]
    return
  }
  try {
    revealedKeys.value[keyId] = await revealProviderKey(connection.value, keyId)
  } catch (e) {
    setFeedback('error', e instanceof Error ? e.message : t('providers.keys.revealFailed'))
  }
}

async function handleAddKey() {
  if (!newKeyValue.value.trim() || !editingProvider.value) return
  newKeyAdding.value = true
  try {
    const k = await addProviderKey(connection.value, {
      provider_id: editingProvider.value.id,
      name: newKeyName.value.trim() || undefined,
      api_key: newKeyValue.value.trim(),
    })
    providerKeys.value.push(k)
    newKeyName.value = ''
    newKeyValue.value = ''
  } catch (e) {
    setFeedback('error', e instanceof Error ? e.message : t('providers.keys.addFailed'))
  } finally {
    newKeyAdding.value = false
  }
}

async function handleDeleteKey(keyId: string) {
  deleteKeyTarget.value = keyId
}

async function confirmDeleteKey() {
  if (!deleteKeyTarget.value) return
  const keyId = deleteKeyTarget.value
  isDeletingKey.value = true
  try {
    await deleteProviderKey(connection.value, keyId)
    providerKeys.value = providerKeys.value.filter((k) => k.id !== keyId)
    delete revealedKeys.value[keyId]
    deleteKeyTarget.value = null
  } catch (e) {
    setFeedback('error', e instanceof Error ? e.message : t('providers.keys.deleteFailed'))
  } finally {
    isDeletingKey.value = false
  }
}

async function handleToggleKey(key: ProviderKeyRecord) {
  try {
    const updated = await toggleProviderKey(connection.value, key.id, !key.is_active)
    const idx = providerKeys.value.findIndex((k) => k.id === key.id)
    if (idx !== -1) providerKeys.value[idx] = updated
  } catch (e) {
    setFeedback('error', e instanceof Error ? e.message : t('providers.keys.toggleFailed'))
  }
}

async function handleTest(provider: ProviderRecord) {
  testResults.value[provider.id] = { loading: true, results: null }
  try {
    const data = await testProvider(connection.value, provider.id)
    const results: TestProviderResult[] = 'results' in data ? data.results : [data]
    testResults.value[provider.id] = { loading: false, results }
  } catch (e) {
    testResults.value[provider.id] = {
      loading: false,
      results: [{ success: false, status_code: 0, latency_ms: 0, model: '', message: e instanceof Error ? e.message : 'Error' }],
    }
  }
}

function setFeedback(type: 'success' | 'error', message: string) {
  feedback.value = { type, message }
}

async function fetchProviders() {
  isLoading.value = true
  feedback.value = null

  try {
    providers.value = await listProviders(connection.value)
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : t('providers.loadFailed'))
  } finally {
    isLoading.value = false
  }
}

async function submitForm() {
  isSubmitting.value = true
  feedback.value = null

  try {
    if (editingProvider.value) {
      const response = await updateProvider(connection.value, editingProvider.value.id, form)
      // Check if new model mappings or pricings were created
      const createdMappings = response?.created_mappings || []
      const createdPricings = response?.created_pricings || []
      
      let message = t('providers.updated', { name: form.name })
      if (createdMappings.length > 0 || createdPricings.length > 0) {
        const details = []
        if (createdMappings.length > 0) {
          details.push(`Created ${createdMappings.length} model mapping(s): ${createdMappings.join(', ')}`)
        }
        if (createdPricings.length > 0) {
          details.push(`Created ${createdPricings.length} pricing record(s): ${createdPricings.join(', ')}`)
        }
        message += '\n' + details.join('\n')
      }
      setFeedback('success', message)
    } else {
      const response = await createProvider(connection.value, form)
      // Check if model mappings or pricings were created
      const createdMappings = response?.created_mappings || []
      const createdPricings = response?.created_pricings || []
      
      let message = t('providers.created', { name: form.name })
      if (createdMappings.length > 0 || createdPricings.length > 0) {
        const details = []
        if (createdMappings.length > 0) {
          details.push(`Created ${createdMappings.length} model mapping(s): ${createdMappings.join(', ')}`)
        }
        if (createdPricings.length > 0) {
          details.push(`Created ${createdPricings.length} pricing record(s): ${createdPricings.join(', ')}`)
        }
        message += '\n' + details.join('\n')
      }
      setFeedback('success', message)
    }

    dialogOpen.value = false
    resetForm()
    await fetchProviders()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : t('providers.saveFailed'))
  } finally {
    isSubmitting.value = false
  }
}

async function handleReload() {
  actionProviderId.value = 'reload'
  feedback.value = null

  try {
    const response = await reloadProviders(connection.value)
    await fetchProviders()
    setFeedback('success', t('providers.reloadSuccess', { count: response.count ?? providers.value.length }))
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : t('providers.reloadFailed'))
  } finally {
    actionProviderId.value = null
  }
}

async function handleResetCircuitBreakers() {
  actionProviderId.value = 'reset-cb'
  feedback.value = null
  try {
    const result = await resetCircuitBreakers(connection.value)
    setFeedback('success', t('providers.circuitBreakerReset', { count: result.reset?.length ?? 0 }))
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : t('providers.circuitBreakerResetFailed'))
  } finally {
    actionProviderId.value = null
  }
}

async function handleToggle(provider: ProviderRecord, nextValue: boolean) {
  actionProviderId.value = provider.id
  feedback.value = null

  try {
    await toggleProvider(connection.value, provider.id, nextValue)
    provider.is_enabled = nextValue
    setFeedback('success', t('providers.statusUpdated', { name: displayProviderName(provider.name, provider.id), status: nextValue ? t('common.enabled') : t('common.disabled') }))
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : t('providers.statusFailed'))
  } finally {
    actionProviderId.value = null
  }
}

async function handleDelete(provider: ProviderRecord) {
  deleteProviderTarget.value = provider
}

async function confirmDeleteProvider() {
  if (!deleteProviderTarget.value) return
  const provider = deleteProviderTarget.value
  isDeletingProvider.value = true
  actionProviderId.value = provider.id
  feedback.value = null
  try {
    await deleteProvider(connection.value, provider.id)
    providers.value = providers.value.filter((item) => item.id !== provider.id)
    setFeedback('success', t('providers.deleted', { name: displayProviderName(provider.name, provider.id) }))
    deleteProviderTarget.value = null
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : t('providers.deleteFailed'))
  } finally {
    isDeletingProvider.value = false
    actionProviderId.value = null
  }
}

fetchProviders()
onMounted(startHealthPolling)
onUnmounted(stopHealthPolling)
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-wrap items-center justify-between gap-4">
      <div>
        <h1 class="text-xl font-semibold tracking-tight">{{ t('providers.title') }}</h1>
        <p class="mt-0.5 text-sm text-muted-foreground">
          {{ t('providers.description') }}
        </p>
      </div>

      <div class="grid grid-cols-4 gap-5 text-center text-sm">
        <div>
          <div class="text-lg font-semibold">{{ providerStats.total }}</div>
          <div class="text-xs text-muted-foreground">{{ t('common.total') }}</div>
        </div>
        <div>
          <div class="text-lg font-semibold text-emerald-600">{{ providerStats.enabled }}</div>
          <div class="text-xs text-muted-foreground">{{ t('common.enabled') }}</div>
        </div>
        <div>
          <div class="text-lg font-semibold">{{ providerStats.failover }}</div>
          <div class="text-xs text-muted-foreground">{{ t('common.failover') }}</div>
        </div>
        <div>
          <div class="text-lg font-semibold">{{ providerStats.official }}</div>
          <div class="text-xs text-muted-foreground">{{ t('providers.options.official') }}</div>
        </div>
      </div>
    </div>

    <section>
      <Card class="border-border/60 shadow-sm">
        <CardHeader class="space-y-4">
          <div class="flex flex-wrap items-start justify-between gap-3">
            <CardTitle class="text-base font-medium">{{ t('providers.cardTitle') }}</CardTitle>
            <div class="flex items-center gap-2">
              <Button variant="outline" size="sm" :disabled="isLoading || actionProviderId === 'reload'" @click="handleReload">
                <LoaderCircle v-if="actionProviderId === 'reload'" class="mr-2 size-4 animate-spin" />
                <ServerCog v-else class="mr-2 size-4" />
                {{ t('providers.reload') }}
              </Button>
              <Button
                variant="outline"
                size="sm"
                :disabled="actionProviderId === 'reset-cb'"
                :title="t('providers.circuitBreakerResetHint')"
                @click="handleResetCircuitBreakers"
              >
                <LoaderCircle v-if="actionProviderId === 'reset-cb'" class="mr-2 size-4 animate-spin" />
                <ShieldOff v-else class="mr-2 size-4" />
                {{ t('providers.circuitBreakerResetBtn') }}
              </Button>
              <Button @click="openCreateDialog">
                <Plus class="mr-2 size-4" />
                {{ t('providers.newProvider') }}
              </Button>
            </div>
          </div>

          <div class="grid gap-3 lg:grid-cols-[minmax(0,1fr)_180px]">
            <div class="relative">
              <Search class="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
              <Input v-model="query" class="pl-9" :placeholder="t('providers.searchPlaceholder')" />
            </div>

            <Select v-model="enabledFilter">
              <SelectTrigger>
                <SelectValue :placeholder="t('common.status')" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">{{ t('providers.allStatuses') }}</SelectItem>
                <SelectItem value="enabled">{{ t('providers.enabledOnly') }}</SelectItem>
                <SelectItem value="disabled">{{ t('providers.disabledOnly') }}</SelectItem>
              </SelectContent>
            </Select>
          </div>

          <div
            v-if="feedback"
            :class="[
              'flex items-start gap-3 rounded-md border px-4 py-3 text-sm',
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
          <div class="w-full overflow-x-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>{{ t('common.provider') }}</TableHead>
                  <TableHead>{{ t('common.type') }}</TableHead>
                  <TableHead>{{ t('providers.defaultModel') }}</TableHead>
                  <TableHead>{{ t('providers.supportedModels') }}</TableHead>
                  <TableHead>{{ t('common.weight') }}</TableHead>
                  <TableHead>{{ t('common.failover') }}</TableHead>
                  <TableHead>{{ t('common.status') }}</TableHead>
                  <TableHead>{{ t('common.enabled') }}</TableHead>
                  <TableHead class="text-right">{{ t('common.actions') }}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                <TableRow v-for="provider in filteredProviders" :key="provider.id">
                  <TableCell class="min-w-[200px] align-top">
                    <div class="space-y-1">
                      <div class="font-medium">{{ displayProviderName(provider.name, provider.id) }}</div>
                    </div>
                  </TableCell>
                  <TableCell class="min-w-[180px] align-top">
                    <div class="space-y-2">
                      <Badge variant="secondary">{{ provider.provider_type || t('common.unknown') }}</Badge>
                      <div class="text-xs text-muted-foreground">
                        {{ provider.category || t('providers.uncategorized') }}
                      </div>
                    </div>
                  </TableCell>
                  <TableCell class="min-w-[180px] align-top text-sm">
                    {{ provider.default_model || t('common.notSet') }}
                  </TableCell>
                  <TableCell class="min-w-[220px] align-top">
                    <div class="flex flex-wrap gap-2">
                      <Badge
                        v-for="model in (provider.supported_models ?? []).slice(0, 3)"
                        :key="model"
                        variant="outline"
                      >
                        {{ model }}
                      </Badge>
                      <Badge v-if="(provider.supported_models ?? []).length > 3" variant="outline">
                        +{{ (provider.supported_models ?? []).length - 3 }}
                      </Badge>
                      <span v-if="!(provider.supported_models ?? []).length" class="text-xs text-muted-foreground">
                        {{ t('common.none') }}
                      </span>
                    </div>
                  </TableCell>
                  <TableCell class="align-top font-medium">
                    {{ provider.weight }}
                  </TableCell>
                  <TableCell class="align-top">
                    <Badge :variant="provider.in_failover_queue ? 'default' : 'secondary'">
                      {{ provider.in_failover_queue ? t('providers.inPool') : t('providers.excluded') }}
                    </Badge>
                  </TableCell>
                  <TableCell class="align-top">
                    <!-- Health status badge -->
                    <template v-if="healthMap[provider.id]">
                      <div class="flex flex-col gap-1">
                        <span
                          :class="[
                            'inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium w-fit',
                            healthMap[provider.id].status === 'ok'
                              ? 'bg-emerald-100 text-emerald-700'
                              : healthMap[provider.id].status === 'degraded'
                                ? 'bg-amber-100 text-amber-700'
                                : healthMap[provider.id].status === 'open'
                                  ? 'bg-rose-100 text-rose-700'
                                  : healthMap[provider.id].status === 'no_keys'
                                    ? 'bg-rose-100 text-rose-700'
                                    : 'bg-slate-100 text-slate-500',
                          ]"
                          :title="healthMap[provider.id].status === 'open'
                            ? `熔断中，${healthMap[provider.id].circuit_breaker.recovery_remaining_s ?? '?'}s 后自动探测恢复`
                            : healthMap[provider.id].status === 'no_keys'
                              ? `所有 Key 冷却中 (${healthMap[provider.id].keys.in_cooldown}/${healthMap[provider.id].keys.total})`
                              : healthMap[provider.id].status === 'degraded'
                                ? `${healthMap[provider.id].keys.in_cooldown} 个 Key 冷却中`
                                : ''"
                        >
                          <span
                            :class="[
                              'size-1.5 rounded-full',
                              healthMap[provider.id].status === 'ok' ? 'bg-emerald-500' :
                              healthMap[provider.id].status === 'degraded' ? 'bg-amber-500' :
                              'bg-rose-500',
                            ]"
                          />
                          {{
                            healthMap[provider.id].status === 'ok' ? '正常' :
                            healthMap[provider.id].status === 'degraded' ? '部分Key冷却' :
                            healthMap[provider.id].status === 'open' ? '熔断中' :
                            healthMap[provider.id].status === 'no_keys' ? 'Key全冷却' :
                            '未知'
                          }}
                        </span>
                        <!-- Key stats -->
                        <span
                          v-if="healthMap[provider.id].keys.total > 0"
                          class="text-[10px] text-muted-foreground"
                          :class="healthMap[provider.id].keys.in_cooldown > 0 ? 'text-amber-600' : ''"
                        >
                          Key: {{ healthMap[provider.id].keys.available }}/{{ healthMap[provider.id].keys.total }} 可用
                          <span v-if="healthMap[provider.id].keys.in_cooldown > 0">
                            ({{ healthMap[provider.id].keys.in_cooldown }} 冷却中)
                          </span>
                        </span>
                        <!-- Circuit breaker detail when open -->
                        <span
                          v-if="healthMap[provider.id].circuit_breaker.state === 'open'"
                          class="text-[10px] text-rose-600"
                        >
                          {{ healthMap[provider.id].circuit_breaker.recovery_remaining_s ?? '?' }}s 后探测
                        </span>
                      </div>
                    </template>
                    <span v-else class="text-xs text-muted-foreground">
                      <LoaderCircle class="inline size-3 animate-spin mr-1" />
                    </span>
                  </TableCell>
                  <TableCell class="align-top">
                    <Switch
                      :model-value="provider.is_enabled"
                      :disabled="actionProviderId === provider.id"
                      @update:model-value="(value) => handleToggle(provider, Boolean(value))"
                    />
                  </TableCell>
                  <TableCell class="min-w-[240px] text-right align-top">
                    <div class="flex flex-col items-end gap-2">
                      <div class="flex gap-2">
                        <Button
                          variant="outline"
                          size="sm"
                          :disabled="testResults[provider.id]?.loading"
                          @click="handleTest(provider)"
                        >
                          <LoaderCircle v-if="testResults[provider.id]?.loading" class="mr-1 size-3 animate-spin" />
                          <FlaskConical v-else class="mr-1 size-3" />
                          {{ t('providers.test') }}
                        </Button>
                        <Button variant="secondary" size="sm" @click="openEditDialog(provider)">
                          <PencilLine class="mr-1 size-3" />
                          {{ t('common.edit') }}
                        </Button>
                        <Button
                          variant="outline"
                          size="sm"
                          class="text-destructive hover:text-destructive"
                          :disabled="actionProviderId === provider.id"
                          @click="handleDelete(provider)"
                        >
                          <Trash2 class="size-3" />
                        </Button>
                      </div>
                      <div
                        v-if="testResults[provider.id]?.results?.length"
                        class="flex flex-col gap-1"
                      >
                        <div
                          v-for="(r, idx) in testResults[provider.id]!.results"
                          :key="idx"
                          :class="[
                            'text-xs rounded px-2 py-1',
                            r.success ? 'bg-emerald-100 text-emerald-700' : 'bg-rose-100 text-rose-700'
                          ]"
                        >
                          {{ r.success ? '✓' : '✗' }}
                          {{ r.model }}
                          {{ r.latency_ms }}ms
                          <span v-if="!r.success" class="block truncate max-w-[200px]">
                            {{ r.message }}
                          </span>
                        </div>
                      </div>
                    </div>
                  </TableCell>
                </TableRow>

                <TableRow v-if="!filteredProviders.length">
                  <TableCell colspan="8" class="py-14 text-center text-sm text-muted-foreground">
                    {{ isLoading ? t('providers.loading') : t('providers.noMatches') }}
                  </TableCell>
                </TableRow>
              </TableBody>
            </Table>
          </div>
        </CardContent>
      </Card>
    </section>

    <Dialog v-model:open="dialogOpen">
      <DialogContent class="sm:max-w-3xl max-h-[90vh] overflow-y-auto" :show-close-button="false">
        <button
          type="button"
          class="absolute right-4 top-4 rounded-xs opacity-70 transition-opacity hover:opacity-100 focus:outline-none focus:ring-2 focus:ring-ring focus:ring-offset-2"
          @click="closeDialog"
        >
          <X class="size-4" />
          <span class="sr-only">关闭</span>
        </button>
        <DialogHeader>
          <DialogTitle>{{ editingProvider ? t('providers.editTitle') : t('providers.createTitle') }}</DialogTitle>
          <DialogDescription>
            {{ editingProvider ? t('providers.editDescription') : t('providers.createDescription') }}
          </DialogDescription>
        </DialogHeader>

        <!-- Tabs -->
        <div class="flex gap-1 border-b border-border mb-4">
          <button
            :class="['px-4 py-2 text-sm font-medium border-b-2 -mb-px transition-colors', dialogTab === 'info' ? 'border-primary text-primary' : 'border-transparent text-muted-foreground hover:text-foreground']"
            @click="dialogTab = 'info'"
          >{{ t('providers.tabInfo') }}</button>
          <button
            v-if="editingProvider"
            :class="['px-4 py-2 text-sm font-medium border-b-2 -mb-px transition-colors flex items-center gap-1', dialogTab === 'keys' ? 'border-primary text-primary' : 'border-transparent text-muted-foreground hover:text-foreground']"
            @click="dialogTab = 'keys'"
          >
            <KeyRound class="size-3" />
            {{ t('providers.tabKeys') }}
            <Badge v-if="providerKeys.length" variant="secondary" class="text-xs px-1.5 py-0">{{ providerKeys.length }}</Badge>
          </button>
        </div>

        <!-- Tab: Info -->
        <div v-if="dialogTab === 'info'" class="grid gap-4 py-2 sm:grid-cols-2">
          <div class="space-y-2 sm:col-span-2">
            <Label for="provider-name">{{ t('providers.displayName') }}</Label>
            <Input id="provider-name" v-model="form.name" placeholder="OpenAI Official" />
          </div>

          <div class="space-y-2">
            <Label>{{ t('providers.providerType') }}</Label>
            <Select v-model="form.provider_type">
              <SelectTrigger><SelectValue :placeholder="t('providers.selectProviderType')" /></SelectTrigger>
              <SelectContent>
                <SelectItem v-for="option in providerTypeOptions" :key="option.value" :value="option.value">{{ option.label }}</SelectItem>
              </SelectContent>
            </Select>
          </div>

          <div class="space-y-2">
            <Label>{{ t('common.category') }}</Label>
            <Select v-model="form.category">
              <SelectTrigger><SelectValue :placeholder="t('providers.optionalCategory')" /></SelectTrigger>
              <SelectContent>
                <SelectItem value="__none__">{{ t('common.none') }}</SelectItem>
                <SelectItem v-for="option in categoryOptions" :key="option.value" :value="option.value">{{ option.label }}</SelectItem>
              </SelectContent>
            </Select>
          </div>

          <div class="space-y-2">
            <Label for="weight">{{ t('common.weight') }}</Label>
            <Input id="weight" v-model="form.weight" type="number" min="0" max="100" step="1" />
            <p class="text-xs text-muted-foreground">0=停用, 1-100 权重, 越高分配越多请求</p>
          </div>

          <div class="space-y-2 sm:col-span-2">
            <Label for="base-url-field">{{ t('providers.baseUrl') }}</Label>
            <Input id="base-url-field" v-model="form.base_url" placeholder="https://api.openai.com/v1" />
            <p class="text-xs text-muted-foreground">默认 API 地址，如同时填写下方 OpenAI / Anthropic 地址则优先使用</p>
          </div>

          <div class="space-y-2">
            <Label for="openai-url-field">OpenAI 兼容 URL</Label>
            <Input id="openai-url-field" v-model="form.openai_url" placeholder="https://api.openai.com/v1" />
            <p class="text-xs text-muted-foreground">留空则使用默认地址</p>
          </div>

          <div class="space-y-2">
            <Label for="anthropic-url-field">Anthropic 兼容 URL</Label>
            <Input id="anthropic-url-field" v-model="form.anthropic_url" placeholder="https://api.anthropic.com" />
            <p class="text-xs text-muted-foreground">留空则使用默认地址</p>
          </div>

          <div class="space-y-2 sm:col-span-2">
            <Label for="api-key-field">{{ t('providers.apiKey') }}</Label>
            <div class="relative">
              <Input
                id="api-key-field"
                v-model="form.api_key"
                :type="showFormApiKey ? 'text' : 'password'"
                placeholder="sk-..."
                class="pr-10"
              />
              <button
                type="button"
                class="absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
                @click="showFormApiKey = !showFormApiKey"
              >
                <Eye v-if="!showFormApiKey" class="size-4" />
                <EyeOff v-else class="size-4" />
              </button>
            </div>
          </div>

          <div class="space-y-2">
            <Label for="default-model">{{ t('providers.defaultModel') }}</Label>
            <Input id="default-model" v-model="form.default_model" placeholder="gpt-4o / kimi-k2.5" />
          </div>

          <div class="space-y-2">
            <Label for="cost-multiplier">{{ t('providers.costMultiplier') }}</Label>
            <Input id="cost-multiplier" v-model="form.cost_multiplier" type="number" min="0" step="0.1" />
          </div>

          <div class="space-y-2">
            <Label for="daily-limit">{{ t('providers.dailyLimit') }}</Label>
            <Input id="daily-limit" v-model="form.limit_daily_usd" type="number" min="0" step="0.1" />
          </div>

          <div class="space-y-2">
            <Label for="monthly-limit">{{ t('providers.monthlyLimit') }}</Label>
            <Input id="monthly-limit" v-model="form.limit_monthly_usd" type="number" min="0" step="0.1" />
          </div>

          <div class="space-y-2 sm:col-span-2">
            <Label for="supported-models">{{ t('providers.supportedModels') }}</Label>
            <Textarea id="supported-models" v-model="form.supported_models_text" rows="4" :placeholder="t('providers.supportedModelsPlaceholder')" />
          </div>

          <!-- Model Mappings Section -->
          <div class="space-y-3 sm:col-span-2">
            <div class="flex items-center justify-between">
              <Label>{{ t('providers.modelMappings') }}</Label>
              <Button type="button" variant="outline" size="sm" @click="addModelMapping">
                <Plus class="mr-1 size-3" />
                {{ t('providers.addMapping') }}
              </Button>
            </div>
            <div class="text-xs text-muted-foreground">
              {{ t('providers.modelMappingsHelp') }}
            </div>
            
            <div v-if="form.model_mappings.length === 0" class="text-sm text-muted-foreground py-2">
              {{ t('providers.noMappings') }}
            </div>
            
            <div v-for="(mapping, index) in form.model_mappings" :key="index" class="flex gap-2 items-start">
              <div class="flex-1 space-y-1">
                <Label class="text-xs text-muted-foreground">{{ t('providers.platformModel') }}</Label>
                <Input 
                  v-model="mapping.platform_model" 
                  :placeholder="'kimi-k2.5'" 
                  class="text-sm"
                />
              </div>
              <div class="flex-1 space-y-1">
                <Label class="text-xs text-muted-foreground">{{ t('providers.providerModel') }}</Label>
                <Input 
                  v-model="mapping.provider_model" 
                  :placeholder="'kimi-k2.5-latest'" 
                  class="text-sm"
                />
              </div>
              <Button type="button" variant="ghost" size="sm" class="mt-5" @click="removeModelMapping(index)">
                <X class="size-4" />
              </Button>
            </div>
            
            <!-- Auto-generated mappings preview -->
            <div v-if="parsedSupportedModels.length > 0" class="mt-4 rounded-md border border-dashed border-border/60 bg-muted/30 p-3">
              <div class="text-xs font-medium mb-2">{{ t('providers.autoMappingsPreview') }}</div>
              <div class="space-y-1">
                <div v-for="model in parsedSupportedModels" :key="model" class="flex items-center gap-2 text-xs">
                  <span class="text-muted-foreground">{{ model.toLowerCase() }}</span>
                  <span class="text-muted-foreground">→</span>
                  <span>{{ getProviderModelForPlatform(model.toLowerCase()) }}</span>
                </div>
              </div>
            </div>
          </div>

          <div class="space-y-3 sm:col-span-2">
            <div class="flex items-center justify-between rounded-md border border-border/70 bg-muted/40 px-4 py-3">
              <div>
                <div class="font-medium">{{ t('providers.useFailoverPool') }}</div>
                <div class="text-xs text-muted-foreground">{{ t('providers.failoverHelp') }}</div>
              </div>
              <Switch v-model:model-value="form.in_failover_queue" />
            </div>
          </div>

          <div class="space-y-2 sm:col-span-2">
            <Label for="config-json">{{ t('common.configJson') }}</Label>
            <Textarea id="config-json" v-model="form.config_text" rows="5" placeholder='{"timeout": 30}' />
          </div>
        </div>

        <!-- Tab: Keys -->
        <div v-if="dialogTab === 'keys'" class="space-y-4 py-2">
          <!-- Add new key -->
          <div class="rounded-md border p-4 space-y-3">
            <div class="text-sm font-medium">{{ t('providers.keys.addNew') }}</div>
            <div class="flex gap-2">
              <Input v-model="newKeyName" :placeholder="t('providers.keys.namePlaceholder')" class="w-32 shrink-0" />
              <Input v-model="newKeyValue" :placeholder="t('providers.keys.keyPlaceholder')" class="flex-1 font-mono text-xs" />
              <Button size="sm" :disabled="!newKeyValue.trim() || newKeyAdding" @click="handleAddKey">
                <LoaderCircle v-if="newKeyAdding" class="size-3 animate-spin" />
                <Plus v-else class="size-3" />
              </Button>
            </div>
          </div>

          <!-- Keys list -->
          <div v-if="keysLoading" class="py-8 text-center text-sm text-muted-foreground">
            <LoaderCircle class="inline size-4 animate-spin mr-2" />{{ t('common.loading') }}
          </div>
          <div v-else-if="!providerKeys.length" class="py-8 text-center text-sm text-muted-foreground">
            {{ t('providers.keys.noKeys') }}
          </div>
          <div v-else class="space-y-2">
            <div
              v-for="key in providerKeys"
              :key="key.id"
              class="flex items-center gap-3 rounded-md border px-3 py-2"
            >
              <div class="flex-1 min-w-0">
                <div class="flex items-center gap-2">
                  <span class="text-sm font-medium">{{ key.name || t('providers.keys.unnamed') }}</span>
                  <Badge :variant="key.is_active ? 'default' : 'secondary'" class="text-xs">
                    {{ key.is_active ? t('common.active') : t('common.disabled') }}
                  </Badge>
                  <Badge v-if="key.in_cooldown" variant="outline" class="text-xs text-amber-600">cooldown</Badge>
                </div>
                <div class="mt-1 font-mono text-xs text-muted-foreground">
                  {{ revealedKeys[key.id] || key.key_preview }}
                </div>
                <div class="text-xs text-muted-foreground mt-0.5">
                  {{ t('providers.keys.requests', { n: key.total_requests }) }} · {{ t('providers.keys.errors', { n: key.total_errors }) }}
                </div>
              </div>
              <div class="flex items-center gap-1 shrink-0">
                <button
                  class="p-1.5 rounded hover:bg-muted text-muted-foreground hover:text-foreground"
                  :title="revealedKeys[key.id] ? t('providers.keys.hide') : t('providers.keys.reveal')"
                  @click="handleRevealKey(key.id)"
                >
                  <Eye v-if="!revealedKeys[key.id]" class="size-3.5" />
                  <EyeOff v-else class="size-3.5" />
                </button>
                <Switch :model-value="key.is_active" @update:model-value="handleToggleKey(key)" />
                <button
                  class="p-1.5 rounded hover:bg-muted text-muted-foreground hover:text-destructive"
                  @click="handleDeleteKey(key.id)"
                >
                  <Trash2 class="size-3.5" />
                </button>
              </div>
            </div>
          </div>
        </div>

        <DialogFooter>
          <Button type="button" variant="secondary" @click="closeDialog">{{ t('common.cancel') }}</Button>
          <Button v-if="dialogTab === 'info'" :disabled="isSubmitting" @click="submitForm">
            <LoaderCircle v-if="isSubmitting" class="mr-2 size-4 animate-spin" />
            {{ editingProvider ? t('common.saveChanges') : t('providers.createButton') }}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <!-- Delete Provider Confirm -->
    <ConfirmDialog
      :open="!!deleteProviderTarget"
      :title="t('providers.deleteConfirmTitle')"
      :description="t('providers.deleteConfirm', { name: displayProviderName(deleteProviderTarget?.name, deleteProviderTarget?.id) })"
      :confirm-label="t('common.delete')"
      :cancel-label="t('common.cancel')"
      variant="destructive"
      :loading="isDeletingProvider"
      @confirm="confirmDeleteProvider"
      @cancel="deleteProviderTarget = null"
    />

    <!-- Delete Key Confirm -->
    <ConfirmDialog
      :open="!!deleteKeyTarget"
      :title="t('providers.keys.deleteConfirmTitle')"
      :description="t('providers.keys.deleteConfirm')"
      :confirm-label="t('common.delete')"
      :cancel-label="t('common.cancel')"
      variant="destructive"
      :loading="isDeletingKey"
      @confirm="confirmDeleteKey"
      @cancel="deleteKeyTarget = null"
    />
  </div>
</template>
