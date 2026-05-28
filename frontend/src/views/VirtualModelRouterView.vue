<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import {
  AlertTriangle,
  CheckSquare,
  CheckCircle2,
  LoaderCircle,
  PencilLine,
  Plus,
  RefreshCw,
  Route,
  Search,
  Shuffle,
  Square,
  Trash2,
} from 'lucide-vue-next'
import { computed, onMounted, ref } from 'vue'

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
import { listModelPricing, type ModelPricingRecord } from '@/lib/model-pricing-api'
import { displayProviderName } from '@/lib/provider-display'
import { listProviders, type ProviderRecord } from '@/lib/provider-api'
import {
  createVirtualModel,
  createVirtualModelCandidate,
  deleteVirtualModel,
  deleteVirtualModelCandidate,
  listVirtualModels,
  updateVirtualModel,
  updateVirtualModelCandidate,
  type PricingPolicy,
  type VirtualModelCandidatePayload,
  type VirtualModelCandidateRecord,
  type VirtualModelMode,
  type VirtualModelRecord,
} from '@/lib/virtual-model-api'

type CapabilityValue = 'inherit' | 'true' | 'false'

interface RouteForm {
  model_id: string
  display_name: string
  mode: VirtualModelMode
  pricing_policy: PricingPolicy
  expose_to_users: boolean
  is_active: boolean
  quality_weight: string
  speed_weight: string
  reliability_weight: string
  cost_weight: string
  exploration_rate: string
  top_k: string
  notes: string
}

interface CandidateForm {
  target_model: string
  provider_id: string
  weight: string
  quality_score: string
  min_context_length: string
  supports_vision: CapabilityValue
  supports_function_calling: CapabilityValue
  supports_json_mode: CapabilityValue
  is_active: boolean
  sort_order: string
  notes: string
}

const adminBaseUrl = useStorage('soloapi.admin.base-url', '')
const adminToken = useStorage('soloapi.admin.token', '')

const models = ref<VirtualModelRecord[]>([])
const providers = ref<ProviderRecord[]>([])
const pricingModels = ref<ModelPricingRecord[]>([])
const selectedModelId = ref('')
const isLoading = ref(false)
const isSubmittingRoute = ref(false)
const isSubmittingCandidate = ref(false)
const feedback = ref<{ type: 'success' | 'error'; message: string } | null>(null)

const routeDialogOpen = ref(false)
const editingRoute = ref<VirtualModelRecord | null>(null)
const routeDeleteTarget = ref<VirtualModelRecord | null>(null)
const isDeletingRoute = ref(false)

const candidateDialogOpen = ref(false)
const editingCandidate = ref<VirtualModelCandidateRecord | null>(null)
const candidateDeleteTarget = ref<VirtualModelCandidateRecord | null>(null)
const isDeletingCandidate = ref(false)
const showCandidateAdvanced = ref(false)
const candidateSearch = ref('')
const selectedCandidateTargets = ref<Set<string>>(new Set())

const connection = computed(() => ({
  baseUrl: adminBaseUrl.value.trim(),
  token: adminToken.value.trim(),
}))

const selectedModel = computed(() => models.value.find((model) => model.model_id === selectedModelId.value) || null)
const virtualModelIdSet = computed(() => new Set(models.value.map((model) => model.model_id.toLowerCase())))
const selectedCandidateTargetSet = computed(
  () => new Set((selectedModel.value?.candidates || []).map((candidate) => candidate.target_model.toLowerCase())),
)
const availableCandidateModels = computed(() => {
  const currentTarget = candidateForm.value.target_model.toLowerCase()
  return pricingModels.value
    .filter((model) => {
      const modelId = model.model_id.toLowerCase()
      if (modelId === currentTarget) return true
      if (selectedCandidateTargetSet.value.has(modelId)) return false
      return model.is_active && !virtualModelIdSet.value.has(modelId)
    })
    .sort((a, b) => a.model_id.localeCompare(b.model_id))
})
const candidateModelOptions = computed(() => {
  const keyword = candidateSearch.value.trim().toLowerCase()
  if (!keyword) return availableCandidateModels.value
  return availableCandidateModels.value.filter((model) => {
    const modelId = model.model_id.toLowerCase()
    return modelId.includes(keyword) || model.display_name.toLowerCase().includes(keyword)
  })
})
const selectedCandidateCount = computed(() => selectedCandidateTargets.value.size)
const areAllVisibleCandidatesSelected = computed(
  () =>
    !editingCandidate.value &&
    candidateModelOptions.value.length > 0 &&
    candidateModelOptions.value.every((model) => selectedCandidateTargets.value.has(model.model_id)),
)

