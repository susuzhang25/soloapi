<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import {
  AlertTriangle,
  CheckSquare,
  CheckCircle2,
  Eye,
  LoaderCircle,
  PencilLine,
  Play,
  Power,
  PowerOff,
  RefreshCw,
  Search,
  Square,
  Trash2,
} from 'lucide-vue-next'
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import UseModelDialog from '@/components/UseModelDialog.vue'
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
import { Switch } from '@/components/ui/switch'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import {
  batchUpdateModelPricingStatus,
  listModelPricing,
  syncModelPricing,
  updateModelPricing,
  deleteModelPricing,
  type ModelPricingRecord,
  type ModelPricingUpdateValues,
} from '@/lib/model-pricing-api'
import { modelProviderRefs } from '@/lib/model-provider-display'
import { displayProviderName } from '@/lib/provider-display'
import { listMyKeys, type UserApiKey } from '@/lib/user-api'

const adminBaseUrl = useStorage('soloapi.admin.base-url', '')
const adminToken = useStorage('soloapi.admin.token', '')
const { t } = useI18n()

const allPricing = ref<ModelPricingRecord[]>([])
const isLoading = ref(false)
const isSyncing = ref(false)
const isBatchUpdating = ref(false)
const statusUpdatingModel = ref('')
const feedback = ref<{ type: 'success' | 'error'; message: string } | null>(null)

const searchQuery = ref('')
const selectedModelIds = ref<Set<string>>(new Set())

const editingItem = ref<ModelPricingRecord | null>(null)
const dialogOpen = ref(false)
const isSubmitting = ref(false)

// ── Delete confirm ────────────────────────────────────────────────────────────
const deleteTarget = ref<ModelPricingRecord | null>(null)
const isDeleting = ref(false)

const useModelId = ref('')
const useDialogOpen = ref(false)
const useKeys = ref<{ id: string; name: string | null; key_value: string | null }[]>([])

async function openUseDialog(item: ModelPricingRecord) {
  useModelId.value = item.model_id
  try {
    const keys = await listMyKeys(connection.value)
    useKeys.value = keys.map((k: UserApiKey) => ({ id: k.id, name: k.name, key_value: k.key_value }))
  } catch {
    useKeys.value = []
  }
  useDialogOpen.value = true
}

const editForm = ref<{
  display_name: string
  input_cost_per_million: string
  output_cost_per_million: string
  cache_read_cost_per_million: string
  cache_creation_cost_per_million: string
  credits_per_cny: string
  min_charge_credits: string
  request_quota_supported: boolean
  context_length: string
  max_output_tokens: string
  supports_streaming: boolean
  supports_vision: boolean
  supports_function_calling: boolean
  supports_json_mode: boolean
  is_active: boolean
}>({
  display_name: '',
  input_cost_per_million: '',
  output_cost_per_million: '',
  cache_read_cost_per_million: '',
  cache_creation_cost_per_million: '',
  credits_per_cny: '',
  min_charge_credits: '',
  request_quota_supported: true,
  context_length: '',
  max_output_tokens: '',
  supports_streaming: true,
  supports_vision: false,
  supports_function_calling: false,
  supports_json_mode: false,
  is_active: true,
})

const connection = computed(() => ({
  baseUrl: adminBaseUrl.value.trim(),
  token: adminToken.value.trim(),
}))

const filteredPricing = computed(() => {
  const keyword = searchQuery.value.trim().toLowerCase()
  if (!keyword) return allPricing.value
  return allPricing.value.filter(
    (p) =>
      p.model_id.toLowerCase().includes(keyword) ||
      p.display_name.toLowerCase().includes(keyword) ||
      modelProviderRefs(p).some((provider) => displayProviderName(provider.name, provider.id).toLowerCase().includes(keyword))
  )
})

const selectedCount = computed(() => selectedModelIds.value.size)
const isAllFilteredSelected = computed(
  () => filteredPricing.value.length > 0 && filteredPricing.value.every((item) => selectedModelIds.value.has(item.model_id)),
)

