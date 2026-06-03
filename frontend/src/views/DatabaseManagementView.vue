<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import { AlertTriangle, CheckCircle2, Database, LoaderCircle, RefreshCw, Server, ShieldCheck } from 'lucide-vue-next'
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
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
import {
  checkDatabaseService,
  createDatabaseBackup,
  createDatabaseService,
  createProductDatabase,
  deleteDatabaseService,
  disableDatabaseService,
  listDatabaseBackups,
  listDatabaseServices,
  listProductDatabases,
  listWorkspaceProducts,
  listWorkspaces,
  refreshProductDatabaseSchema,
  retryProductDatabase,
  setDefaultDatabaseService,
  type DatabaseBackup,
  type DatabaseService,
  type ProductDatabase,
  type WorkspaceProductRef,
  type WorkspaceRef,
} from '@/lib/database-api'
import { listDeploymentIntegrations, type DeploymentIntegration } from '@/lib/deployment-api'
import { cn } from '@/lib/utils'

type Tab = 'services' | 'products' | 'backups'

const adminBaseUrl = useStorage('soloapi.admin.base-url', '')
const adminToken = useStorage('soloapi.admin.token', '')
const { t } = useI18n()
const connection = computed(() => ({ baseUrl: adminBaseUrl.value.trim(), token: adminToken.value.trim() }))

const activeTab = ref<Tab>('services')
const loading = ref(false)
const saving = ref(false)
const actionId = ref('')
const feedback = ref<{ type: 'success' | 'error'; message: string } | null>(null)
const workspaces = ref<WorkspaceRef[]>([])
const selectedWorkspaceId = ref('')
const integrations = ref<DeploymentIntegration[]>([])
const services = ref<DatabaseService[]>([])
const products = ref<WorkspaceProductRef[]>([])
const productDatabases = ref<ProductDatabase[]>([])
const backups = ref<DatabaseBackup[]>([])

const serviceForm = ref({
  name: 'PostgreSQL Docker',
  service_type: 'postgresql',
  source_type: 'ssh_docker',
  provisioning_mode: 'isolated_container',
  integration_id: '',
  host: '',
  port: '5432',
  docker_config: '{\n  "image": "postgres:16",\n  "host_port": "5432"\n}',
  connection_config: '{\n  "connection_string": ""\n}',
  is_default: true,
})

const productDbForm = ref({
  workspace_product_id: '',
  database_service_id: '',
  name: '',
  display_name: '',
})

const tabs: Array<{ id: Tab; labelKey: string; icon: typeof Database }> = [
  { id: 'services', labelKey: 'platformOps.databases.tabs.services', icon: Server },
  { id: 'products', labelKey: 'platformOps.databases.tabs.products', icon: Database },
  { id: 'backups', labelKey: 'platformOps.databases.tabs.backups', icon: ShieldCheck },
]

const cloudflareIntegrations = computed(() => integrations.value.filter((item) => item.provider === 'cloudflare'))
const sshIntegrations = computed(() => integrations.value.filter((item) => item.provider === 'ssh'))
const activeServices = computed(() => services.value.filter((item) => item.status !== 'disabled'))
const isCloudflareService = computed(() => serviceForm.value.service_type === 'cloudflare_d1')
const isExternalService = computed(() => serviceForm.value.source_type === 'external')
const selectedSshIntegration = computed(() => sshIntegrations.value.find((item) => item.id === serviceForm.value.integration_id) || null)

function integrationConfigString(integration: DeploymentIntegration | null, key: string): string {
  const value = integration?.public_config?.[key]
  return typeof value === 'string' || typeof value === 'number' ? String(value) : ''
}

function formatDockerConfig(config: Record<string, unknown>): string {
  return JSON.stringify(config, null, 2)
}

function currentDockerConfig(): Record<string, unknown> {
  try {
    return parseJsonObject(serviceForm.value.docker_config)
  } catch {
    return {}
  }
}

function applyPostgresEndpointDefaults() {
  if (isCloudflareService.value || isExternalService.value) return
  if (serviceForm.value.source_type === 'ssh_docker') {
    serviceForm.value.host = integrationConfigString(selectedSshIntegration.value, 'host')
  }
  serviceForm.value.port = serviceForm.value.port || '5432'
  const config = currentDockerConfig()
  config.image = config.image || 'postgres:16'
  if (serviceForm.value.port) config.host_port = String(serviceForm.value.port)
  serviceForm.value.docker_config = formatDockerConfig(config)
}