const stats = computed(() => ({
  total: models.value.length,
  active: models.value.filter((model) => model.is_active).length,
  candidates: models.value.reduce((sum, model) => sum + model.candidates.length, 0),
}))

const routeForm = ref<RouteForm>(defaultRouteForm())
const candidateForm = ref<CandidateForm>(defaultCandidateForm())

function defaultRouteForm(): RouteForm {
  return {
    model_id: '',
    display_name: '',
    mode: 'auto',
    pricing_policy: 'alias',
    expose_to_users: true,
    is_active: true,
    quality_weight: '0.40',
    speed_weight: '0.30',
    reliability_weight: '0.20',
    cost_weight: '0.10',
    exploration_rate: '0',
    top_k: '3',
    notes: '',
  }
}

function defaultCandidateForm(): CandidateForm {
  return {
    target_model: '',
    provider_id: '__auto__',
    weight: '100',
    quality_score: '50',
    min_context_length: '',
    supports_vision: 'inherit',
    supports_function_calling: 'inherit',
    supports_json_mode: 'inherit',
    is_active: true,
    sort_order: '0',
    notes: '',
  }
}

function setFeedback(type: 'success' | 'error', message: string) {
  feedback.value = { type, message }
}

function numericConfig(value: string, fallback: number) {
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : fallback
}

function optionalNumber(value: string): number | null {
  const trimmed = value.trim()
  if (!trimmed) return null
  const parsed = Number(trimmed)
  return Number.isFinite(parsed) ? parsed : null
}

function boolToCapability(value: boolean | null): CapabilityValue {
  if (value === true) return 'true'
  if (value === false) return 'false'
  return 'inherit'
}

function capabilityToBool(value: CapabilityValue): boolean | null {
  if (value === 'true') return true
  if (value === 'false') return false
  return null
}

function routeConfigFromForm() {
  return {
    quality_weight: numericConfig(routeForm.value.quality_weight, 0.4),
    speed_weight: numericConfig(routeForm.value.speed_weight, 0.3),
    reliability_weight: numericConfig(routeForm.value.reliability_weight, 0.2),
    cost_weight: numericConfig(routeForm.value.cost_weight, 0.1),
    exploration_rate: numericConfig(routeForm.value.exploration_rate, 0),
    top_k: Math.max(1, Math.round(numericConfig(routeForm.value.top_k, 3))),
  }
}

function candidatePayloadFromForm(targetModel = candidateForm.value.target_model): VirtualModelCandidatePayload {
  return {
    target_model: targetModel.trim().toLowerCase(),
    provider_id: candidateForm.value.provider_id === '__auto__' ? null : candidateForm.value.provider_id,
    weight: Math.max(0, Math.round(numericConfig(candidateForm.value.weight, 100))),
    quality_score: candidateForm.value.quality_score || '50',
    min_context_length: optionalNumber(candidateForm.value.min_context_length),
    supports_vision: capabilityToBool(candidateForm.value.supports_vision),
    supports_function_calling: capabilityToBool(candidateForm.value.supports_function_calling),
    supports_json_mode: capabilityToBool(candidateForm.value.supports_json_mode),
    is_active: candidateForm.value.is_active,
    sort_order: Math.round(numericConfig(candidateForm.value.sort_order, 0)),
    notes: candidateForm.value.notes,
  }
}

function candidatePayloadFromRecord(candidate: VirtualModelCandidateRecord): VirtualModelCandidatePayload {
  return {
    target_model: candidate.target_model,
    provider_id: candidate.provider_id,
    weight: candidate.weight,
    quality_score: candidate.quality_score,
    min_context_length: candidate.min_context_length,
    supports_vision: candidate.supports_vision,
    supports_function_calling: candidate.supports_function_calling,
    supports_json_mode: candidate.supports_json_mode,
    is_active: candidate.is_active,
    sort_order: candidate.sort_order,
    notes: candidate.notes || '',
  }
}

