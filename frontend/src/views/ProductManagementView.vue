<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import { Boxes, CheckCircle2, LoaderCircle, PackagePlus, RefreshCw, Search, ShieldCheck } from 'lucide-vue-next'
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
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
import { Textarea } from '@/components/ui/textarea'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { listDatabaseServices, listWorkspaces, type DatabaseService, type WorkspaceRef } from '@/lib/database-api'
import {
  createProduct,
  enableTokenRouter,
  listProducts,
  type ProductType,
  type WorkspaceProduct,
} from '@/lib/product-api'
import { cn } from '@/lib/utils'

const adminBaseUrl = useStorage('soloapi.admin.base-url', '')
const adminToken = useStorage('soloapi.admin.token', '')
const connection = computed(() => ({ baseUrl: adminBaseUrl.value.trim(), token: adminToken.value.trim() }))
const { t } = useI18n()
const router = useRouter()

const workspaces = ref<WorkspaceRef[]>([])
const selectedWorkspaceId = useStorage('soloapi.products.workspace-id', '')
const products = ref<WorkspaceProduct[]>([])
const databaseServices = ref<DatabaseService[]>([])
const loading = ref(false)
const saving = ref(false)
const builtinAction = ref('')
const createDialogOpen = ref(false)
const statusFilter = ref('')
const feedback = ref<{ type: 'success' | 'error'; message: string } | null>(null)

const productForm = ref({
  name: '',
  slug: '',
  type: 'app' as ProductType,
  description: '',
  database_service_id: '',
  enabled_capabilities: {
    ai_gateway: false,
    usage_metering: false,
    billing: false,
    payment: false,
    api_management: false,
    product_user_management: true,
    agent_task: false,
    database: true,
  } as Record<string, boolean>,
})

const productTypes: ProductType[] = ['app', 'api', 'router', 'agent', 'workflow']
const capabilityKeys = [
  'database',
  'product_user_management',
  'ai_gateway',
  'api_management',
  'usage_metering',
  'billing',
  'payment',
  'agent_task',
]

const activeDatabaseServices = computed(() => databaseServices.value.filter((item) => item.status !== 'disabled'))

function setFeedback(type: 'success' | 'error', message: string) {
  feedback.value = { type, message }
}

function slugify(value: string) {
  return value
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 80)
}

function statusVariant(status: string): 'default' | 'secondary' | 'destructive' | 'outline' {
  if (status === 'active' || status === 'available') return 'default'
  if (status === 'suspended' || status === 'failed' || status === 'error') return 'destructive'
  if (status === 'archived' || status === 'disabled') return 'secondary'
  return 'outline'
}

function formatNumber(value: unknown) {
  const num = Number(value || 0)
  return Number.isFinite(num) ? num.toLocaleString() : '0'
}

function formatMoney(value: unknown) {
  const num = Number(value || 0)
  return Number.isFinite(num) ? `$${num.toFixed(4)}` : '$0.0000'
}

function resetProductForm() {
  productForm.value = {
    name: '',
    slug: '',
    type: 'app',
    description: '',
    database_service_id: activeDatabaseServices.value.find((item) => item.is_default)?.id || activeDatabaseServices.value[0]?.id || '',
    enabled_capabilities: {
      ai_gateway: false,
      usage_metering: false,
      billing: false,
      payment: false,
      api_management: false,
      product_user_management: true,
      agent_task: false,
      database: true,
    },
  }
}

function openCreateProductDialog() {
  resetProductForm()
  createDialogOpen.value = true
}

async function loadWorkspaceData() {
  if (!selectedWorkspaceId.value) return
  const workspaceId = selectedWorkspaceId.value
  const [productList, serviceList] = await Promise.all([
    listProducts(connection.value, workspaceId, statusFilter.value),
    listDatabaseServices(connection.value, workspaceId),
  ])
  products.value = productList
  databaseServices.value = serviceList
  if (!productForm.value.database_service_id) {
    productForm.value.database_service_id = serviceList.find((item) => item.is_default)?.id || serviceList[0]?.id || ''
  }
}

async function loadAll() {
  loading.value = true
  feedback.value = null
  try {
    const workspaceList = await listWorkspaces(connection.value)
    workspaces.value = workspaceList
    const preferredWorkspace = workspaceList.find((item) => item.type !== 'official') || workspaceList[0]
    if (!selectedWorkspaceId.value || !workspaceList.some((item) => item.id === selectedWorkspaceId.value)) {
      selectedWorkspaceId.value = preferredWorkspace?.id || ''
    }
    await loadWorkspaceData()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    loading.value = false
  }
}

