<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import { AlertTriangle, ArrowLeft, CheckCircle2, Link2, LoaderCircle, RefreshCw, Save, Trash2 } from 'lucide-vue-next'
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'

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
import { retryProductDatabase } from '@/lib/database-api'
import { listDeploymentIntegrations, type DeploymentIntegration } from '@/lib/deployment-api'
import {
  createProductDeploymentBinding,
  deleteProductDeploymentBinding,
  getProduct,
  getProductResources,
  updateProduct,
  updateProductCapabilities,
  type BindingStatus,
  type DeploymentComponentType,
  type DeploymentEnvironment,
  type ProductResources,
  type ProductStatus,
  type ProductType,
  type WorkspaceProduct,
} from '@/lib/product-api'
import { cn } from '@/lib/utils'

type Tab = 'overview' | 'settings' | 'resources' | 'capabilities'

const adminBaseUrl = useStorage('soloapi.admin.base-url', '')
const adminToken = useStorage('soloapi.admin.token', '')
const connection = computed(() => ({ baseUrl: adminBaseUrl.value.trim(), token: adminToken.value.trim() }))
const route = useRoute()
const router = useRouter()
const { t } = useI18n()

const workspaceId = computed(() => String(route.query.workspace_id || ''))
const productId = computed(() => String(route.params.id || ''))
const activeTab = ref<Tab>('overview')
const product = ref<WorkspaceProduct | null>(null)
const resources = ref<ProductResources | null>(null)
const integrations = ref<DeploymentIntegration[]>([])
const loading = ref(false)
const saving = ref(false)
const actionId = ref('')
const feedback = ref<{ type: 'success' | 'error'; message: string } | null>(null)

const settingsForm = ref({
  name: '',
  slug: '',
  type: 'app' as ProductType,
  status: 'draft' as ProductStatus,
  description: '',
})

const capabilityForm = ref<Record<string, boolean>>({})

const bindingForm = ref({
  deployment_integration_id: '',
  environment: 'production' as DeploymentEnvironment,
  component_type: 'backend' as DeploymentComponentType,
  name: '',
  url: '',
  status: 'unknown' as BindingStatus,
  notes: '',
})

const tabs: Array<{ id: Tab; labelKey: string }> = [
  { id: 'overview', labelKey: 'products.detail.tabs.overview' },
  { id: 'settings', labelKey: 'products.detail.tabs.settings' },
  { id: 'resources', labelKey: 'products.detail.tabs.resources' },
  { id: 'capabilities', labelKey: 'products.detail.tabs.capabilities' },
]
const productTypes: ProductType[] = ['app', 'api', 'router', 'agent', 'workflow']
const productStatuses: ProductStatus[] = ['draft', 'active', 'suspended', 'archived']
const environments: DeploymentEnvironment[] = ['dev', 'staging', 'production']
const componentTypes: DeploymentComponentType[] = ['frontend', 'backend', 'worker', 'storage', 'domain', 'other']
const bindingStatuses: BindingStatus[] = ['unknown', 'healthy', 'error', 'disabled']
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

function setFeedback(type: 'success' | 'error', message: string) {
  feedback.value = { type, message }
}