async function refreshData(preferredModelId = selectedModelId.value) {
  isLoading.value = true
  feedback.value = null
  try {
    const [modelRows, providerRows, pricingRows] = await Promise.all([
      listVirtualModels(connection.value),
      listProviders(connection.value),
      listModelPricing(connection.value),
    ])
    models.value = modelRows
    providers.value = providerRows
    pricingModels.value = pricingRows
    const preferredExists = modelRows.some((model) => model.model_id === preferredModelId)
    selectedModelId.value = preferredExists ? preferredModelId : (modelRows[0]?.model_id || '')
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : '加载模型路由失败')
  } finally {
    isLoading.value = false
  }
}

function openCreateRouteDialog(mode: VirtualModelMode = 'auto') {
  editingRoute.value = null
  routeForm.value = { ...defaultRouteForm(), mode, model_id: mode }
  routeDialogOpen.value = true
}

function openEditRouteDialog(model: VirtualModelRecord) {
  editingRoute.value = model
  const config = model.config || {}
  routeForm.value = {
    model_id: model.model_id,
    display_name: model.display_name,
    mode: model.mode,
    pricing_policy: model.pricing_policy,
    expose_to_users: model.expose_to_users,
    is_active: model.is_active,
    quality_weight: String(config.quality_weight ?? '0.40'),
    speed_weight: String(config.speed_weight ?? '0.30'),
    reliability_weight: String(config.reliability_weight ?? '0.20'),
    cost_weight: String(config.cost_weight ?? '0.10'),
    exploration_rate: String(config.exploration_rate ?? '0'),
    top_k: String(config.top_k ?? '3'),
    notes: model.notes || '',
  }
  routeDialogOpen.value = true
}

async function submitRoute() {
  isSubmittingRoute.value = true
  feedback.value = null
  try {
    const payload = {
      display_name: routeForm.value.display_name,
      mode: routeForm.value.mode,
      pricing_policy: routeForm.value.pricing_policy,
      expose_to_users: routeForm.value.expose_to_users,
      is_active: routeForm.value.is_active,
      config: routeConfigFromForm(),
      notes: routeForm.value.notes,
    }
    const saved = editingRoute.value
      ? await updateVirtualModel(connection.value, editingRoute.value.model_id, payload)
      : await createVirtualModel(connection.value, {
        ...payload,
        model_id: routeForm.value.model_id.trim().toLowerCase(),
      })
    routeDialogOpen.value = false
    setFeedback('success', `${saved.model_id} 已保存`)
    await refreshData(saved.model_id)
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : '保存模型路由失败')
  } finally {
    isSubmittingRoute.value = false
  }
}

async function toggleRoute(model: VirtualModelRecord, field: 'is_active' | 'expose_to_users', value: boolean) {
  try {
    await updateVirtualModel(connection.value, model.model_id, { [field]: value })
    await refreshData(model.model_id)
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : '更新模型路由失败')
  }
}

function openCreateCandidateDialog() {
  editingCandidate.value = null
  candidateForm.value = defaultCandidateForm()
  candidateForm.value.target_model = ''
  candidateSearch.value = ''
  selectedCandidateTargets.value = new Set()
  showCandidateAdvanced.value = false
  candidateDialogOpen.value = true
}

function openEditCandidateDialog(candidate: VirtualModelCandidateRecord) {
  editingCandidate.value = candidate
  showCandidateAdvanced.value = true
  candidateSearch.value = ''
  selectedCandidateTargets.value = new Set()
  candidateForm.value = {
    target_model: candidate.target_model,
    provider_id: candidate.provider_id || '__auto__',
    weight: String(candidate.weight ?? 100),
    quality_score: String(candidate.quality_score ?? '50'),
    min_context_length: candidate.min_context_length != null ? String(candidate.min_context_length) : '',
    supports_vision: boolToCapability(candidate.supports_vision),
    supports_function_calling: boolToCapability(candidate.supports_function_calling),
    supports_json_mode: boolToCapability(candidate.supports_json_mode),
    is_active: candidate.is_active,
    sort_order: String(candidate.sort_order ?? 0),
    notes: candidate.notes || '',
  }
  candidateDialogOpen.value = true
}

