<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import { Boxes, CheckCircle2, Cloud, LoaderCircle, PackagePlus, PlugZap, RefreshCw, Search, Server, ShieldCheck } from 'lucide-vue-next'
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
type CreateMode = 'gateway' | 'external_service' | 'cloudflare_fullstack' | 'server_fullstack'

const productForm = ref({
  mode: 'external_service' as CreateMode,
  name: '',
  slug: '',
  type: 'api' as ProductType,
  description: '',
  database_service_id: '',
  fullstack_platform: 'server' as 'cloudflare' | 'server',
  external_service_type: 'dify',
  external_service_url: '',
  external_service_api_key: '',
  github_repository_url: '',
  enabled_capabilities: {
    ai_gateway: true,
    usage_metering: true,
    billing: true,
    payment: true,
    api_management: true,
    product_user_management: true,
    agent_task: false,
    database: false,
  } as Record<string, boolean>,
})

const activeDatabaseServices = computed(() => databaseServices.value.filter((item) => item.status !== 'disabled'))
const isGatewayMode = computed(() => productForm.value.mode === 'gateway')
const isExternalServiceMode = computed(() => productForm.value.mode === 'external_service')
const isFullstackMode = computed(() => productForm.value.mode === 'cloudflare_fullstack' || productForm.value.mode === 'server_fullstack')
const isCloudflareFullstack = computed(() => productForm.value.mode === 'cloudflare_fullstack')
const preferredCloudflareDatabaseServiceId = computed(() => {
  const services = activeDatabaseServices.value
  return services.find((item) => item.service_type === 'cloudflare_d1' && item.status === 'available')?.id
    || services.find((item) => item.service_type === 'cloudflare_d1')?.id
    || ''
})
const preferredServerDatabaseServiceId = computed(() => {
  const services = activeDatabaseServices.value
  return services.find((item) => item.is_default && item.service_type !== 'cloudflare_d1')?.id
    || services.find((item) => item.is_default)?.id
    || services[0]?.id
    || ''
})
const preferredDatabaseServiceId = computed(() => (
  isCloudflareFullstack.value
    ? preferredCloudflareDatabaseServiceId.value || preferredServerDatabaseServiceId.value
    : preferredServerDatabaseServiceId.value
))
const fullstackModeLabel = computed(() => (
  isCloudflareFullstack.value ? 'Cloudflare 全栈' : '服务器全栈'
))

function databaseServiceIdForMode(mode: CreateMode) {
  if (mode === 'cloudflare_fullstack') {
    return preferredCloudflareDatabaseServiceId.value || preferredServerDatabaseServiceId.value
  }
  return preferredServerDatabaseServiceId.value
}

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

function defaultCapabilities(mode: CreateMode): Record<string, boolean> {
  return {
    ai_gateway: true,
    usage_metering: true,
    billing: true,
    payment: mode !== 'gateway',
    api_management: true,
    product_user_management: true,
    agent_task: false,
    database: mode !== 'external_service' && mode !== 'gateway',
  }
}

function resetProductForm(mode: CreateMode = 'external_service') {
  productForm.value = {
    mode,
    name: '',
    slug: '',
    type: mode === 'gateway' ? 'router' : mode !== 'external_service' ? 'app' : 'api',
    description: '',
    database_service_id: databaseServiceIdForMode(mode),
    fullstack_platform: mode === 'cloudflare_fullstack' ? 'cloudflare' : 'server',
    external_service_type: 'dify',
    external_service_url: '',
    external_service_api_key: '',
    github_repository_url: '',
    enabled_capabilities: defaultCapabilities(mode),
  }
}