function statusVariant(status: string | undefined): 'default' | 'secondary' | 'destructive' | 'outline' {
  if (status === 'active' || status === 'available' || status === 'healthy') return 'default'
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

function syncForms() {
  if (!product.value) return
  settingsForm.value = {
    name: product.value.name,
    slug: product.value.slug,
    type: product.value.type,
    status: product.value.status,
    description: product.value.description,
  }
  capabilityForm.value = { ...product.value.enabled_capabilities }
}

async function loadAll() {
  if (!workspaceId.value || !productId.value) {
    setFeedback('error', t('products.feedback.missingWorkspace'))
    return
  }
  loading.value = true
  feedback.value = null
  try {
    const [productData, resourceData, integrationList] = await Promise.all([
      getProduct(connection.value, workspaceId.value, productId.value),
      getProductResources(connection.value, workspaceId.value, productId.value),
      listDeploymentIntegrations(connection.value),
    ])
    product.value = productData
    resources.value = resourceData
    integrations.value = integrationList
    if (!bindingForm.value.deployment_integration_id && integrationList.length) {
      bindingForm.value.deployment_integration_id = integrationList[0].id
    }
    syncForms()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    loading.value = false
  }
}

async function saveSettings() {
  if (!product.value) return
  saving.value = true
  feedback.value = null
  try {
    product.value = await updateProduct(connection.value, workspaceId.value, product.value.id, { ...settingsForm.value })
    syncForms()
    setFeedback('success', t('products.feedback.saved'))
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    saving.value = false
  }
}

async function saveCapabilities() {
  if (!product.value) return
  saving.value = true
  feedback.value = null
  try {
    product.value = await updateProductCapabilities(connection.value, workspaceId.value, product.value.id, capabilityForm.value)
    syncForms()
    setFeedback('success', t('products.feedback.capabilitiesSaved'))
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    saving.value = false
  }
}

async function retryDatabase() {
  if (!resources.value?.database) return
  actionId.value = resources.value.database.id
  feedback.value = null
  try {
    await retryProductDatabase(connection.value, workspaceId.value, resources.value.database.id)
    resources.value = await getProductResources(connection.value, workspaceId.value, productId.value)
    setFeedback('success', t('products.feedback.databaseRetried'))
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    actionId.value = ''
  }
}

async function addBinding() {
  if (!product.value || !bindingForm.value.deployment_integration_id) {
    setFeedback('error', t('products.feedback.selectDeploymentIntegration'))
    return
  }
  saving.value = true
  feedback.value = null
  try {
    await createProductDeploymentBinding(connection.value, workspaceId.value, product.value.id, { ...bindingForm.value })
    bindingForm.value.name = ''
    bindingForm.value.url = ''
    bindingForm.value.notes = ''
    resources.value = await getProductResources(connection.value, workspaceId.value, product.value.id)
    setFeedback('success', t('products.feedback.bindingCreated'))
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    saving.value = false
  }
}

async function removeBinding(bindingId: string) {
  if (!product.value) return
  actionId.value = bindingId
  feedback.value = null
  try {
    await deleteProductDeploymentBinding(connection.value, workspaceId.value, product.value.id, bindingId)
    resources.value = await getProductResources(connection.value, workspaceId.value, product.value.id)
    setFeedback('success', t('products.feedback.bindingDeleted'))
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    actionId.value = ''
  }
}

onMounted(loadAll)
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
      <div>
        <button class="mb-2 inline-flex items-center gap-1 text-sm text-slate-500 hover:text-slate-900" @click="router.push('/admin/products')">
          <ArrowLeft class="size-4" />
          {{ t('products.detail.back') }}
        </button>
        <div class="flex items-center gap-2">
          <h1 class="text-2xl font-semibold tracking-normal text-slate-900">{{ product?.name || t('products.detail.title') }}</h1>
          <Badge v-if="product" :variant="statusVariant(product.status)">{{ t(`products.status.${product.status}`) }}</Badge>
        </div>
        <p class="mt-1 text-sm text-slate-500">{{ product?.description || t('products.detail.description') }}</p>
      </div>
      <Button variant="outline" :disabled="loading" @click="loadAll">
        <LoaderCircle v-if="loading" class="size-4 animate-spin" />
        <RefreshCw v-else class="size-4" />
        {{ t('common.refresh') }}
      </Button>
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
        {{ t(tab.labelKey) }}
      </button>
    </div>

    <section v-if="activeTab === 'overview'" class="grid gap-4 md:grid-cols-4">
      <Card>
        <CardContent class="px-4 py-3">
          <div class="text-xs text-slate-500">{{ t('products.fields.database') }}</div>
          <div class="mt-2">
            <Badge :variant="statusVariant(resources?.database_status)">{{ t(`products.databaseStatus.${resources?.database_status || 'missing'}`) }}</Badge>
          </div>
        </CardContent>
      </Card>
      <Card>
        <CardContent class="px-4 py-3">
          <div class="text-xs text-slate-500">{{ t('products.fields.deployments') }}</div>
          <div class="mt-1 text-xl font-semibold text-slate-900">{{ resources?.deployment_binding_count || 0 }}</div>
        </CardContent>
      </Card>
      <Card>
        <CardContent class="px-4 py-3">
          <div class="text-xs text-slate-500">{{ t('products.fields.requests24h') }}</div>
          <div class="mt-1 text-xl font-semibold text-slate-900">{{ formatNumber(product?.usage_24h?.requests) }}</div>
        </CardContent>
      </Card>
      <Card>
        <CardContent class="px-4 py-3">
          <div class="text-xs text-slate-500">{{ t('products.fields.cost24h') }}</div>
          <div class="mt-1 text-xl font-semibold text-slate-900">{{ formatMoney(product?.usage_24h?.total_cost_usd) }}</div>
        </CardContent>
      </Card>
    </section>

    <section v-if="activeTab === 'settings'" class="max-w-3xl">
      <Card>
        <CardHeader><CardTitle class="text-base">{{ t('products.detail.tabs.settings') }}</CardTitle></CardHeader>
        <CardContent class="grid gap-4 md:grid-cols-2">
          <div class="grid gap-2">
            <Label>{{ t('products.fields.name') }}</Label>
            <Input v-model="settingsForm.name" />
          </div>
          <div class="grid gap-2">
            <Label>{{ t('products.fields.slug') }}</Label>
            <Input v-model="settingsForm.slug" />
          </div>
          <div class="grid gap-2">
            <Label>{{ t('products.fields.type') }}</Label>
            <select v-model="settingsForm.type" class="h-9 rounded-md border border-slate-200 bg-white px-3 text-sm">
              <option v-for="type in productTypes" :key="type" :value="type">{{ t(`products.types.${type}`) }}</option>
            </select>
          </div>
          <div class="grid gap-2">
            <Label>{{ t('common.status') }}</Label>
            <select v-model="settingsForm.status" class="h-9 rounded-md border border-slate-200 bg-white px-3 text-sm">
              <option v-for="status in productStatuses" :key="status" :value="status">{{ t(`products.status.${status}`) }}</option>
            </select>
          </div>
          <div class="grid gap-2 md:col-span-2">
            <Label>{{ t('products.fields.description') }}</Label>
            <Textarea v-model="settingsForm.description" />
          </div>
          <div class="md:col-span-2">
            <Button :disabled="saving" @click="saveSettings">
              <LoaderCircle v-if="saving" class="size-4 animate-spin" />
              <Save v-else class="size-4" />
              {{ t('common.saveChanges') }}
            </Button>
          </div>
        </CardContent>
      </Card>
    </section>

    <section v-if="activeTab === 'resources'" class="grid gap-5 xl:grid-cols-[420px_minmax(0,1fr)]">
      <div class="space-y-5">
        <Card>
          <CardHeader><CardTitle class="text-base">{{ t('products.resources.databaseTitle') }}</CardTitle></CardHeader>
          <CardContent class="space-y-3">
            <div v-if="resources?.database" class="space-y-2 text-sm">
              <div class="flex items-center justify-between">
                <span class="font-medium text-slate-900">{{ resources.database.name }}</span>
                <Badge :variant="statusVariant(resources.database.status)">{{ t(`products.databaseStatus.${resources.database.status}`) }}</Badge>
              </div>
              <div class="text-slate-500">{{ resources.database.database_service_name }}</div>
              <div class="text-slate-500">{{ t('products.fields.tables') }}: {{ resources.database.table_count }}</div>
              <div v-if="resources.database.provisioning_error" class="rounded border border-red-200 bg-red-50 px-3 py-2 text-red-700">
                {{ resources.database.provisioning_error }}
              </div>
              <Button v-if="resources.database.status === 'failed'" variant="outline" size="sm" :disabled="actionId === resources.database.id" @click="retryDatabase">
                <LoaderCircle v-if="actionId === resources.database.id" class="size-4 animate-spin" />
                <RefreshCw v-else class="size-4" />
                {{ t('products.resources.retryDatabase') }}
              </Button>
            </div>
            <div v-else class="text-sm text-slate-500">{{ t('products.resources.noDatabase') }}</div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader><CardTitle class="text-base">{{ t('products.resources.addBinding') }}</CardTitle></CardHeader>
          <CardContent class="space-y-3">
            <div class="grid gap-2">
              <Label>{{ t('products.fields.deploymentIntegration') }}</Label>
              <select v-model="bindingForm.deployment_integration_id" class="h-9 rounded-md border border-slate-200 bg-white px-3 text-sm">
                <option value="">{{ t('products.resources.selectIntegration') }}</option>
                <option v-for="integration in integrations" :key="integration.id" :value="integration.id">
                  {{ integration.name }} / {{ integration.provider }}
                </option>
              </select>
            </div>
            <div class="grid grid-cols-2 gap-3">
              <div class="grid gap-2">
                <Label>{{ t('products.fields.environment') }}</Label>
                <select v-model="bindingForm.environment" class="h-9 rounded-md border border-slate-200 bg-white px-3 text-sm">
                  <option v-for="env in environments" :key="env" :value="env">{{ t(`products.environments.${env}`) }}</option>
                </select>
              </div>
              <div class="grid gap-2">
                <Label>{{ t('products.fields.component') }}</Label>
                <select v-model="bindingForm.component_type" class="h-9 rounded-md border border-slate-200 bg-white px-3 text-sm">
                  <option v-for="type in componentTypes" :key="type" :value="type">{{ t(`products.components.${type}`) }}</option>
                </select>
              </div>
            </div>
            <Input v-model="bindingForm.name" :placeholder="t('products.resources.bindingNamePlaceholder')" />
            <Input v-model="bindingForm.url" placeholder="https://app.example.com" />
            <select v-model="bindingForm.status" class="h-9 w-full rounded-md border border-slate-200 bg-white px-3 text-sm">
              <option v-for="status in bindingStatuses" :key="status" :value="status">{{ t(`products.bindingStatus.${status}`) }}</option>
            </select>
            <Textarea v-model="bindingForm.notes" :placeholder="t('products.resources.notesPlaceholder')" />
            <Button class="w-full" :disabled="saving || !integrations.length" @click="addBinding">
              <Link2 class="size-4" />
              {{ t('products.resources.createBinding') }}
            </Button>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader><CardTitle class="text-base">{{ t('products.resources.bindingsTitle') }}</CardTitle></CardHeader>
        <CardContent>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{{ t('products.fields.name') }}</TableHead>
                <TableHead>{{ t('products.fields.environment') }}</TableHead>
                <TableHead>{{ t('products.fields.component') }}</TableHead>
                <TableHead>{{ t('products.fields.url') }}</TableHead>
                <TableHead>{{ t('common.status') }}</TableHead>
                <TableHead class="text-right">{{ t('common.actions') }}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              <TableRow v-for="binding in resources?.deployment_bindings || []" :key="binding.id">
                <TableCell>
                  <div class="font-medium text-slate-900">{{ binding.name }}</div>
                  <div class="text-xs text-slate-500">{{ binding.deployment_integration.name }}</div>
                </TableCell>
                <TableCell>{{ t(`products.environments.${binding.environment}`) }}</TableCell>
                <TableCell>{{ t(`products.components.${binding.component_type}`) }}</TableCell>
                <TableCell>
                  <a v-if="binding.url" :href="binding.url" target="_blank" class="text-slate-900 underline underline-offset-2">{{ binding.url }}</a>
                  <span v-else>-</span>
                </TableCell>
                <TableCell>
                  <Badge :variant="statusVariant(binding.status)">{{ t(`products.bindingStatus.${binding.status}`) }}</Badge>
                </TableCell>
                <TableCell class="text-right">
                  <Button variant="ghost" size="sm" class="text-red-600 hover:text-red-700" :disabled="actionId === binding.id" @click="removeBinding(binding.id)">
                    <Trash2 class="size-4" />
                  </Button>
                </TableCell>
              </TableRow>
              <TableRow v-if="!(resources?.deployment_bindings || []).length">
                <TableCell colspan="6" class="h-20 text-center text-slate-500">{{ t('products.resources.noBindings') }}</TableCell>
              </TableRow>
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </section>

    <section v-if="activeTab === 'capabilities'" class="max-w-4xl">
      <Card>
        <CardHeader><CardTitle class="text-base">{{ t('products.detail.tabs.capabilities') }}</CardTitle></CardHeader>
        <CardContent class="space-y-4">
          <div class="grid gap-3 md:grid-cols-2">
            <label v-for="key in capabilityKeys" :key="key" class="flex items-center justify-between rounded border border-slate-200 px-3 py-2 text-sm">
              <span>{{ t(`products.capabilities.${key}`) }}</span>
              <input v-model="capabilityForm[key]" type="checkbox" class="size-4" />
            </label>
          </div>
          <Button :disabled="saving" @click="saveCapabilities">
            <LoaderCircle v-if="saving" class="size-4 animate-spin" />
            <Save v-else class="size-4" />
            {{ t('common.saveChanges') }}
          </Button>
        </CardContent>
      </Card>
    </section>
  </div>
</template>