function applyCloudflareDefaults() {
  serviceForm.value.service_type = 'cloudflare_d1'
  serviceForm.value.source_type = 'cloudflare'
  serviceForm.value.provisioning_mode = 'cloudflare_d1'
  serviceForm.value.name = 'Cloudflare D1'
  serviceForm.value.host = ''
  serviceForm.value.port = ''
  serviceForm.value.docker_config = ''
}

function applyPostgresDefaults() {
  serviceForm.value.service_type = 'postgresql'
  if (serviceForm.value.source_type === 'cloudflare') serviceForm.value.source_type = 'ssh_docker'
  if (serviceForm.value.provisioning_mode === 'cloudflare_d1') {
    serviceForm.value.provisioning_mode = 'isolated_container'
  }
  if (!serviceForm.value.docker_config.trim()) {
    serviceForm.value.docker_config = '{\n  "image": "postgres:16"\n}'
  }
  applyPostgresEndpointDefaults()
}

function setFeedback(type: 'success' | 'error', message: string) {
  feedback.value = { type, message }
}

function formatTime(ts?: number | null) {
  if (!ts) return '-'
  return new Date(ts * 1000).toLocaleString()
}

function statusVariant(status: string): 'default' | 'destructive' | 'secondary' | 'outline' {
  if (status === 'available' || status === 'success') return 'default'
  if (status === 'failed' || status === 'error') return 'destructive'
  if (status === 'disabled' || status === 'archived') return 'secondary'
  return 'outline'
}

function parseJsonObject(text: string): Record<string, unknown> {
  const trimmed = text.trim()
  if (!trimmed) return {}
  const parsed = JSON.parse(trimmed)
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('Docker 配置必须是 JSON 对象')
  return parsed as Record<string, unknown>
}

async function loadAll() {
  loading.value = true
  feedback.value = null
  try {
    const [workspaceList, integrationList] = await Promise.all([
      listWorkspaces(connection.value),
      listDeploymentIntegrations(connection.value),
    ])
    workspaces.value = workspaceList
    integrations.value = integrationList
    if (!selectedWorkspaceId.value && workspaceList.length) selectedWorkspaceId.value = workspaceList[0].id
    await loadWorkspaceData()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    loading.value = false
  }
}

async function loadWorkspaceData() {
  if (!selectedWorkspaceId.value) return
  const workspaceId = selectedWorkspaceId.value
  const [serviceList, productList, dbList, backupList] = await Promise.all([
    listDatabaseServices(connection.value, workspaceId),
    listWorkspaceProducts(connection.value, workspaceId),
    listProductDatabases(connection.value, workspaceId),
    listDatabaseBackups(connection.value, workspaceId),
  ])
  services.value = serviceList
  products.value = productList
  productDatabases.value = dbList
  backups.value = backupList
  if (!productDbForm.value.workspace_product_id && productList.length) productDbForm.value.workspace_product_id = productList[0].id
  if (!productDbForm.value.database_service_id && serviceList.length) {
    productDbForm.value.database_service_id = serviceList.find((item) => item.is_default)?.id || serviceList[0].id
  }
}

watch(selectedWorkspaceId, async () => {
  feedback.value = null
  await loadWorkspaceData()
})

watch(() => serviceForm.value.service_type, (value) => {
  if (value === 'cloudflare_d1') {
    applyCloudflareDefaults()
  } else {
    applyPostgresDefaults()
  }
})

watch(() => serviceForm.value.source_type, (value) => {
  if (value === 'cloudflare') {
    applyCloudflareDefaults()
  } else if (value === 'external') {
    serviceForm.value.service_type = 'postgresql'
    serviceForm.value.provisioning_mode = 'placeholder'
    serviceForm.value.integration_id = ''
    serviceForm.value.docker_config = ''
  } else if (serviceForm.value.service_type === 'cloudflare_d1') {
    applyPostgresDefaults()
  } else {
    applyPostgresEndpointDefaults()
  }
})

watch(() => serviceForm.value.provisioning_mode, (value) => {
  if (value === 'cloudflare_d1') {
    applyCloudflareDefaults()
  } else if (serviceForm.value.service_type === 'cloudflare_d1') {
    applyPostgresDefaults()
  }
})