const stats = computed(() => ({
  total: allPricing.value.length,
  active: allPricing.value.filter((p) => p.is_active).length,
}))

function setFeedback(type: 'success' | 'error', message: string) {
  feedback.value = { type, message }
}

async function fetchPricing() {
  isLoading.value = true
  feedback.value = null
  try {
    allPricing.value = await listModelPricing(connection.value, undefined)
    const existingIds = new Set(allPricing.value.map((item) => item.model_id))
    selectedModelIds.value = new Set([...selectedModelIds.value].filter((modelId) => existingIds.has(modelId)))
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : t('pricing.loadFailed'))
  } finally {
    isLoading.value = false
  }
}

async function handleSync() {
  isSyncing.value = true
  feedback.value = null
  try {
    const result = await syncModelPricing(connection.value)
    setFeedback('success', t('pricing.synced', { count: result.created }))
    await fetchPricing()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : t('pricing.syncFailed'))
  } finally {
    isSyncing.value = false
  }
}

function toggleSelected(modelId: string, checked: boolean) {
  const next = new Set(selectedModelIds.value)
  if (checked) {
    next.add(modelId)
  } else {
    next.delete(modelId)
  }
  selectedModelIds.value = next
}

function toggleAllFiltered() {
  const next = new Set(selectedModelIds.value)
  if (isAllFilteredSelected.value) {
    filteredPricing.value.forEach((item) => next.delete(item.model_id))
  } else {
    filteredPricing.value.forEach((item) => next.add(item.model_id))
  }
  selectedModelIds.value = next
}

async function togglePricingStatus(item: ModelPricingRecord, enabled: boolean) {
  statusUpdatingModel.value = item.model_id
  feedback.value = null
  try {
    await updateModelPricing(connection.value, item.model_id, { is_active: enabled })
    setFeedback('success', `${item.model_id} ${enabled ? '已开启' : '已关闭'}`)
    await fetchPricing()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : t('pricing.updateFailed'))
  } finally {
    statusUpdatingModel.value = ''
  }
}

async function handleBatchStatus(enabled: boolean) {
  const modelIds = [...selectedModelIds.value]
  if (!modelIds.length) return
  isBatchUpdating.value = true
  feedback.value = null
  try {
    const result = await batchUpdateModelPricingStatus(connection.value, modelIds, enabled)
    setFeedback('success', `${enabled ? '开启' : '关闭'} ${result.updated} 个模型`)
    selectedModelIds.value = new Set()
    await fetchPricing()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : t('pricing.updateFailed'))
  } finally {
    isBatchUpdating.value = false
  }
}

function openEditDialog(item: ModelPricingRecord) {
  editingItem.value = item
  editForm.value = {
    display_name: item.display_name,
    input_cost_per_million: item.input_cost_per_million,
    output_cost_per_million: item.output_cost_per_million,
    cache_read_cost_per_million: item.cache_read_cost_per_million,
    cache_creation_cost_per_million: item.cache_creation_cost_per_million,
    credits_per_cny: item.credits_per_cny,
    min_charge_credits: item.min_charge_credits,
    request_quota_supported: item.request_quota_supported,
    context_length: item.context_length != null ? String(item.context_length) : '',
    max_output_tokens: item.max_output_tokens != null ? String(item.max_output_tokens) : '',
    supports_streaming: item.supports_streaming,
    supports_vision: item.supports_vision,
    supports_function_calling: item.supports_function_calling,
    supports_json_mode: item.supports_json_mode,
    is_active: item.is_active,
  }
  dialogOpen.value = true
}