function toggleCandidateTarget(modelId: string, checked: boolean) {
  const next = new Set(selectedCandidateTargets.value)
  if (checked) {
    next.add(modelId)
  } else {
    next.delete(modelId)
  }
  selectedCandidateTargets.value = next
}

function toggleAllVisibleCandidateTargets() {
  const next = new Set(selectedCandidateTargets.value)
  if (areAllVisibleCandidatesSelected.value) {
    candidateModelOptions.value.forEach((model) => next.delete(model.model_id))
  } else {
    candidateModelOptions.value.forEach((model) => next.add(model.model_id))
  }
  selectedCandidateTargets.value = next
}

async function submitCandidate() {
  if (!selectedModel.value) return
  isSubmittingCandidate.value = true
  feedback.value = null
  try {
    if (editingCandidate.value) {
      const payload = candidatePayloadFromForm()
      await updateVirtualModelCandidate(connection.value, editingCandidate.value.id, payload)
    } else {
      const targetModels = [...selectedCandidateTargets.value]
      if (!targetModels.length) {
        setFeedback('error', '请选择至少一个真实模型')
        return
      }
      await Promise.all(
        targetModels.map((targetModel) =>
          createVirtualModelCandidate(connection.value, selectedModel.value!.model_id, candidatePayloadFromForm(targetModel)),
        ),
      )
    }
    candidateDialogOpen.value = false
    setFeedback('success', editingCandidate.value ? '候选模型已保存' : `已添加 ${selectedCandidateTargets.value.size} 个真实模型`)
    await refreshData(selectedModel.value.model_id)
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : '保存候选模型失败')
  } finally {
    isSubmittingCandidate.value = false
  }
}

async function toggleCandidate(candidate: VirtualModelCandidateRecord, isActive: boolean) {
  try {
    await updateVirtualModelCandidate(connection.value, candidate.id, {
      ...candidatePayloadFromRecord(candidate),
      is_active: isActive,
    })
    if (selectedModel.value) await refreshData(selectedModel.value.model_id)
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : '更新候选模型失败')
  }
}

async function confirmDeleteRoute() {
  if (!routeDeleteTarget.value) return
  isDeletingRoute.value = true
  try {
    await deleteVirtualModel(connection.value, routeDeleteTarget.value.model_id)
    setFeedback('success', `${routeDeleteTarget.value.model_id} 已删除`)
    routeDeleteTarget.value = null
    await refreshData()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : '删除模型路由失败')
  } finally {
    isDeletingRoute.value = false
  }
}

async function confirmDeleteCandidate() {
  if (!candidateDeleteTarget.value) return
  isDeletingCandidate.value = true
  try {
    await deleteVirtualModelCandidate(connection.value, candidateDeleteTarget.value.id)
    setFeedback('success', '候选模型已删除')
    candidateDeleteTarget.value = null
    if (selectedModel.value) await refreshData(selectedModel.value.model_id)
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : '删除候选模型失败')
  } finally {
    isDeletingCandidate.value = false
  }
}