watch(() => serviceForm.value.integration_id, () => {
  if (serviceForm.value.source_type === 'ssh_docker') applyPostgresEndpointDefaults()
})

async function handleCreateService() {
  if (!selectedWorkspaceId.value) {
    setFeedback('error', '请先选择工作空间；如果列表为空，请刷新页面后重试')
    return
  }
  saving.value = true
  feedback.value = null
  try {
    const cloudflareService = serviceForm.value.service_type === 'cloudflare_d1'
    const externalService = serviceForm.value.source_type === 'external'
    if (!cloudflareService && !externalService && !serviceForm.value.integration_id) {
      setFeedback('error', '请选择 SSH 连接器；如需使用本机，请先在运维部署里添加本机 SSH')
      return
    }
    const dockerConfig = cloudflareService || externalService ? {} : parseJsonObject(serviceForm.value.docker_config)
    const connectionConfig = externalService ? parseJsonObject(serviceForm.value.connection_config) : {}
    if (!cloudflareService && !externalService) {
      dockerConfig.image = dockerConfig.image || 'postgres:16'
      if (serviceForm.value.port) dockerConfig.host_port = String(serviceForm.value.port)
    }
    await createDatabaseService(connection.value, selectedWorkspaceId.value, {
      name: serviceForm.value.name,
      service_type: serviceForm.value.service_type,
      source_type: cloudflareService ? 'cloudflare' : serviceForm.value.source_type,
      provisioning_mode: cloudflareService ? 'cloudflare_d1' : externalService ? 'placeholder' : serviceForm.value.provisioning_mode,
      integration_id: externalService ? null : serviceForm.value.integration_id || null,
      host: cloudflareService ? '' : serviceForm.value.host,
      port: cloudflareService || !serviceForm.value.port ? null : Number(serviceForm.value.port),
      docker_config: dockerConfig,
      connection_config: connectionConfig,
      is_default: serviceForm.value.is_default,
    })
    setFeedback('success', '数据库服务已创建并完成检测')
    await loadWorkspaceData()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    saving.value = false
  }
}

async function runServiceAction(id: string, action: () => Promise<unknown>, message: string) {
  actionId.value = id
  feedback.value = null
  try {
    await action()
    setFeedback('success', message)
    await loadWorkspaceData()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    actionId.value = ''
  }
}

async function handleDeleteService(service: DatabaseService) {
  if (service.product_database_count > 0) {
    setFeedback('error', '该服务已被产品数据库使用，只能禁用，不能删除')
    return
  }
  if (!window.confirm(`删除数据库服务「${service.name}」？只会删除服务记录，不会删除真实数据库资源。`)) return
  await runServiceAction(
    service.id,
    () => deleteDatabaseService(connection.value, selectedWorkspaceId.value, service.id),
    '服务记录已删除',
  )
}

async function handleCreateProductDatabase() {
  if (!selectedWorkspaceId.value || !productDbForm.value.workspace_product_id || !productDbForm.value.database_service_id) {
    setFeedback('error', '请选择产品和数据库服务')
    return
  }
  saving.value = true
  feedback.value = null
  try {
    const created = await createProductDatabase(connection.value, selectedWorkspaceId.value, productDbForm.value.workspace_product_id, {
      database_service_id: productDbForm.value.database_service_id,
      name: productDbForm.value.name || null,
      display_name: productDbForm.value.display_name,
    })
    setFeedback(created.status === 'failed' ? 'error' : 'success', created.status === 'failed' ? created.provisioning_error : '产品数据库已创建')
    productDbForm.value.name = ''
    productDbForm.value.display_name = ''
    await loadWorkspaceData()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    saving.value = false
  }
}