async function submitEdit() {
  if (!editingItem.value) return
  isSubmitting.value = true
  feedback.value = null
  try {
    const payload: ModelPricingUpdateValues = {
      display_name: editForm.value.display_name,
      input_cost_per_million: editForm.value.input_cost_per_million,
      output_cost_per_million: editForm.value.output_cost_per_million,
      cache_read_cost_per_million: editForm.value.cache_read_cost_per_million,
      cache_creation_cost_per_million: editForm.value.cache_creation_cost_per_million,
      context_length: editForm.value.context_length ? Number(editForm.value.context_length) : null,
      max_output_tokens: editForm.value.max_output_tokens ? Number(editForm.value.max_output_tokens) : null,
      supports_streaming: editForm.value.supports_streaming,
      supports_vision: editForm.value.supports_vision,
      supports_function_calling: editForm.value.supports_function_calling,
      supports_json_mode: editForm.value.supports_json_mode,
      credits_per_cny: editForm.value.credits_per_cny || undefined,
      min_charge_credits: editForm.value.min_charge_credits || undefined,
      request_quota_supported: editForm.value.request_quota_supported,
      is_active: editForm.value.is_active,
    }
    await updateModelPricing(connection.value, editingItem.value.model_id, payload)
    setFeedback('success', t('pricing.updated', { model: editingItem.value.model_id }))
    dialogOpen.value = false
    await fetchPricing()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : t('pricing.updateFailed'))
  } finally {
    isSubmitting.value = false
  }
}

async function handleDelete(item: ModelPricingRecord) {
  deleteTarget.value = item
}

async function confirmDelete() {
  if (!deleteTarget.value) return
  isDeleting.value = true
  feedback.value = null
  try {
    await deleteModelPricing(connection.value, deleteTarget.value.model_id)
    setFeedback('success', t('pricing.deleted', { model: deleteTarget.value.model_id }))
    deleteTarget.value = null
    await fetchPricing()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : t('pricing.deleteFailed'))
  } finally {
    isDeleting.value = false
  }
}

onMounted(fetchPricing)
</script>