async function handleCreateProduct() {
  if (!selectedWorkspaceId.value) {
    setFeedback('error', t('products.feedback.selectWorkspace'))
    return
  }
  if (!productForm.value.database_service_id) {
    setFeedback('error', t('products.feedback.selectDatabaseService'))
    return
  }
  const name = productForm.value.name.trim()
  const slug = productForm.value.slug.trim() || slugify(name)
  if (!name || !slug) {
    setFeedback('error', t('products.feedback.nameAndSlugRequired'))
    return
  }
  saving.value = true
  feedback.value = null
  try {
    const created = await createProduct(connection.value, selectedWorkspaceId.value, {
      name,
      slug,
      type: productForm.value.type,
      description: productForm.value.description,
      database_service_id: productForm.value.database_service_id,
      enabled_capabilities: productForm.value.enabled_capabilities,
    })
    productForm.value.name = ''
    productForm.value.slug = ''
    productForm.value.description = ''
    createDialogOpen.value = false
    setFeedback(created.product_database?.status === 'failed' ? 'error' : 'success', created.warnings?.[0] || t('products.feedback.created'))
    await loadWorkspaceData()
    router.push({ path: `/admin/products/${created.id}`, query: { workspace_id: selectedWorkspaceId.value } })
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    saving.value = false
  }
}

async function handleBuiltinAction(item: WorkspaceProduct) {
  if (!selectedWorkspaceId.value) {
    setFeedback('error', t('products.feedback.selectWorkspace'))
    return
  }
  builtinAction.value = item.slug
  feedback.value = null
  try {
    let workspaceProductId = item.status !== 'not_installed' ? item.id : ''
    if (!workspaceProductId) {
      const enabled = await enableTokenRouter(connection.value, selectedWorkspaceId.value)
      workspaceProductId = enabled.workspace_product_id || enabled.workspace_product?.id || ''
    }
    if (workspaceProductId) {
      await loadWorkspaceData()
      router.push({ path: `/admin/products/${workspaceProductId}`, query: { workspace_id: selectedWorkspaceId.value } })
    }
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    builtinAction.value = ''
  }
}

watch(() => productForm.value.name, (value) => {
  if (!productForm.value.slug) productForm.value.slug = slugify(value)
})

watch([selectedWorkspaceId, statusFilter], async () => {
  feedback.value = null
  await loadWorkspaceData()
})