function openCreateProductDialog(mode: CreateMode = 'external_service') {
  resetProductForm(mode)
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
    productForm.value.database_service_id = preferredDatabaseServiceId.value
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
  const name = productForm.value.name.trim()
  const slug = productForm.value.slug.trim() || slugify(name)
  if (!name || !slug) {
    setFeedback('error', t('products.feedback.nameAndSlugRequired'))
    return
  }
  const serviceUrl = productForm.value.external_service_url.trim()
  if (productForm.value.mode === 'external_service' && !serviceUrl) {
    setFeedback('error', '请填写外部服务 URL')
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
      source: isGatewayMode.value ? 'gateway' : isFullstackMode.value ? 'fullstack_app' : productForm.value.mode,
      fullstack_platform: isFullstackMode.value ? productForm.value.fullstack_platform : undefined,
      database_service_id: isGatewayMode.value ? undefined : productForm.value.database_service_id || undefined,
      enabled_capabilities: productForm.value.enabled_capabilities,
      external_service: productForm.value.mode === 'external_service'
        ? {
            service_type: productForm.value.external_service_type,
            url: serviceUrl,
            api_key: productForm.value.external_service_api_key.trim(),
          }
        : undefined,
      github_repository_url: isFullstackMode.value
        ? productForm.value.github_repository_url.trim()
        : undefined,
    })
    productForm.value.name = ''
    productForm.value.slug = ''
    productForm.value.description = ''
    productForm.value.external_service_url = ''
    productForm.value.external_service_api_key = ''
    productForm.value.github_repository_url = ''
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
        <Button :disabled="!selectedWorkspaceId" @click="openCreateProductDialog('external_service')">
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

    <section class="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
      <Card class="cursor-pointer transition hover:border-slate-300 hover:shadow-sm" @click="handleBuiltinAction({ slug: 'tokenrouter', status: 'not_installed' } as WorkspaceProduct)">
        <CardHeader>
          <CardTitle class="flex items-center gap-2 text-base">
            <ShieldCheck class="size-4 text-slate-600" />
            TokenRouter
          </CardTitle>
        </CardHeader>
        <CardContent class="space-y-3 text-sm text-slate-600">
          <p>内置模型网关，工作空间自带，进入后直接配置模型、套餐、价格和 API Key。</p>
          <Button size="sm" :disabled="!selectedWorkspaceId || builtinAction === 'tokenrouter'">
            <LoaderCircle v-if="builtinAction === 'tokenrouter'" class="size-4 animate-spin" />
            <ShieldCheck v-else class="size-4" />
            直接使用
          </Button>
        </CardContent>
      </Card>
      <Card class="cursor-pointer transition hover:border-slate-300 hover:shadow-sm" @click="openCreateProductDialog('gateway')">
        <CardHeader>
          <CardTitle class="flex items-center gap-2 text-base">
            <PackagePlus class="size-4 text-slate-600" />
            新建网关产品
          </CardTitle>
        </CardHeader>
        <CardContent class="space-y-3 text-sm text-slate-600">
          <p>创建独立 AI 网关产品，默认带模型调用、API Key、登录域名和请求记录，套餐支付可按产品开启。</p>
          <Button size="sm" variant="outline" :disabled="!selectedWorkspaceId">
            <PackagePlus class="size-4" />
            创建
          </Button>
        </CardContent>
      </Card>
      <Card class="cursor-pointer transition hover:border-slate-300 hover:shadow-sm" @click="openCreateProductDialog('external_service')">
        <CardHeader>
          <CardTitle class="flex items-center gap-2 text-base">
            <PlugZap class="size-4 text-slate-600" />
            接入外部服务
          </CardTitle>
        </CardHeader>
        <CardContent class="space-y-3 text-sm text-slate-600">
          <p>填写 Dify、n8n、外部 API 或智能体的 URL 和密钥，自动包装成带用户、支付和统计的 SaaS。</p>
          <Button size="sm" variant="outline" :disabled="!selectedWorkspaceId">
            <PackagePlus class="size-4" />
            创建
          </Button>
        </CardContent>
      </Card>
      <Card class="cursor-pointer transition hover:border-slate-300 hover:shadow-sm" @click="openCreateProductDialog('cloudflare_fullstack')">
        <CardHeader>
          <CardTitle class="flex items-center gap-2 text-base">
            <Cloud class="size-4 text-slate-600" />
            Cloudflare 全栈
          </CardTitle>
        </CardHeader>
        <CardContent class="space-y-3 text-sm text-slate-600">
          <p>Worker 或 Pages 一体化部署，自动准备 D1 和 R2。</p>
          <Button size="sm" variant="outline" :disabled="!selectedWorkspaceId">
            <PackagePlus class="size-4" />
            创建
          </Button>
        </CardContent>
      </Card>
      <Card class="cursor-pointer transition hover:border-slate-300 hover:shadow-sm" @click="openCreateProductDialog('server_fullstack')">
        <CardHeader>
          <CardTitle class="flex items-center gap-2 text-base">
            <Server class="size-4 text-slate-600" />
            服务器全栈
          </CardTitle>
        </CardHeader>
        <CardContent class="space-y-3 text-sm text-slate-600">
          <p>前后端分离部署，开发包只包含说明文档和环境变量。</p>
          <Button size="sm" variant="outline" :disabled="!selectedWorkspaceId">
            <PackagePlus class="size-4" />
            创建
          </Button>
        </CardContent>
      </Card>
    </section>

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
                      进入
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
          <DialogTitle>{{ isGatewayMode ? '新建网关产品' : isFullstackMode ? `创建${fullstackModeLabel}` : '接入外部服务' }}</DialogTitle>
          <DialogDescription>
            {{ isGatewayMode ? '填写名称和标识后创建独立 AI 网关产品，后续可继续配置模型、套餐支付、登录和域名。' : isFullstackMode ? '填写产品信息后创建文档和环境配置包。' : '填写外部服务的 URL 和密钥，SoloAPI 自动包装成 SaaS 产品。' }}
          </DialogDescription>
        </DialogHeader>
        <div class="grid gap-4 md:grid-cols-2">
          <div class="grid gap-2">
            <Label>{{ t('products.fields.name') }}</Label>
            <Input v-model="productForm.name" :placeholder="isGatewayMode ? '例如 网关中文站' : isFullstackMode ? '例如 SoloPPT' : '例如 PPT 生成助手'" />
          </div>
          <div class="grid gap-2">
            <Label>{{ t('products.fields.slug') }}</Label>
            <Input v-model="productForm.slug" :placeholder="isGatewayMode ? 'gateway-cn' : 'soloppt'" />
          </div>
          <div v-if="isExternalServiceMode" class="grid gap-2">
            <Label>服务类型</Label>
            <select v-model="productForm.external_service_type" class="h-9 rounded-md border border-slate-200 bg-white px-3 text-sm">
              <option value="dify">Dify</option>
              <option value="n8n">n8n</option>
              <option value="custom_api">Custom API</option>
              <option value="agent">外部智能体</option>
            </select>
          </div>
          <div v-if="isExternalServiceMode" class="grid gap-2">
            <Label>外部服务 URL</Label>
            <Input v-model="productForm.external_service_url" placeholder="https://api.example.com/workflow/run" />
          </div>
          <div v-if="isExternalServiceMode" class="grid gap-2 md:col-span-2">
            <Label>API Key / 密钥</Label>
            <Input v-model="productForm.external_service_api_key" placeholder="可留空，后续在任务设置中补充" />
          </div>
          <div v-if="isFullstackMode" class="grid gap-2 md:col-span-2">
            <Label>GitHub 仓库</Label>
            <Input v-model="productForm.github_repository_url" placeholder="可留空，系统会生成示例仓库地址" />
          </div>
          <div v-if="isFullstackMode" class="grid gap-2 md:col-span-2">
            <Label>数据库服务</Label>
            <select v-model="productForm.database_service_id" class="h-9 rounded-md border border-slate-200 bg-white px-3 text-sm">
              <option value="">{{ isCloudflareFullstack ? '自动选择 Cloudflare D1' : '自动选择默认数据库' }}</option>
              <option v-for="service in activeDatabaseServices" :key="service.id" :value="service.id">
                {{ service.name }} · {{ service.service_type === 'cloudflare_d1' ? 'Cloudflare D1' : service.service_type }} · {{ service.status }}
              </option>
            </select>
          </div>
          <div class="grid gap-2 md:col-span-2">
            <Label>{{ t('products.fields.description') }}</Label>
            <Textarea v-model="productForm.description" :placeholder="isGatewayMode ? '例如 面向中文用户的 AI 模型网关' : isFullstackMode ? '这个 App 的核心功能和开发目标' : '这个外部服务包装成 SaaS 后的用途'" />
          </div>
        </div>
        <DialogFooter>
          <Button variant="secondary" @click="createDialogOpen = false">{{ t('common.cancel') }}</Button>
          <Button :disabled="saving" @click="handleCreateProduct">
            <LoaderCircle v-if="saving" class="size-4 animate-spin" />
            <PackagePlus v-else class="size-4" />
            {{ isGatewayMode ? '创建网关产品' : isFullstackMode ? '创建并准备环境' : '创建 SaaS 产品' }}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  </div>
</template>