<template>
  <div class="space-y-5">
    <!-- Page Header -->
    <div class="flex flex-wrap items-center justify-between gap-4">
      <div>
        <h1 class="text-xl font-semibold tracking-tight">{{ t('pricing.title') }}</h1>
        <p class="mt-0.5 text-sm text-muted-foreground">{{ t('pricing.description') }}</p>
      </div>
      <div class="flex items-center gap-6 text-sm">
        <div class="text-center">
          <div class="text-lg font-semibold">{{ stats.total }}</div>
          <div class="text-xs text-muted-foreground">{{ t('pricing.totalModels') }}</div>
        </div>
        <div class="text-center">
          <div class="text-lg font-semibold text-emerald-600">{{ stats.active }}</div>
          <div class="text-xs text-muted-foreground">{{ t('common.enabled') }}</div>
        </div>
      </div>
    </div>

    <!-- Table Card -->
    <section>
      <Card class="border-border/60 shadow-sm">
        <CardHeader class="space-y-4">
          <div class="flex flex-wrap items-start justify-between gap-3">
            <CardTitle class="text-base font-medium">{{ t('pricing.cardTitle') }}</CardTitle>
            <div class="flex items-center gap-3">
              <Button variant="outline" size="sm" :disabled="isSyncing" @click="handleSync">
                <RefreshCw v-if="isSyncing" class="mr-2 size-4 animate-spin" />
                <RefreshCw v-else class="mr-2 size-4" />
                {{ t('common.sync') }}
              </Button>
              <Button variant="outline" size="sm" @click="fetchPricing">
                <RefreshCw class="mr-2 size-4" />
                {{ t('common.refresh') }}
              </Button>
            </div>
          </div>

          <!-- Search -->
          <div class="relative">
            <Search class="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input v-model="searchQuery" class="pl-9" :placeholder="t('pricing.searchPlaceholder')" />
          </div>

          <div class="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">
            <button class="flex items-center gap-2 text-sm text-slate-600" @click="toggleAllFiltered">
              <CheckSquare v-if="isAllFilteredSelected" class="size-4 text-blue-600" />
              <Square v-else class="size-4" />
              已选择 {{ selectedCount }} 个
            </button>
            <div class="flex items-center gap-2">
              <Button size="sm" variant="outline" :disabled="!selectedCount || isBatchUpdating" @click="handleBatchStatus(true)">
                <Power class="mr-2 size-4" /> 批量开启
              </Button>
              <Button size="sm" variant="outline" :disabled="!selectedCount || isBatchUpdating" @click="handleBatchStatus(false)">
                <PowerOff class="mr-2 size-4" /> 批量关闭
              </Button>
            </div>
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
                  <TableHead class="w-10">
                    <button class="flex size-6 items-center justify-center text-slate-500" @click="toggleAllFiltered">
                      <CheckSquare v-if="isAllFilteredSelected" class="size-4 text-blue-600" />
                      <Square v-else class="size-4" />
                    </button>
                  </TableHead>
                  <TableHead class="w-10">#</TableHead>
                  <TableHead>{{ t('common.model') }}</TableHead>
                  <TableHead>{{ t('pricing.providers') }}</TableHead>
                  <TableHead>{{ t('common.input') }} ($/M)</TableHead>
                  <TableHead>{{ t('common.output') }} ($/M)</TableHead>
                  <TableHead>{{ t('common.cacheRead') }} ($/M)</TableHead>
                  <TableHead>{{ t('common.cacheCreate') }} ($/M)</TableHead>
                  <TableHead>{{ t('pricing.context') }}</TableHead>
                  <TableHead>{{ t('pricing.capability') }}</TableHead>
                  <TableHead>{{ t('common.status') }}</TableHead>
                  <TableHead class="text-right">{{ t('common.actions') }}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                <TableRow v-for="(item, index) in filteredPricing" :key="item.model_id">
                  <TableCell class="align-top">
                    <button class="flex size-6 items-center justify-center text-slate-500" @click="toggleSelected(item.model_id, !selectedModelIds.has(item.model_id))">
                      <CheckSquare v-if="selectedModelIds.has(item.model_id)" class="size-4 text-blue-600" />
                      <Square v-else class="size-4" />
                    </button>
                  </TableCell>
                  <TableCell class="align-top text-sm text-muted-foreground">
                    {{ index + 1 }}
                  </TableCell>
                  <TableCell class="align-top font-mono text-sm font-medium">
                    <div class="flex items-center gap-2">
                      {{ item.model_id }}
                      <Eye v-if="item.supports_vision" class="size-4 text-blue-500" />
                    </div>
                  </TableCell>
                  <TableCell class="align-top">
                    <div class="flex flex-wrap gap-1">
                      <Badge v-for="prov in modelProviderRefs(item)" :key="prov.id" variant="secondary" class="text-[10px]">
                        {{ displayProviderName(prov.name, prov.id) }}
                      </Badge>
                      <span v-if="!modelProviderRefs(item).length" class="text-xs text-muted-foreground">—</span>
                    </div>
                  </TableCell>
                  <TableCell class="align-top font-mono text-sm">
                    {{ Number(item.input_cost_per_million).toFixed(2) }}
                  </TableCell>
                  <TableCell class="align-top font-mono text-sm">
                    {{ Number(item.output_cost_per_million).toFixed(2) }}
                  </TableCell>
                  <TableCell class="align-top font-mono text-sm">
                    {{ Number(item.cache_read_cost_per_million).toFixed(2) }}
                  </TableCell>
                  <TableCell class="align-top font-mono text-sm">
                    {{ Number(item.cache_creation_cost_per_million).toFixed(2) }}
                  </TableCell>
                  <TableCell class="align-top whitespace-nowrap text-xs text-muted-foreground">
                    {{ item.context_length ? `${(item.context_length / 1000).toFixed(0)}K` : '—' }}
                  </TableCell>
                  <TableCell class="align-top">
                    <div class="flex flex-wrap gap-1">
                      <Badge v-if="item.supports_streaming" variant="secondary" class="text-[10px]">{{ t('common.stream') }}</Badge>
                      <Badge v-if="item.supports_vision" variant="secondary" class="text-[10px]">{{ t('pricing.vision') }}</Badge>
                      <Badge v-if="item.supports_function_calling" variant="secondary" class="text-[10px]">{{ t('pricing.functionCalling') }}</Badge>
                      <Badge v-if="item.supports_json_mode" variant="secondary" class="text-[10px]">JSON</Badge>
                      <span v-if="!item.supports_streaming && !item.supports_vision && !item.supports_function_calling && !item.supports_json_mode" class="text-xs text-muted-foreground">—</span>
                    </div>
                  </TableCell>
                  <TableCell class="align-top">
                    <div class="flex items-center gap-2">
                      <Switch
                        :model-value="item.is_active"
                        :disabled="statusUpdatingModel === item.model_id"
                        @update:model-value="togglePricingStatus(item, Boolean($event))"
                      />
                      <span
                        :class="[
                          'inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium',
                          item.is_active
                            ? 'bg-emerald-100 text-emerald-700'
                            : 'bg-rose-100 text-rose-700',
                        ]"
                      >
                        {{ item.is_active ? t('common.enabled') : t('common.disabled') }}
                      </span>
                    </div>
                  </TableCell>
                  <TableCell class="min-w-[180px] text-right align-top">
                    <div class="flex justify-end gap-2">
                      <Button variant="default" size="sm" :disabled="!item.is_active" @click="openUseDialog(item)">
                        <Play class="mr-2 size-3" /> {{ t('useModel.btn') }}
                      </Button>
                      <Button variant="secondary" size="sm" @click="openEditDialog(item)">
                        <PencilLine class="mr-2 size-3" /> {{ t('common.edit') }}
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        class="text-destructive hover:text-destructive"
                        @click="handleDelete(item)"
                      >
                        <Trash2 class="mr-2 size-3" /> {{ t('common.delete') }}
                      </Button>
                    </div>
                  </TableCell>
                </TableRow>

                <TableRow v-if="!isLoading && !filteredPricing.length">
                  <TableCell colspan="12" class="py-14 text-center text-sm text-muted-foreground">
                    {{ searchQuery ? t('pricing.noMatches') : t('pricing.noData') }}
                  </TableCell>
                </TableRow>

                <TableRow v-if="isLoading">
                  <TableCell colspan="12" class="py-14 text-center text-sm text-muted-foreground">
                    <LoaderCircle class="mr-2 inline size-4 animate-spin" />
                    {{ t('common.loading') }}
                  </TableCell>
                </TableRow>
              </TableBody>
            </Table>
          </div>
        </CardContent>
      </Card>
    </section>

    <!-- Edit Dialog -->
    <Dialog v-model:open="dialogOpen">
      <DialogContent class="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{{ t('pricing.editTitle', { model: editingItem?.model_id }) }}</DialogTitle>
          <DialogDescription>
            {{ t('pricing.editDescription') }}
          </DialogDescription>
        </DialogHeader>

        <div class="grid gap-4 py-2">
          <div class="space-y-2">
            <Label for="display_name">{{ t('pricing.displayName') }}</Label>
            <Input id="display_name" v-model="editForm.display_name" :placeholder="t('pricing.displayNamePlaceholder')" />
          </div>

          <div class="grid grid-cols-2 gap-4">
            <div class="space-y-2">
              <Label for="input_cost">{{ t('pricing.inputPrice') }}</Label>
              <Input id="input_cost" v-model="editForm.input_cost_per_million" type="text" placeholder="0" />
            </div>
            <div class="space-y-2">
              <Label for="output_cost">{{ t('pricing.outputPrice') }}</Label>
              <Input id="output_cost" v-model="editForm.output_cost_per_million" type="text" placeholder="0" />
            </div>
          </div>

          <div class="grid grid-cols-2 gap-4">
            <div class="space-y-2">
              <Label for="cache_read_cost">{{ t('pricing.cacheReadPrice') }}</Label>
              <Input id="cache_read_cost" v-model="editForm.cache_read_cost_per_million" type="text" placeholder="0" />
            </div>
            <div class="space-y-2">
              <Label for="cache_creation_cost">{{ t('pricing.cacheCreatePrice') }}</Label>
              <Input id="cache_creation_cost" v-model="editForm.cache_creation_cost_per_million" type="text" placeholder="0" />
            </div>
          </div>

          <div class="grid grid-cols-2 gap-4">
            <div class="space-y-2">
              <Label for="context_length">{{ t('pricing.contextLength') }}</Label>
              <Input id="context_length" v-model="editForm.context_length" type="number" :placeholder="t('pricing.contextPlaceholder')" />
            </div>
            <div class="space-y-2">
              <Label for="max_output_tokens">{{ t('pricing.maxOutputTokens') }}</Label>
              <Input id="max_output_tokens" v-model="editForm.max_output_tokens" type="number" :placeholder="t('pricing.maxOutputPlaceholder')" />
            </div>
          </div>

          <div class="space-y-2">
            <Label>{{ t('pricing.capability') }}</Label>
            <div class="flex flex-wrap gap-4">
              <label class="flex items-center gap-2 text-sm">
                <input v-model="editForm.supports_streaming" type="checkbox" class="size-4" />
                {{ t('common.stream') }}
              </label>
              <label class="flex items-center gap-2 text-sm">
                <input v-model="editForm.supports_vision" type="checkbox" class="size-4" />
                {{ t('pricing.vision') }}
              </label>
              <label class="flex items-center gap-2 text-sm">
                <input v-model="editForm.supports_function_calling" type="checkbox" class="size-4" />
                {{ t('pricing.functionCalling') }}
              </label>
              <label class="flex items-center gap-2 text-sm">
                <input v-model="editForm.supports_json_mode" type="checkbox" class="size-4" />
                {{ t('common.jsonMode') }}
              </label>
            </div>
          </div>

          <div class="space-y-2">
            <Label class="text-sm font-medium">{{ t('pricing.creditsConfig') }}</Label>
            <div class="grid grid-cols-2 gap-4">
              <div class="space-y-2">
                <Label for="credits_per_cny">{{ t('pricing.creditsPerCny') }}</Label>
                <Input id="credits_per_cny" v-model="editForm.credits_per_cny" type="text" placeholder="100" />
              </div>
              <div class="space-y-2">
                <Label for="min_charge_credits">{{ t('pricing.minChargeCredits') }}</Label>
                <Input id="min_charge_credits" v-model="editForm.min_charge_credits" type="text" placeholder="0" />
              </div>
            </div>
            <label class="flex items-center gap-2 text-sm">
              <input v-model="editForm.request_quota_supported" type="checkbox" class="size-4" />
              {{ t('pricing.requestQuotaSupported') }}
            </label>
          </div>

          <div class="space-y-2">
            <Label>{{ t('common.status') }}</Label>
            <label class="flex items-center gap-2 text-sm">
              <input v-model="editForm.is_active" type="checkbox" class="size-4" />
              {{ t('common.enabled') }}
            </label>
          </div>
        </div>

        <DialogFooter>
          <Button variant="secondary" @click="dialogOpen = false">{{ t('common.cancel') }}</Button>
          <Button :disabled="isSubmitting" @click="submitEdit">
            <LoaderCircle v-if="isSubmitting" class="mr-2 size-4 animate-spin" />
            {{ t('common.saveChanges') }}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <!-- Use Model Dialog -->
    <UseModelDialog
      :open="useDialogOpen"
      :model-id="useModelId"
      :keys="useKeys"
      @update:open="useDialogOpen = $event"
    />

    <!-- Delete Confirm Dialog -->
    <ConfirmDialog
      :open="!!deleteTarget"
      :title="t('pricing.deleteConfirmTitle')"
      :description="t('pricing.deleteConfirm', { model: deleteTarget?.model_id })"
      :confirm-label="t('common.delete')"
      :cancel-label="t('common.cancel')"
      variant="destructive"
      :loading="isDeleting"
      @confirm="confirmDelete"
      @cancel="deleteTarget = null"
    />
  </div>
</template>