onMounted(loadAll)
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
      <div>
        <h1 class="text-2xl font-semibold tracking-normal text-slate-900">{{ t('products.title') }}</h1>
        <p class="mt-1 text-sm text-slate-500">{{ t('products.description') }}</p>
      </div>
      <div class="flex items-center gap-2">
        <select v-model="selectedWorkspaceId" class="h-9 rounded-md border border-slate-200 bg-white px-3 text-sm">
          <option v-for="workspace in workspaces" :key="workspace.id" :value="workspace.id">{{ workspace.name }}</option>
        </select>
        <Button :disabled="!selectedWorkspaceId" @click="openCreateProductDialog">
          <PackagePlus class="size-4" />
          {{ t('products.create.title') }}
        </Button>
        <Button variant="outline" :disabled="loading" @click="loadAll">
          <LoaderCircle v-if="loading" class="size-4 animate-spin" />
          <RefreshCw v-else class="size-4" />
          {{ t('common.refresh') }}
        </Button>
      </div>
    </div>

    <div
      v-if="feedback"
      :class="cn(
        'flex items-start gap-2 rounded-md border px-3 py-2 text-sm',
        feedback.type === 'success'
          ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
          : 'border-red-200 bg-red-50 text-red-700'
      )"
    >
      <CheckCircle2 class="mt-0.5 size-4 shrink-0" />
      <span>{{ feedback.message }}</span>
    </div>

    <section>
      <Card>
        <CardHeader class="gap-3 sm:flex-row sm:items-center sm:justify-between">
          <CardTitle class="text-base">{{ t('products.list.title') }}</CardTitle>
          <div class="flex items-center gap-2">
            <Search class="size-4 text-slate-400" />
            <select v-model="statusFilter" class="h-9 rounded-md border border-slate-200 bg-white px-3 text-sm">
              <option value="">{{ t('products.filters.allStatuses') }}</option>
              <option value="draft">{{ t('products.status.draft') }}</option>
              <option value="active">{{ t('products.status.active') }}</option>
              <option value="suspended">{{ t('products.status.suspended') }}</option>
              <option value="archived">{{ t('products.status.archived') }}</option>
            </select>
          </div>
        </CardHeader>
        <CardContent>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{{ t('products.fields.name') }}</TableHead>
                <TableHead>{{ t('products.fields.type') }}</TableHead>
                <TableHead>{{ t('products.fields.database') }}</TableHead>
                <TableHead>{{ t('products.fields.deployments') }}</TableHead>
                <TableHead>{{ t('products.fields.requests24h') }}</TableHead>
                <TableHead>{{ t('products.fields.cost24h') }}</TableHead>
                <TableHead>{{ t('common.status') }}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              <TableRow
                v-for="product in products"
                :key="product.id"
                class="cursor-pointer"
                @click="product.status === 'not_installed' ? undefined : router.push({ path: `/admin/products/${product.id}`, query: { workspace_id: selectedWorkspaceId } })"
              >
                <TableCell>
                  <div class="flex items-center gap-2">
                    <ShieldCheck v-if="product.builtin || product.slug === 'tokenrouter'" class="size-4 text-slate-500" />
                    <div>
                      <div class="font-medium text-slate-900">{{ product.name }}</div>
                      <div class="text-xs text-slate-500">{{ product.slug }}</div>
                    </div>
                  </div>
                </TableCell>
                <TableCell>{{ t(`products.types.${product.type}`) }}</TableCell>
                <TableCell>
                  <Badge :variant="statusVariant(product.database_status || 'missing')">
                    {{ t(`products.databaseStatus.${product.database_status || 'missing'}`) }}
                  </Badge>
                </TableCell>
                <TableCell>{{ product.deployment_binding_count || 0 }}</TableCell>
                <TableCell>{{ formatNumber(product.usage_24h?.requests) }}</TableCell>
                <TableCell>{{ formatMoney(product.usage_24h?.total_cost_usd) }}</TableCell>
                <TableCell>
                  <div class="flex items-center gap-2">
                    <Badge :variant="statusVariant(product.status)">
                      {{ product.status === 'not_installed' ? '未开启' : t(`products.status.${product.status}`) }}
                    </Badge>
                    <Button
                      v-if="product.status === 'not_installed'"
                      size="sm"
                      :disabled="builtinAction === product.slug"
                      @click.stop="handleBuiltinAction(product)"
                    >
                      <LoaderCircle v-if="builtinAction === product.slug" class="size-4 animate-spin" />
                      <PackagePlus v-else class="size-4" />
                      开启
                    </Button>
                  </div>
                </TableCell>
              </TableRow>
              <TableRow v-if="!products.length">
                <TableCell colspan="7" class="h-20 text-center text-slate-500">
                  <Boxes class="mx-auto mb-2 size-5 text-slate-300" />
                  {{ t('products.list.empty') }}
                </TableCell>
              </TableRow>
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </section>

    <Dialog v-model:open="createDialogOpen">
      <DialogContent class="sm:max-w-2xl max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{{ t('products.create.title') }}</DialogTitle>
          <DialogDescription>{{ t('products.create.descriptionPlaceholder') }}</DialogDescription>
        </DialogHeader>
        <div class="grid gap-4 md:grid-cols-2">
          <div class="grid gap-2">
            <Label>{{ t('products.fields.name') }}</Label>
            <Input v-model="productForm.name" :placeholder="t('products.create.namePlaceholder')" />
          </div>
          <div class="grid gap-2">
            <Label>{{ t('products.fields.slug') }}</Label>
            <Input v-model="productForm.slug" placeholder="soloppt" />
          </div>
          <div class="grid gap-2">
            <Label>{{ t('products.fields.type') }}</Label>
            <select v-model="productForm.type" class="h-9 rounded-md border border-slate-200 bg-white px-3 text-sm">
              <option v-for="type in productTypes" :key="type" :value="type">{{ t(`products.types.${type}`) }}</option>
            </select>
          </div>
          <div class="grid gap-2">
            <Label>{{ t('products.fields.databaseService') }}</Label>
            <select v-model="productForm.database_service_id" class="h-9 rounded-md border border-slate-200 bg-white px-3 text-sm">
              <option value="">{{ t('products.create.selectDatabaseService') }}</option>
              <option v-for="service in activeDatabaseServices" :key="service.id" :value="service.id">
                {{ service.name }} / {{ service.service_type }}
              </option>
            </select>
          </div>
          <div class="grid gap-2 md:col-span-2">
            <Label>{{ t('products.fields.description') }}</Label>
            <Textarea v-model="productForm.description" :placeholder="t('products.create.descriptionPlaceholder')" />
          </div>
          <div class="space-y-2 md:col-span-2">
            <Label>{{ t('products.fields.capabilities') }}</Label>
            <div class="grid grid-cols-2 gap-2 md:grid-cols-4">
              <label v-for="key in capabilityKeys" :key="key" class="flex items-center gap-2 rounded border border-slate-200 px-2 py-1.5 text-xs">
                <input v-model="productForm.enabled_capabilities[key]" type="checkbox" class="size-3.5" />
                <span>{{ t(`products.capabilities.${key}`) }}</span>
              </label>
            </div>
          </div>
        </div>
        <DialogFooter>
          <Button variant="secondary" @click="createDialogOpen = false">{{ t('common.cancel') }}</Button>
          <Button :disabled="saving || !activeDatabaseServices.length" @click="handleCreateProduct">
            <LoaderCircle v-if="saving" class="size-4 animate-spin" />
            <PackagePlus v-else class="size-4" />
            {{ t('products.create.submit') }}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  </div>
</template>