onMounted(() => refreshData())
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-wrap items-center justify-between gap-4">
      <div>
        <h1 class="text-xl font-semibold tracking-tight">模型路由器</h1>
        <p class="mt-0.5 text-sm text-muted-foreground">配置 auto/random 的候选模型、权重与评分参数。</p>
      </div>
      <div class="flex items-center gap-6 text-sm">
        <div class="text-center">
          <div class="text-lg font-semibold">{{ stats.total }}</div>
          <div class="text-xs text-muted-foreground">路由</div>
        </div>
        <div class="text-center">
          <div class="text-lg font-semibold text-emerald-600">{{ stats.active }}</div>
          <div class="text-xs text-muted-foreground">启用</div>
        </div>
        <div class="text-center">
          <div class="text-lg font-semibold text-blue-600">{{ stats.candidates }}</div>
          <div class="text-xs text-muted-foreground">候选</div>
        </div>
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

    <div class="grid gap-5 xl:grid-cols-[minmax(0,1fr)_minmax(420px,0.72fr)]">
      <Card class="border-border/60 shadow-sm">
        <CardHeader class="space-y-4">
          <div class="flex flex-wrap items-center justify-between gap-3">
            <CardTitle class="text-base font-medium">路由列表</CardTitle>
            <div class="flex items-center gap-2">
              <Button size="sm" variant="outline" @click="openCreateRouteDialog('random')">
                <Shuffle class="mr-2 size-4" /> random
              </Button>
              <Button size="sm" @click="openCreateRouteDialog('auto')">
                <Plus class="mr-2 size-4" /> auto
              </Button>
              <Button size="sm" variant="outline" :disabled="isLoading" @click="refreshData()">
                <RefreshCw :class="['mr-2 size-4', isLoading ? 'animate-spin' : '']" /> 刷新
              </Button>
            </div>
          </div>
        </CardHeader>
        <CardContent>
          <div class="overflow-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>模型</TableHead>
                  <TableHead>模式</TableHead>
                  <TableHead>候选</TableHead>
                  <TableHead>路由</TableHead>
                  <TableHead>展示</TableHead>
                  <TableHead class="text-right">操作</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                <TableRow
                  v-for="model in models"
                  :key="model.id"
                  :class="selectedModelId === model.model_id ? 'bg-slate-50' : ''"
                  @click="selectedModelId = model.model_id"
                >
                  <TableCell class="min-w-[190px]">
                    <div class="flex items-center gap-2">
                      <Route v-if="model.mode === 'auto'" class="size-4 text-blue-600" />
                      <Shuffle v-else class="size-4 text-violet-600" />
                      <div>
                        <div class="font-mono text-sm font-medium">{{ model.model_id }}</div>
                        <div class="text-xs text-muted-foreground">{{ model.display_name || '-' }}</div>
                      </div>
                    </div>
                  </TableCell>
                  <TableCell>
                    <Badge variant="secondary">{{ model.mode }}</Badge>
                  </TableCell>
                  <TableCell class="text-sm text-muted-foreground">{{ model.candidates.length }}</TableCell>
                  <TableCell>
                    <Switch :model-value="model.is_active" @update:model-value="toggleRoute(model, 'is_active', Boolean($event))" />
                  </TableCell>
                  <TableCell>
                    <Switch :model-value="model.expose_to_users" @update:model-value="toggleRoute(model, 'expose_to_users', Boolean($event))" />
                  </TableCell>
                  <TableCell class="text-right">
                    <div class="flex justify-end gap-2">
                      <Button size="sm" variant="secondary" @click.stop="openEditRouteDialog(model)">
                        <PencilLine class="mr-2 size-3" /> 编辑
                      </Button>
                      <Button size="sm" variant="outline" class="text-destructive hover:text-destructive" @click.stop="routeDeleteTarget = model">
                        <Trash2 class="mr-2 size-3" /> 删除
                      </Button>
                    </div>
                  </TableCell>
                </TableRow>
                <TableRow v-if="!isLoading && !models.length">
                  <TableCell colspan="6" class="py-14 text-center text-sm text-muted-foreground">暂无模型路由</TableCell>
                </TableRow>
                <TableRow v-if="isLoading">
                  <TableCell colspan="6" class="py-14 text-center text-sm text-muted-foreground">
                    <LoaderCircle class="mr-2 inline size-4 animate-spin" /> 加载中...
                  </TableCell>
                </TableRow>
              </TableBody>
            </Table>
          </div>
        </CardContent>
      </Card>

      <Card class="border-border/60 shadow-sm">
        <CardHeader class="space-y-4">
          <div class="flex flex-wrap items-center justify-between gap-3">
            <CardTitle class="text-base font-medium">
              {{ selectedModel ? `${selectedModel.model_id} 的真实模型池` : '真实模型池' }}
            </CardTitle>
            <Button size="sm" :disabled="!selectedModel || !availableCandidateModels.length" @click="openCreateCandidateDialog">
              <Plus class="mr-2 size-4" /> 添加真实模型
            </Button>
          </div>
          <p v-if="selectedModel" class="text-sm text-muted-foreground">
            用户请求 <span class="font-mono text-slate-700">{{ selectedModel.model_id }}</span> 时，会从下面这些真实模型中选择一个。
          </p>
          <div v-if="selectedModel" class="grid grid-cols-2 gap-3 text-sm md:grid-cols-4">
            <div>
              <div class="text-xs text-muted-foreground">计费</div>
              <div class="font-medium">{{ selectedModel.pricing_policy === 'alias' ? '按别名' : '按命中模型' }}</div>
            </div>
            <div>
              <div class="text-xs text-muted-foreground">质量</div>
              <div class="font-medium">{{ selectedModel.config.quality_weight ?? 0.4 }}</div>
            </div>
            <div>
              <div class="text-xs text-muted-foreground">速度</div>
              <div class="font-medium">{{ selectedModel.config.speed_weight ?? 0.3 }}</div>
            </div>
            <div>
              <div class="text-xs text-muted-foreground">探索</div>
              <div class="font-medium">{{ selectedModel.config.exploration_rate ?? 0 }}</div>
            </div>
          </div>
        </CardHeader>
        <CardContent>
          <div v-if="!selectedModel" class="py-14 text-center text-sm text-muted-foreground">先选择左侧的 auto/random 路由</div>
          <div v-else class="space-y-3">
            <div
              v-for="candidate in selectedModel.candidates"
              :key="candidate.id"
              class="rounded-lg border border-slate-200 bg-white p-3"
            >
              <div class="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div class="font-mono text-sm font-semibold">{{ candidate.target_model }}</div>
                  <div class="mt-1 flex flex-wrap gap-1">
                    <Badge variant="secondary" class="text-[10px]">权重 {{ candidate.weight }}</Badge>
                    <Badge variant="secondary" class="text-[10px]">评分 {{ candidate.quality_score }}</Badge>
                    <Badge v-if="candidate.provider_name" variant="secondary" class="text-[10px]">{{ displayProviderName(candidate.provider_name, candidate.provider_id) }}</Badge>
                    <Badge v-if="candidate.min_context_length" variant="secondary" class="text-[10px]">{{ candidate.min_context_length }} ctx</Badge>
                  </div>
                </div>
                <div class="flex items-center gap-2">
                  <Switch :model-value="candidate.is_active" @update:model-value="toggleCandidate(candidate, Boolean($event))" />
                  <Button size="sm" variant="secondary" @click="openEditCandidateDialog(candidate)">
                    <PencilLine class="mr-2 size-3" /> 编辑
                  </Button>
                  <Button size="sm" variant="outline" class="text-destructive hover:text-destructive" @click="candidateDeleteTarget = candidate">
                    <Trash2 class="mr-2 size-3" /> 删除
                  </Button>
                </div>
              </div>
            </div>
            <div v-if="!selectedModel.candidates.length" class="py-14 text-center text-sm text-muted-foreground">暂无真实模型，点击“添加真实模型”挂到当前路由</div>
          </div>
        </CardContent>
      </Card>
    </div>

    <Dialog v-model:open="routeDialogOpen">
      <DialogContent class="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{{ editingRoute ? '编辑模型路由' : '创建模型路由' }}</DialogTitle>
          <DialogDescription>保存后会在模型定价页生成同名定价记录，默认仍需手动开启。</DialogDescription>
        </DialogHeader>
        <div class="grid gap-4 py-2">
          <div class="grid gap-4 md:grid-cols-2">
            <div class="space-y-2">
              <Label for="route_model_id">模型 ID</Label>
              <Input id="route_model_id" v-model="routeForm.model_id" :disabled="!!editingRoute" placeholder="auto" />
            </div>
            <div class="space-y-2">
              <Label for="route_display_name">显示名称</Label>
              <Input id="route_display_name" v-model="routeForm.display_name" placeholder="智能模型" />
            </div>
          </div>
          <div class="grid gap-4 md:grid-cols-2">
            <div class="space-y-2">
              <Label>模式</Label>
              <Select v-model="routeForm.mode">
                <SelectTrigger><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="auto">auto</SelectItem>
                  <SelectItem value="random">random</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div class="space-y-2">
              <Label>计费策略</Label>
              <Select v-model="routeForm.pricing_policy">
                <SelectTrigger><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="alias">按别名</SelectItem>
                  <SelectItem value="selected_model">按命中模型</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>
          <div class="grid gap-4 md:grid-cols-3">
            <div class="space-y-2">
              <Label for="quality_weight">质量权重</Label>
              <Input id="quality_weight" v-model="routeForm.quality_weight" type="number" step="0.01" />
            </div>
            <div class="space-y-2">
              <Label for="speed_weight">速度权重</Label>
              <Input id="speed_weight" v-model="routeForm.speed_weight" type="number" step="0.01" />
            </div>
            <div class="space-y-2">
              <Label for="reliability_weight">稳定权重</Label>
              <Input id="reliability_weight" v-model="routeForm.reliability_weight" type="number" step="0.01" />
            </div>
          </div>
          <div class="grid gap-4 md:grid-cols-3">
            <div class="space-y-2">
              <Label for="cost_weight">成本权重</Label>
              <Input id="cost_weight" v-model="routeForm.cost_weight" type="number" step="0.01" />
            </div>
            <div class="space-y-2">
              <Label for="exploration_rate">探索率</Label>
              <Input id="exploration_rate" v-model="routeForm.exploration_rate" type="number" step="0.01" min="0" max="1" />
            </div>
            <div class="space-y-2">
              <Label for="top_k">Top K</Label>
              <Input id="top_k" v-model="routeForm.top_k" type="number" min="1" />
            </div>
          </div>
          <div class="flex flex-wrap gap-6">
            <label class="flex items-center gap-2 text-sm">
              <Switch v-model:model-value="routeForm.is_active" /> 路由启用
            </label>
            <label class="flex items-center gap-2 text-sm">
              <Switch v-model:model-value="routeForm.expose_to_users" /> 展示给用户
            </label>
          </div>
          <div class="space-y-2">
            <Label for="route_notes">备注</Label>
            <Textarea id="route_notes" v-model="routeForm.notes" rows="3" />
          </div>
        </div>
        <DialogFooter>
          <Button variant="secondary" @click="routeDialogOpen = false">取消</Button>
          <Button :disabled="isSubmittingRoute" @click="submitRoute">
            <LoaderCircle v-if="isSubmittingRoute" class="mr-2 size-4 animate-spin" />
            保存
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <Dialog v-model:open="candidateDialogOpen">
      <DialogContent class="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{{ editingCandidate ? '编辑真实模型' : `给 ${selectedModel?.model_id || ''} 批量添加真实模型` }}</DialogTitle>
          <DialogDescription>
            勾选上游真实模型。用户请求 {{ selectedModel?.model_id || '当前路由' }} 时，会从它们里面路由。
          </DialogDescription>
        </DialogHeader>
        <div class="grid gap-4 py-2">
          <div v-if="editingCandidate" class="space-y-2">
            <Label>真实模型</Label>
            <div class="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 font-mono text-sm">
              {{ candidateForm.target_model }}
            </div>
          </div>
          <div v-else class="space-y-3">
            <div class="relative">
              <Search class="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
              <Input v-model="candidateSearch" class="pl-9" placeholder="搜索已开启的真实模型" />
            </div>
            <div class="flex items-center justify-between text-sm">
              <button class="flex items-center gap-2 text-slate-600" @click="toggleAllVisibleCandidateTargets">
                <CheckSquare v-if="areAllVisibleCandidatesSelected" class="size-4 text-blue-600" />
                <Square v-else class="size-4" />
                已选择 {{ selectedCandidateCount }} 个
              </button>
              <span class="text-xs text-muted-foreground">可选 {{ candidateModelOptions.length }} 个</span>
            </div>
            <div class="max-h-72 overflow-auto rounded-lg border border-slate-200 bg-white">
              <button
                v-for="model in candidateModelOptions"
                :key="model.model_id"
                type="button"
                class="flex w-full items-center gap-3 border-b border-slate-100 px-3 py-2 text-left last:border-b-0 hover:bg-slate-50"
                @click="toggleCandidateTarget(model.model_id, !selectedCandidateTargets.has(model.model_id))"
              >
                <CheckSquare v-if="selectedCandidateTargets.has(model.model_id)" class="size-4 shrink-0 text-blue-600" />
                <Square v-else class="size-4 shrink-0 text-slate-400" />
                <span class="min-w-0 flex-1">
                  <span class="block truncate text-sm font-medium">{{ model.display_name || model.model_id }}</span>
                  <span class="block truncate font-mono text-xs text-muted-foreground">{{ model.model_id }}</span>
                </span>
              </button>
              <div v-if="!candidateModelOptions.length" class="px-3 py-8 text-center text-sm text-amber-600">
                {{ availableCandidateModels.length ? '没有匹配的真实模型' : '没有可选真实模型。先到“模型定价”页开启至少一个非 auto/random 的真实模型。' }}
              </div>
            </div>
          </div>

          <label class="flex items-center gap-2 text-sm">
            <Switch v-model:model-value="candidateForm.is_active" /> 启用这个候选
          </label>

          <Button type="button" variant="outline" size="sm" class="w-fit" @click="showCandidateAdvanced = !showCandidateAdvanced">
            {{ showCandidateAdvanced ? '收起高级设置' : '展开高级设置' }}
          </Button>

          <div v-if="showCandidateAdvanced" class="space-y-4 rounded-lg border border-slate-200 bg-slate-50 p-3">
            <div class="space-y-2">
              <Label>限定供应商</Label>
              <Select v-model="candidateForm.provider_id">
                <SelectTrigger><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="__auto__">自动选择</SelectItem>
                  <SelectItem v-for="provider in providers" :key="provider.id" :value="provider.id">{{ displayProviderName(provider.name, provider.id) }}</SelectItem>
                </SelectContent>
              </Select>
            </div>
          <div class="grid gap-4 md:grid-cols-4">
            <div class="space-y-2">
              <Label for="candidate_weight">权重</Label>
              <Input id="candidate_weight" v-model="candidateForm.weight" type="number" min="0" />
            </div>
            <div class="space-y-2">
              <Label for="candidate_quality">质量评分</Label>
              <Input id="candidate_quality" v-model="candidateForm.quality_score" type="number" min="0" max="100" step="0.01" />
            </div>
            <div class="space-y-2">
              <Label for="candidate_context">最小上下文</Label>
              <Input id="candidate_context" v-model="candidateForm.min_context_length" type="number" />
            </div>
            <div class="space-y-2">
              <Label for="candidate_sort">排序</Label>
              <Input id="candidate_sort" v-model="candidateForm.sort_order" type="number" />
            </div>
          </div>
          <div class="grid gap-4 md:grid-cols-3">
            <div class="space-y-2">
              <Label>视觉</Label>
              <Select v-model="candidateForm.supports_vision">
                <SelectTrigger><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="inherit">继承定价</SelectItem>
                  <SelectItem value="true">支持</SelectItem>
                  <SelectItem value="false">不支持</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div class="space-y-2">
              <Label>函数调用</Label>
              <Select v-model="candidateForm.supports_function_calling">
                <SelectTrigger><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="inherit">继承定价</SelectItem>
                  <SelectItem value="true">支持</SelectItem>
                  <SelectItem value="false">不支持</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div class="space-y-2">
              <Label>JSON</Label>
              <Select v-model="candidateForm.supports_json_mode">
                <SelectTrigger><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="inherit">继承定价</SelectItem>
                  <SelectItem value="true">支持</SelectItem>
                  <SelectItem value="false">不支持</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>
          <div class="space-y-2">
            <Label for="candidate_notes">备注</Label>
            <Textarea id="candidate_notes" v-model="candidateForm.notes" rows="3" />
          </div>
          </div>
        </div>
        <DialogFooter>
          <Button variant="secondary" @click="candidateDialogOpen = false">取消</Button>
          <Button :disabled="isSubmittingCandidate || (editingCandidate ? !candidateForm.target_model : !selectedCandidateCount)" @click="submitCandidate">
            <LoaderCircle v-if="isSubmittingCandidate" class="mr-2 size-4 animate-spin" />
            {{ editingCandidate ? '保存' : `添加 ${selectedCandidateCount} 个` }}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <ConfirmDialog
      :open="!!routeDeleteTarget"
      title="删除模型路由"
      :description="`确定删除 ${routeDeleteTarget?.model_id || ''} 吗？`"
      confirm-label="删除"
      cancel-label="取消"
      variant="destructive"
      :loading="isDeletingRoute"
      @confirm="confirmDeleteRoute"
      @cancel="routeDeleteTarget = null"
    />

    <ConfirmDialog
      :open="!!candidateDeleteTarget"
      title="删除候选模型"
      :description="`确定删除 ${candidateDeleteTarget?.target_model || ''} 吗？`"
      confirm-label="删除"
      cancel-label="取消"
      variant="destructive"
      :loading="isDeletingCandidate"
      @confirm="confirmDeleteCandidate"
      @cancel="candidateDeleteTarget = null"
    />
  </div>
</template>