onMounted(loadAll)
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
      <div>
        <h1 class="text-2xl font-semibold tracking-normal text-slate-900">{{ t('layout.nav.databases') }}</h1>
        <p class="mt-1 text-sm text-slate-500">{{ t('platformOps.databases.description') }}</p>
      </div>
      <div class="flex items-center gap-2">
        <select v-model="selectedWorkspaceId" class="h-9 rounded-md border border-slate-200 bg-white px-3 text-sm">
          <option v-for="workspace in workspaces" :key="workspace.id" :value="workspace.id">{{ workspace.name }}</option>
        </select>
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
      <CheckCircle2 v-if="feedback.type === 'success'" class="mt-0.5 size-4 shrink-0" />
      <AlertTriangle v-else class="mt-0.5 size-4 shrink-0" />
      <span>{{ feedback.message }}</span>
    </div>

    <div class="inline-flex rounded-md border border-slate-200 bg-white p-1">
      <button
        v-for="tab in tabs"
        :key="tab.id"
        :class="cn(
          'flex h-8 items-center gap-2 rounded px-3 text-sm text-slate-500',
          activeTab === tab.id && 'bg-slate-100 text-slate-900'
        )"
        @click="activeTab = tab.id"
      >
        <component :is="tab.icon" class="size-4" />
        {{ t(tab.labelKey) }}
      </button>
    </div>

    <section v-if="activeTab === 'services'" class="grid gap-5 xl:grid-cols-[420px_minmax(0,1fr)]">
      <Card>
        <CardHeader><CardTitle class="text-base">添加数据库服务</CardTitle></CardHeader>
        <CardContent class="space-y-4">
          <div class="grid gap-4 sm:grid-cols-2">
            <div class="space-y-1.5">
              <Label>服务名称</Label>
              <Input v-model="serviceForm.name" />
            </div>
            <div class="space-y-1.5">
              <Label>数据库类型</Label>
              <select v-model="serviceForm.service_type" class="h-9 w-full rounded-md border border-slate-200 bg-white px-3 text-sm">
                <option value="postgresql">PostgreSQL</option>
                <option value="cloudflare_d1">Cloudflare D1</option>
              </select>
            </div>
          </div>
          <div class="grid gap-4 sm:grid-cols-2">
            <div class="space-y-1.5">
              <Label>来源</Label>
              <select v-model="serviceForm.source_type" :disabled="isCloudflareService" class="h-9 w-full rounded-md border border-slate-200 bg-white px-3 text-sm disabled:bg-slate-50 disabled:text-slate-500">
                <option v-if="!isCloudflareService" value="ssh_docker">SSH Docker PostgreSQL</option>
                <option v-if="!isCloudflareService" value="external">外部连接</option>
                <option value="cloudflare">Cloudflare</option>
              </select>
            </div>
            <div class="space-y-1.5">
              <Label>创建模式</Label>
              <select v-model="serviceForm.provisioning_mode" :disabled="isCloudflareService || isExternalService" class="h-9 w-full rounded-md border border-slate-200 bg-white px-3 text-sm disabled:bg-slate-50 disabled:text-slate-500">
                <option v-if="!isCloudflareService && !isExternalService" value="isolated_container">每产品独立容器</option>
                <option v-if="!isCloudflareService && !isExternalService" value="shared_container_database">共享容器建库</option>
                <option v-if="isExternalService" value="placeholder">只记录连接</option>
                <option value="cloudflare_d1">Cloudflare D1</option>
              </select>
            </div>
          </div>
          <div v-if="!isCloudflareService && serviceForm.source_type === 'ssh_docker'" class="space-y-1.5">
            <Label>SSH 连接器</Label>
            <select v-model="serviceForm.integration_id" class="h-9 w-full rounded-md border border-slate-200 bg-white px-3 text-sm">
              <option value="">选择 SSH 连接器</option>
              <option v-for="item in sshIntegrations" :key="item.id" :value="item.id">{{ item.name }}</option>
            </select>
          </div>
          <div v-if="isCloudflareService" class="space-y-1.5">
            <Label>Cloudflare 连接器</Label>
            <select v-model="serviceForm.integration_id" class="h-9 w-full rounded-md border border-slate-200 bg-white px-3 text-sm">
              <option value="">选择 Cloudflare 连接器</option>
              <option v-for="item in cloudflareIntegrations" :key="item.id" :value="item.id">{{ item.name }}</option>
            </select>
          </div>
          <div v-if="!isCloudflareService" class="grid gap-4 sm:grid-cols-2">
            <div class="space-y-1.5">
              <Label>Host</Label>
              <Input v-model="serviceForm.host" placeholder="可选，对外连接地址" />
            </div>
            <div class="space-y-1.5">
              <Label>Port</Label>
              <Input v-model="serviceForm.port" placeholder="可选" />
            </div>
          </div>
          <div v-if="!isCloudflareService && !isExternalService" class="space-y-1.5">
            <Label>Docker 配置 JSON</Label>
            <Textarea v-model="serviceForm.docker_config" class="min-h-28 font-mono text-xs" />
          </div>
          <div v-if="isExternalService" class="space-y-1.5">
            <Label>连接配置 JSON</Label>
            <Textarea v-model="serviceForm.connection_config" class="min-h-28 font-mono text-xs" placeholder="{&quot;connection_string&quot;:&quot;postgres://...&quot;}" />
            <p class="text-xs text-slate-500">外部连接只记录 masked 预览，不创建、不删除远端数据库。</p>
          </div>
          <label class="flex items-center gap-2 text-sm">
            <input v-model="serviceForm.is_default" type="checkbox" />
            设为默认数据库服务
          </label>
          <Button class="w-full" :disabled="saving" @click="handleCreateService">
            <LoaderCircle v-if="saving" class="size-4 animate-spin" />
            <Database v-else class="size-4" />
            创建服务
          </Button>
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle class="text-base">数据库服务</CardTitle></CardHeader>
        <CardContent>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>名称</TableHead>
                <TableHead>类型</TableHead>
                <TableHead>来源/模式</TableHead>
                <TableHead>状态</TableHead>
                <TableHead>默认</TableHead>
                <TableHead>数据库</TableHead>
                <TableHead class="text-right">操作</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              <TableRow v-for="service in services" :key="service.id">
                <TableCell class="font-medium">{{ service.name }}</TableCell>
                <TableCell>{{ service.service_type }}</TableCell>
                <TableCell>
                  <div>{{ service.source_type }} / {{ service.provisioning_mode }}</div>
                  <div v-if="service.host || service.port" class="text-xs text-slate-500">
                    {{ service.host || '-' }}:{{ service.port || '-' }}
                  </div>
                </TableCell>
                <TableCell>
                  <Badge :variant="statusVariant(service.status)">{{ service.status }}</Badge>
                  <div v-if="service.last_error" class="mt-1 max-w-[240px] truncate text-xs text-red-600" :title="service.last_error">{{ service.last_error }}</div>
                </TableCell>
                <TableCell>{{ service.is_default ? '是' : '-' }}</TableCell>
                <TableCell>{{ service.product_database_count }}</TableCell>
                <TableCell>
                  <div class="flex justify-end gap-1">
                    <Button variant="ghost" size="sm" :disabled="actionId === service.id" @click="runServiceAction(service.id, () => checkDatabaseService(connection, selectedWorkspaceId, service.id), '检测完成')">检测</Button>
                    <Button variant="ghost" size="sm" :disabled="service.is_default" @click="runServiceAction(service.id, () => setDefaultDatabaseService(connection, selectedWorkspaceId, service.id), '默认服务已更新')">默认</Button>
                    <Button variant="ghost" size="sm" :disabled="service.status === 'disabled'" @click="runServiceAction(service.id, () => disableDatabaseService(connection, selectedWorkspaceId, service.id), '服务已禁用')">禁用</Button>
                    <Button variant="ghost" size="sm" class="text-red-600 hover:text-red-700" :disabled="actionId === service.id || service.product_database_count > 0" @click="handleDeleteService(service)">删除</Button>
                  </div>
                </TableCell>
              </TableRow>
              <TableRow v-if="!services.length">
                <TableCell colspan="7" class="h-20 text-center text-slate-500">暂无数据库服务</TableCell>
              </TableRow>
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </section>

    <section v-if="activeTab === 'products'" class="space-y-5">
      <Card>
        <CardHeader><CardTitle class="text-base">创建产品数据库</CardTitle></CardHeader>
        <CardContent class="grid gap-4 lg:grid-cols-[1fr_1fr_1fr_1fr_auto] lg:items-end">
          <div class="space-y-1.5">
            <Label>产品</Label>
            <select v-model="productDbForm.workspace_product_id" class="h-9 w-full rounded-md border border-slate-200 bg-white px-3 text-sm">
              <option v-for="product in products" :key="product.id" :value="product.id">{{ product.name }}</option>
            </select>
          </div>
          <div class="space-y-1.5">
            <Label>数据库服务</Label>
            <select v-model="productDbForm.database_service_id" class="h-9 w-full rounded-md border border-slate-200 bg-white px-3 text-sm">
              <option v-for="service in activeServices" :key="service.id" :value="service.id">{{ service.name }}</option>
            </select>
          </div>
          <div class="space-y-1.5">
            <Label>数据库名</Label>
            <Input v-model="productDbForm.name" placeholder="留空自动生成" />
          </div>
          <div class="space-y-1.5">
            <Label>显示名</Label>
            <Input v-model="productDbForm.display_name" placeholder="可选" />
          </div>
          <Button :disabled="saving" @click="handleCreateProductDatabase">
            <LoaderCircle v-if="saving" class="size-4 animate-spin" />
            创建
          </Button>
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle class="text-base">产品数据库</CardTitle></CardHeader>
        <CardContent>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>产品</TableHead>
                <TableHead>数据库</TableHead>
                <TableHead>服务</TableHead>
                <TableHead>容器 / 外部 ID</TableHead>
                <TableHead>表数</TableHead>
                <TableHead>状态</TableHead>
                <TableHead class="text-right">操作</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              <TableRow v-for="item in productDatabases" :key="item.id">
                <TableCell>{{ item.workspace_product?.name || '-' }}</TableCell>
                <TableCell>
                  <div class="font-medium">{{ item.name }}</div>
                  <div class="text-xs text-slate-500">{{ item.display_name }}</div>
                </TableCell>
                <TableCell>{{ item.database_service?.name || '-' }}</TableCell>
                <TableCell class="max-w-[240px] truncate font-mono text-xs" :title="item.container_name || item.external_database_id">
                  {{ item.container_name || item.external_database_id || '-' }}
                </TableCell>
                <TableCell>{{ item.table_count }}</TableCell>
                <TableCell>
                  <Badge :variant="statusVariant(item.status)">{{ item.status }}</Badge>
                  <div v-if="item.provisioning_error" class="mt-1 max-w-[260px] truncate text-xs text-red-600" :title="item.provisioning_error">
                    {{ item.provisioning_error }}
                  </div>
                </TableCell>
                <TableCell>
                  <div class="flex justify-end gap-1">
                    <Button v-if="item.status === 'failed'" variant="ghost" size="sm" @click="runServiceAction(item.id, () => retryProductDatabase(connection, selectedWorkspaceId, item.id), '重试完成')">重试</Button>
                    <Button variant="ghost" size="sm" @click="runServiceAction(item.id, () => refreshProductDatabaseSchema(connection, selectedWorkspaceId, item.id), '结构已刷新')">刷新结构</Button>
                    <Button variant="ghost" size="sm" @click="runServiceAction(item.id, () => createDatabaseBackup(connection, selectedWorkspaceId, item.id), '备份记录已创建')">备份记录</Button>
                  </div>
                </TableCell>
              </TableRow>
              <TableRow v-if="!productDatabases.length">
                <TableCell colspan="7" class="h-20 text-center text-slate-500">暂无产品数据库</TableCell>
              </TableRow>
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </section>

    <section v-if="activeTab === 'backups'">
      <Card>
        <CardHeader><CardTitle class="text-base">备份记录</CardTitle></CardHeader>
        <CardContent>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>产品</TableHead>
                <TableHead>数据库</TableHead>
                <TableHead>类型</TableHead>
                <TableHead>存储</TableHead>
                <TableHead>状态</TableHead>
                <TableHead>创建时间</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              <TableRow v-for="backup in backups" :key="backup.id">
                <TableCell>{{ backup.product_database.workspace_product?.name || '-' }}</TableCell>
                <TableCell>{{ backup.product_database.name }}</TableCell>
                <TableCell>{{ backup.backup_type }}</TableCell>
                <TableCell>{{ backup.storage_type }}</TableCell>
                <TableCell>
                  <Badge :variant="statusVariant(backup.status)">{{ backup.status }}</Badge>
                </TableCell>
                <TableCell>{{ formatTime(backup.created_at) }}</TableCell>
              </TableRow>
              <TableRow v-if="!backups.length">
                <TableCell colspan="6" class="h-20 text-center text-slate-500">暂无备份记录</TableCell>
              </TableRow>
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </section>
  </div>
</template>
