<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Code2,
  Copy,
  Cpu,
  CreditCard,
  ExternalLink,
  Github,
  Globe2,
  KeyRound,
  Link2,
  LoaderCircle,
  PackagePlus,
  RefreshCw,
  Save,
  Terminal,
  Trash2,
  UserPlus,
  Users,
  WalletCards,
} from 'lucide-vue-next'
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'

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
import { retryProductDatabase } from '@/lib/database-api'
import { listDeploymentIntegrations, type DeploymentIntegration } from '@/lib/deployment-api'
import { displayProviderName } from '@/lib/provider-display'
import { getLoginSettings, type LoginSettings } from '@/lib/settings-api'
import {
  createProductDeploymentBinding,
  createProductConfigVersion,
  createProductDomain,
  createProductPackage,
  createProductRelease,
  addProductUser,
  adjustProductUserBalance,
  deleteProductDomain,
  deleteProductDeploymentBinding,
  getProductLoginSettings,
  getProductCurrentConfig,
  getProductPayment,
  getProduct,
  getProductConsole,
  getProductResources,
  listDomainZones,
  listProductDomains,
  listProductConfigVersions,
  listProductModels,
  listProductPackages,
  listProductReleases,
  listProductUsers,
  publishProductReleaseLive,
  publishProductReleaseTesting,
  resetProductUserPassword,
  rollbackProductRelease,
  updateProductDomain,
  updateProductLoginSettings,
  updateProductModels,
  updateProductPayment,
  updateProductPackageSettings,
  updateProduct,
  updateProductCapabilities,
  updateProductUserStatus,
  type BindingStatus,
  type DeploymentComponentType,
  type DeploymentEnvironment,
  type DomainZone,
  type ProductConsoleSummary,
  type ProductConfigVersion,
  type ProductBillingPlan,
  type ProductCreditPackagePayload,
  type ProductCurrentConfig,
  type ProductDomain,
  type ProductLoginSettings,
  type ProductModelRecord,
  type ProductModelsResponse,
  type ProductPackagesResponse,
  type ProductPaymentResponse,
  type ProductRelease,
  type ProductResources,
  type ProductStatus,
  type ProductType,
  type ProductUserRecord,
  type WorkspaceProduct,
} from '@/lib/product-api'
import { cn } from '@/lib/utils'

type Tab = 'overview' | 'users' | 'models' | 'commerce' | 'domains' | 'versions' | 'config'
type PaymentProviderRecord = NonNullable<ProductPaymentResponse['platform_payment_providers']>[number]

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
const consoleSummary = ref<ProductConsoleSummary | null>(null)
const productUsers = ref<ProductUserRecord[]>([])
const productModels = ref<ProductModelsResponse | null>(null)
const productPayment = ref<ProductPaymentResponse | null>(null)
const productPackages = ref<ProductPackagesResponse | null>(null)
const productDomains = ref<ProductDomain[]>([])
const domainZones = ref<DomainZone[]>([])
const productLoginSettings = ref<ProductLoginSettings | null>(null)
const platformLoginSettings = ref<LoginSettings | null>(null)
const currentConfig = ref<ProductCurrentConfig | null>(null)
const configVersions = ref<ProductConfigVersion[]>([])
const releases = ref<ProductRelease[]>([])
const integrations = ref<DeploymentIntegration[]>([])
const loading = ref(false)
const saving = ref(false)
const actionId = ref('')
const addUserDialogOpen = ref(false)
const resetPasswordDialogOpen = ref(false)
const balanceDialogOpen = ref(false)
const packageDialogOpen = ref(false)
const feedback = ref<{ type: 'success' | 'error'; message: string } | null>(null)
const selectedProductUser = ref<ProductUserRecord | null>(null)
const resetPasswordForm = ref({ newPassword: '' })
const balanceForm = ref({ amount: '', description: '' })

const settingsForm = ref({
  name: '',
  slug: '',
  type: 'app' as ProductType,
  status: 'draft' as ProductStatus,
  description: '',
})

const capabilityForm = ref<Record<string, boolean>>({})
const productUserEmail = ref('')
const productUserDisplayName = ref('')
const configVersionName = ref('')
const releaseForm = ref({
  version: '',
  config_version_id: '',
  code_ref_type: 'manual' as ProductRelease['code_ref_type'],
  code_ref: '',
  release_notes: '',
})

const packageForm = ref<ProductCreditPackagePayload>({
  name: '',
  description: '',
  package_type: 'credit',
  price_amount: '0',
  price_currency: 'CNY',
  payment_provider: 'wx',
  credit_amount: '0',
  request_count: 0,
  model_scope: '*',
  valid_days: null,
  is_active: true,
  sort_order: 0,
})

const domainForm = ref({
  domain_type: 'platform_subdomain' as 'platform_subdomain' | 'managed_domain' | 'custom',
  base_domain: '',
  subdomain_prefix: '',
  custom_domain: '',
  deployment_integration_id: '',
})

const loginForm = ref<ProductLoginSettings>({
  email_login_enabled: true,
  email_registration_enabled: true,
  email_code_login_enabled: true,
  google: { enabled: false },
  github: { enabled: false },
  callback_url: '',
  domains: [],
})
const googlePlatformConfigured = computed(() => {
  const settings = platformLoginSettings.value
  return !!(settings?.google_login_enabled && settings.google_client_ids?.trim() && settings.google_client_secret?.trim())
})
const githubPlatformConfigured = computed(() => {
  const settings = platformLoginSettings.value
  return !!(settings?.github_login_enabled && settings.github_client_id?.trim() && settings.github_client_secret?.trim())
})
const googlePlatformStatusText = computed(() => {
  const settings = platformLoginSettings.value
  if (!settings) return '平台 Google OAuth 配置读取中。'
  const missing: string[] = []
  if (!settings.google_login_enabled) missing.push('未启用')
  if (!settings.google_client_ids?.trim()) missing.push('Client ID')
  if (!settings.google_client_secret?.trim()) missing.push('Client Secret')
  return missing.length
    ? `平台 Google OAuth 未配置完整：${missing.join('、')}。前台不会显示 Google 登录按钮。`
    : '平台 Google OAuth 已配置完整，勾选后前台会显示 Google 登录按钮。'
})
const githubPlatformStatusText = computed(() => {
  const settings = platformLoginSettings.value
  if (!settings) return '平台 GitHub OAuth 配置读取中。'
  const missing: string[] = []
  if (!settings.github_login_enabled) missing.push('未启用')
  if (!settings.github_client_id?.trim()) missing.push('Client ID')
  if (!settings.github_client_secret?.trim()) missing.push('Client Secret')
  return missing.length
    ? `平台 GitHub OAuth 未配置完整：${missing.join('、')}。前台不会显示 GitHub 登录按钮。`
    : '平台 GitHub OAuth 已配置完整，勾选后前台会显示 GitHub 登录按钮。'
})

const bindingForm = ref({
  deployment_integration_id: '',
  environment: 'production' as DeploymentEnvironment,
  component_type: 'backend' as DeploymentComponentType,
  name: '',
  url: '',
  status: 'unknown' as BindingStatus,
  notes: '',
})

const tabs = computed<Array<{ id: Tab; label: string; capability?: string }>>(() => {
  if (!product.value) return []
  const enabled = product.value?.enabled_capabilities || {}
  const items: Array<{ id: Tab; label: string; capability?: string }> = [{ id: 'overview', label: '概览' }]
  if (enabled.product_user_management) items.push({ id: 'users', label: '用户管理', capability: 'product_user_management' })
  if (enabled.ai_gateway) items.push({ id: 'models', label: '模型管理', capability: 'ai_gateway' })
  if (enabled.billing || enabled.payment) items.push({ id: 'commerce', label: '套餐支付' })
  items.push({ id: 'domains', label: '登录域名' }, { id: 'versions', label: '版本管理' }, { id: 'config', label: '产品配置' })
  return items
})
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

const isBuiltinProduct = computed(() => {
  const current = product.value
  return Boolean(current?.builtin || current?.install_source === 'builtin' || current?.slug === 'tokenrouter')
})
const productMode = computed(() => String(product.value?.settings?.product_mode || ''))
const isFullstackApp = computed(() => productMode.value === 'fullstack_app')
const developmentEnvironment = computed(() => {
  const env = product.value?.settings?.development_environment
  return (env && typeof env === 'object' ? env : {}) as Record<string, string>
})
const githubSettings = computed(() => {
  const github = product.value?.settings?.github
  return (github && typeof github === 'object' ? github : {}) as Record<string, string>
})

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

function formatCredits(value: unknown) {
  const num = Number(value || 0)
  return Number.isFinite(num) ? num.toLocaleString(undefined, { maximumFractionDigits: 2 }) : '0'
}

function membershipPlansForDisplay(): ProductBillingPlan[] {
  const rows = productPackages.value?.plans || []
  const monthly = rows.filter(plan => plan.billing_interval === 'month')
  return (monthly.length ? monthly : rows).sort((a, b) => a.sort_order - b.sort_order)
}

function productSubscriptionMultiplier(): number {
  const value = Number(productPackages.value?.config.subscription_credit_multiplier || 1)
  return Number.isFinite(value) && value >= 0 ? value : 1
}

function effectivePlanCredits(plan: ProductBillingPlan): string {
  const base = Number(plan.base_monthly_credits || plan.monthly_credits || 0)
  const effective = base * productSubscriptionMultiplier()
  return formatCredits(effective)
}

function formatTime(value: number | null | undefined) {
  if (!value) return '-'
  return new Date(value * 1000).toLocaleString()
}

async function copyText(value: string | undefined, label: string) {
  const text = value || ''
  if (!text) return
  await navigator.clipboard.writeText(text)
  setFeedback('success', `${label}已复制`)
}

function openUrl(value: string | undefined) {
  if (!value) return
  window.open(value, '_blank', 'noopener,noreferrer')
}

function shortHash(value: string | null | undefined) {
  return value ? value.slice(0, 10) : '-'
}

function releaseStatusVariant(status: ProductRelease['status']): 'default' | 'secondary' | 'destructive' | 'outline' {
  if (status === 'live' || status === 'testing') return 'default'
  if (status === 'rolled_back') return 'destructive'
  if (status === 'archived') return 'secondary'
  return 'outline'
}

function canPublishTesting(release: ProductRelease) {
  return release.status === 'draft'
}

function canPublishLive(release: ProductRelease) {
  return release.status === 'testing'
}

function canRollbackTo(release: ProductRelease) {
  return ['archived', 'rolled_back'].includes(release.status) && releases.value.some((item) => item.status === 'live')
}

function isQuestionPlaceholder(value: string | null | undefined) {
  return /^[?\s,，、]+$/.test((value || '').trim())
}

function displayModelName(model: ProductModelRecord) {
  return isQuestionPlaceholder(model.display_name) ? model.model_id : (model.display_name || model.model_id)
}

function inferProviderName(modelId: string) {
  const key = modelId.toLowerCase()
  if (key === 'auto' || key === 'random') return 'SoloAPI'
  if (key.includes('deepseek')) return 'DeepSeek'
  if (key.includes('kimi')) return 'Kimi'
  if (key.includes('qwen')) return 'Qwen'
  if (key.includes('glm')) return 'GLM'
  if (key.includes('gpt') || key.includes('openai')) return 'OpenAI'
  if (key.includes('claude')) return 'Anthropic'
  if (key.includes('gemini')) return 'Google'
  return ''
}

function displayModelProviders(model: ProductModelRecord) {
  const fallback = inferProviderName(model.model_id)
  const names = model.providers
    .map((item) => displayProviderName(item.name, fallback))
    .filter((name) => name && !isQuestionPlaceholder(name))
  const uniqueNames = Array.from(new Set(names))
  if (uniqueNames.length) return uniqueNames.join(', ')
  return fallback || '-'
}

function paymentProvidersForDisplay(): PaymentProviderRecord[] {
  if (!productPayment.value) return []
  if (productPayment.value.platform_payment_providers?.length) return productPayment.value.platform_payment_providers
  return productPayment.value.available_platform_providers.map((provider: string) => ({
    key: provider,
    label: paymentProviderLabel(provider),
    source: '平台支付',
    currency: paymentProviderCurrency(provider),
    system_enabled: true,
    available: true,
    product_enabled: productPayment.value?.enabled_providers.includes(provider) || false,
  }))
}

function productPackagePaymentProviders(): PaymentProviderRecord[] {
  return paymentProvidersForDisplay().filter((provider) => provider.product_enabled && provider.available)
}

function paymentProviderLabel(provider: string) {
  const labels: Record<string, string> = {
    wx: '微信支付',
    alipay: '支付宝',
    paddle: 'Paddle',
    stripe: 'Stripe',
  }
  return labels[provider] || provider
}

function paymentProviderCurrency(provider: string): string {
  const record = paymentProvidersForDisplay().find((item: PaymentProviderRecord) => item.key === provider)
  if (record?.currency) return record.currency
  if (provider === 'wx' || provider === 'alipay') return 'CNY'
  return 'USD'
}

function syncPackagePaymentCurrency() {
  packageForm.value.price_currency = paymentProviderCurrency(packageForm.value.payment_provider)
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
  if (productLoginSettings.value) {
    loginForm.value = JSON.parse(JSON.stringify(productLoginSettings.value))
  }
  if (!domainForm.value.base_domain) {
    syncDomainTypeDefaults()
  }
}

async function loadAll() {
  if (!workspaceId.value || !productId.value) {
    setFeedback('error', t('products.feedback.missingWorkspace'))
    return
  }
  loading.value = true
  feedback.value = null
  try {
    const productData = await getProduct(connection.value, workspaceId.value, productId.value)
    product.value = productData
    const enabled = productData.enabled_capabilities || {}
    const [
      resourceData,
      integrationList,
      summaryData,
      usersData,
      modelsData,
      paymentData,
      packagesData,
      domainsData,
      zonesData,
      loginSettingsData,
      platformLoginData,
    ] = await Promise.all([
      getProductResources(connection.value, workspaceId.value, productId.value),
      listDeploymentIntegrations(connection.value),
      getProductConsole(connection.value, workspaceId.value, productId.value),
      enabled.product_user_management ? listProductUsers(connection.value, workspaceId.value, productId.value) : Promise.resolve([]),
      enabled.ai_gateway ? listProductModels(connection.value, workspaceId.value, productId.value) : Promise.resolve(null),
      enabled.payment ? getProductPayment(connection.value, workspaceId.value, productId.value) : Promise.resolve(null),
      enabled.billing ? listProductPackages(connection.value, workspaceId.value, productId.value) : Promise.resolve(null),
      listProductDomains(connection.value, workspaceId.value, productId.value),
      listDomainZones(connection.value, workspaceId.value),
      getProductLoginSettings(connection.value, workspaceId.value, productId.value),
      getLoginSettings(connection.value),
    ])
    resources.value = resourceData
    consoleSummary.value = summaryData
    productUsers.value = usersData
    productModels.value = modelsData
    productPayment.value = paymentData
    productPackages.value = packagesData
    productDomains.value = domainsData
    domainZones.value = zonesData.filter((item) => item.domain)
    productLoginSettings.value = loginSettingsData
    platformLoginSettings.value = platformLoginData
    integrations.value = integrationList
    if (!bindingForm.value.deployment_integration_id && integrationList.length) {
      bindingForm.value.deployment_integration_id = integrationList[0].id
    }
    syncForms()
    try {
      await loadVersioning()
    } catch (error) {
      setFeedback('error', `版本管理加载失败：${error instanceof Error ? error.message : String(error)}`)
    }
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    loading.value = false
  }
}

async function loadVersioning() {
  if (!workspaceId.value || !productId.value) return
  const [configData, versionRows, releaseRows] = await Promise.all([
    getProductCurrentConfig(connection.value, workspaceId.value, productId.value),
    listProductConfigVersions(connection.value, workspaceId.value, productId.value),
    listProductReleases(connection.value, workspaceId.value, productId.value),
  ])
  currentConfig.value = configData
  configVersions.value = versionRows
  releases.value = releaseRows
  if (!releaseForm.value.config_version_id && versionRows[0]) {
    releaseForm.value.config_version_id = versionRows[0].id
  }
}

async function saveConfigVersion() {
  if (!product.value) return
  saving.value = true
  feedback.value = null
  try {
    const created = await createProductConfigVersion(
      connection.value,
      workspaceId.value,
      product.value.id,
      configVersionName.value,
    )
    configVersionName.value = ''
    releaseForm.value.config_version_id = created.id
    await loadVersioning()
    setFeedback('success', `配置版本 v${created.version} 已保存`)
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    saving.value = false
  }
}

async function createReleaseForProduct() {
  if (!product.value || !releaseForm.value.version || !releaseForm.value.config_version_id) return
  saving.value = true
  feedback.value = null
  try {
    const release = await createProductRelease(connection.value, workspaceId.value, product.value.id, {
      ...releaseForm.value,
    })
    releases.value = [release, ...releases.value.filter((item) => item.id !== release.id)]
    releaseForm.value.version = ''
    releaseForm.value.config_version_id = ''
    releaseForm.value.code_ref = ''
    releaseForm.value.release_notes = ''
    setFeedback('success', `Release ${release.version} 已创建`)
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    saving.value = false
  }
}

async function publishRelease(release: ProductRelease, target: 'testing' | 'live') {
  if (!product.value) return
  if (target === 'testing' && !canPublishTesting(release)) return
  if (target === 'live' && !canPublishLive(release)) return
  actionId.value = `${target}-${release.id}`
  feedback.value = null
  try {
    const updated = target === 'testing'
      ? await publishProductReleaseTesting(connection.value, workspaceId.value, product.value.id, release.id)
      : await publishProductReleaseLive(connection.value, workspaceId.value, product.value.id, release.id)
    await loadVersioning()
    setFeedback('success', `${updated.version} 已发布到${target === 'testing' ? '测试' : '正式'}环境`)
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    actionId.value = ''
  }
}

async function rollbackLiveRelease(target: ProductRelease) {
  if (!product.value) return
  if (!canRollbackTo(target)) return
  const currentLive = releases.value.find((item) => item.status === 'live')
  if (!currentLive) return
  actionId.value = `rollback-${target.id}`
  feedback.value = null
  try {
    await rollbackProductRelease(connection.value, workspaceId.value, product.value.id, currentLive.id, target.id)
    await loadVersioning()
    setFeedback('success', `正式环境已回滚到 ${target.version}`)
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    actionId.value = ''
  }
}

async function toggleProductUser(user: ProductUserRecord) {
  if (!product.value) return
  actionId.value = user.id
  feedback.value = null
  try {
    const nextStatus = user.status === 'active' ? 'disabled' : 'active'
    const updated = await updateProductUserStatus(connection.value, workspaceId.value, product.value.id, user.id, nextStatus)
    productUsers.value = productUsers.value.map((item) => item.id === updated.id ? updated : item)
    consoleSummary.value = await getProductConsole(connection.value, workspaceId.value, product.value.id)
    setFeedback('success', nextStatus === 'active' ? '产品用户已启用' : '产品用户已禁用')
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    actionId.value = ''
  }
}

function openResetPasswordDialog(user: ProductUserRecord) {
  selectedProductUser.value = user
  resetPasswordForm.value = { newPassword: '' }
  resetPasswordDialogOpen.value = true
}

async function confirmResetProductUserPassword() {
  if (!product.value || !selectedProductUser.value) return
  const password = resetPasswordForm.value.newPassword.trim()
  if (!password) return
  actionId.value = `reset-${selectedProductUser.value.id}`
  feedback.value = null
  try {
    await resetProductUserPassword(
      connection.value,
      workspaceId.value,
      product.value.id,
      selectedProductUser.value.id,
      password,
    )
    resetPasswordDialogOpen.value = false
    setFeedback('success', '产品用户密码已重置')
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    actionId.value = ''
  }
}

function openBalanceDialog(user: ProductUserRecord) {
  selectedProductUser.value = user
  balanceForm.value = { amount: '', description: '' }
  balanceDialogOpen.value = true
}

async function confirmAdjustProductUserBalance() {
  if (!product.value || !selectedProductUser.value) return
  const amount = balanceForm.value.amount.trim()
  if (!amount) return
  actionId.value = `balance-${selectedProductUser.value.id}`
  feedback.value = null
  try {
    const updated = await adjustProductUserBalance(
      connection.value,
      workspaceId.value,
      product.value.id,
      selectedProductUser.value.id,
      {
        amount,
        description: balanceForm.value.description.trim(),
      },
    )
    productUsers.value = productUsers.value.map((item) => item.id === updated.id ? updated : item)
    balanceDialogOpen.value = false
    setFeedback('success', '产品用户余额已更新')
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    actionId.value = ''
  }
}

async function openAddUserDialog() {
  if (!product.value) return
  productUserEmail.value = ''
  productUserDisplayName.value = ''
  addUserDialogOpen.value = true
}

async function addSelectedProductUser() {
  const email = productUserEmail.value.trim()
  if (!product.value || !email) return
  saving.value = true
  feedback.value = null
  try {
    const created = await addProductUser(connection.value, workspaceId.value, product.value.id, {
      email,
      display_name: productUserDisplayName.value.trim(),
    })
    productUsers.value = [created, ...productUsers.value.filter((item) => item.id !== created.id)]
    addUserDialogOpen.value = false
    consoleSummary.value = await getProductConsole(connection.value, workspaceId.value, product.value.id)
    setFeedback('success', '产品用户已添加')
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    saving.value = false
  }
}

async function toggleProductModel(modelId: string, enabled: boolean) {
  if (!product.value || !productModels.value) return
  const config = { ...productModels.value.config }
  const modelKey = modelId.toLowerCase()
  const disabled = new Set(config.disabled_model_ids)
  const explicitEnabled = new Set(config.enabled_model_ids)
  if (enabled) {
    disabled.delete(modelKey)
    explicitEnabled.add(modelKey)
  } else {
    explicitEnabled.delete(modelKey)
    disabled.add(modelKey)
  }
  saving.value = true
  try {
    productModels.value = await updateProductModels(connection.value, workspaceId.value, product.value.id, {
      ...config,
      enabled_model_ids: Array.from(explicitEnabled),
      disabled_model_ids: Array.from(disabled),
    })
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    saving.value = false
  }
}

async function saveModelInheritance(value: boolean) {
  if (!product.value || !productModels.value) return
  productModels.value = await updateProductModels(connection.value, workspaceId.value, product.value.id, {
    ...productModels.value.config,
    inherit_platform_models: value,
  })
}

async function togglePaymentProvider(provider: string, enabled: boolean) {
  if (!product.value || !productPayment.value) return
  const config = { ...productPayment.value.config }
  const enabledProviders = new Set(config.enabled_payment_providers)
  const disabledProviders = new Set(config.disabled_payment_providers)
  if (enabled) {
    disabledProviders.delete(provider)
    enabledProviders.add(provider)
  } else {
    enabledProviders.delete(provider)
    disabledProviders.add(provider)
  }
  productPayment.value = await updateProductPayment(connection.value, workspaceId.value, product.value.id, {
    ...config,
    enabled_payment_providers: Array.from(enabledProviders),
    disabled_payment_providers: Array.from(disabledProviders),
  })
}

async function savePaymentInheritance(value: boolean) {
  if (!product.value || !productPayment.value) return
  productPayment.value = await updateProductPayment(connection.value, workspaceId.value, product.value.id, {
    ...productPayment.value.config,
    inherit_platform_payment: value,
  })
}

function selectedDomainZone(): DomainZone | undefined {
  return domainZones.value.find((item) => item.domain === domainForm.value.base_domain)
}

function platformBaseDomain() {
  return domainZones.value.find((item) => item.provider === 'manual' && item.domain === 'soloapi.cloud')?.domain || 'soloapi.cloud'
}

function managedDomainZones() {
  return domainZones.value.filter((item) => item.domain && item.domain !== platformBaseDomain())
}

function domainTypeLabel(domain: ProductDomain) {
  if (domain.domain_type === 'custom') return '自定义域名'
  if (domain.domain_type === 'managed_domain') return '托管域名'
  if (domain.domain_type === 'platform_subdomain') return '平台二级域名'
  return domain.domain.endsWith(`.${platformBaseDomain()}`) ? '平台二级域名' : '托管域名'
}

function syncDomainZoneProvider() {
  const zone = selectedDomainZone()
  domainForm.value.deployment_integration_id = zone?.deployment_integration_id || ''
}

function syncDomainTypeDefaults() {
  if (domainForm.value.domain_type === 'platform_subdomain') {
    domainForm.value.base_domain = platformBaseDomain()
    domainForm.value.deployment_integration_id = ''
    return
  }
  if (domainForm.value.domain_type === 'managed_domain') {
    const zone = managedDomainZones()[0] || domainZones.value[0]
    domainForm.value.base_domain = zone?.domain || ''
    domainForm.value.deployment_integration_id = zone?.deployment_integration_id || ''
  }
}

async function addProductDomainBinding() {
  if (!product.value) return
  saving.value = true
  feedback.value = null
  try {
    await createProductDomain(connection.value, workspaceId.value, product.value.id, {
      domain_type: domainForm.value.domain_type,
      base_domain: domainForm.value.base_domain,
      subdomain_prefix: domainForm.value.subdomain_prefix,
      domain: domainForm.value.domain_type === 'custom' ? domainForm.value.custom_domain : '',
      deployment_integration_id: domainForm.value.deployment_integration_id || null,
      is_primary: true,
    })
    productDomains.value = await listProductDomains(connection.value, workspaceId.value, product.value.id)
    productLoginSettings.value = await getProductLoginSettings(connection.value, workspaceId.value, product.value.id)
    syncForms()
    domainForm.value.subdomain_prefix = ''
    domainForm.value.custom_domain = ''
    setFeedback('success', '产品域名已绑定')
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    saving.value = false
  }
}

async function makeDomainPrimary(domain: ProductDomain) {
  if (!product.value) return
  actionId.value = `domain-${domain.id}`
  try {
    await updateProductDomain(connection.value, workspaceId.value, product.value.id, domain.id, { is_primary: true })
    productDomains.value = await listProductDomains(connection.value, workspaceId.value, product.value.id)
    productLoginSettings.value = await getProductLoginSettings(connection.value, workspaceId.value, product.value.id)
    syncForms()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    actionId.value = ''
  }
}

async function removeProductDomain(domain: ProductDomain) {
  if (!product.value) return
  actionId.value = `domain-${domain.id}`
  try {
    await deleteProductDomain(connection.value, workspaceId.value, product.value.id, domain.id)
    productDomains.value = await listProductDomains(connection.value, workspaceId.value, product.value.id)
    productLoginSettings.value = await getProductLoginSettings(connection.value, workspaceId.value, product.value.id)
    syncForms()
    setFeedback('success', '产品域名已移除')
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    actionId.value = ''
  }
}

async function saveLoginSettings() {
  if (!product.value) return
  saving.value = true
  feedback.value = null
  try {
    productLoginSettings.value = await updateProductLoginSettings(
      connection.value,
      workspaceId.value,
      product.value.id,
      loginForm.value,
    )
    syncForms()
    setFeedback('success', '产品登录设置已保存')
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    saving.value = false
  }
}

async function togglePlatformPackage(packageId: string, enabled: boolean) {
  if (!product.value || !productPackages.value) return
  const config = { ...productPackages.value.config }
  const disabled = new Set(config.disabled_platform_package_ids)
  if (enabled) disabled.delete(packageId)
  else disabled.add(packageId)
  productPackages.value = await updateProductPackageSettings(connection.value, workspaceId.value, product.value.id, {
    ...config,
    disabled_platform_package_ids: Array.from(disabled),
  })
}

async function savePackageInheritance(value: boolean) {
  if (!product.value || !productPackages.value) return
  productPackages.value = await updateProductPackageSettings(connection.value, workspaceId.value, product.value.id, {
    ...productPackages.value.config,
    inherit_platform_packages: value,
  })
}

async function savePlanInheritance(value: boolean) {
  if (!product.value || !productPackages.value) return
  productPackages.value = await updateProductPackageSettings(connection.value, workspaceId.value, product.value.id, {
    ...productPackages.value.config,
    inherit_platform_plans: value,
  })
}

async function saveSubscriptionMultiplier(value: string) {
  if (!product.value || !productPackages.value) return
  productPackages.value = await updateProductPackageSettings(connection.value, workspaceId.value, product.value.id, {
    ...productPackages.value.config,
    subscription_credit_multiplier: value || '1',
  })
}

async function togglePlatformPlan(planCode: string, enabled: boolean) {
  if (!product.value || !productPackages.value) return
  const config = { ...productPackages.value.config }
  const disabled = new Set(config.disabled_platform_plan_codes)
  if (enabled) disabled.delete(planCode)
  else disabled.add(planCode)
  productPackages.value = await updateProductPackageSettings(connection.value, workspaceId.value, product.value.id, {
    ...config,
    disabled_platform_plan_codes: Array.from(disabled),
  })
}

function openPackageDialog() {
  const defaultProvider = productPackagePaymentProviders()[0]?.key || 'wx'
  packageForm.value = {
    name: '',
    description: '',
    package_type: 'credit',
    price_amount: '0',
    price_currency: paymentProviderCurrency(defaultProvider),
    payment_provider: defaultProvider,
    credit_amount: '0',
    request_count: 0,
    model_scope: '*',
    valid_days: null,
    is_active: true,
    sort_order: 0,
  }
  packageDialogOpen.value = true
}

function updatePackageValidDays(value: string) {
  packageForm.value.valid_days = value === '' ? null : Number(value)
}

async function createPackageForProduct() {
  if (!product.value) return
  saving.value = true
  feedback.value = null
  try {
    await createProductPackage(connection.value, workspaceId.value, product.value.id, packageForm.value)
    productPackages.value = await listProductPackages(connection.value, workspaceId.value, product.value.id)
    packageDialogOpen.value = false
    setFeedback('success', '产品套餐已创建')
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    saving.value = false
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

    <div v-if="product" class="inline-flex rounded-md border border-slate-200 bg-white p-1">
      <button
        v-for="tab in tabs"
        :key="tab.id"
        :class="cn(
          'flex h-8 items-center gap-2 rounded px-3 text-sm text-slate-500',
          activeTab === tab.id && 'bg-slate-100 text-slate-900'
        )"
        @click="activeTab = tab.id"
      >
        {{ tab.label }}
      </button>
    </div>
    <div v-else class="inline-flex h-10 w-[520px] max-w-full rounded-md border border-slate-200 bg-white p-1">
      <div class="h-8 w-full animate-pulse rounded bg-slate-100" />
    </div>

    <section v-if="activeTab === 'overview'" class="space-y-4">
      <Card v-if="isFullstackApp">
        <CardHeader class="gap-3 sm:flex-row sm:items-center sm:justify-between">
          <CardTitle class="flex items-center gap-2 text-base">
            <Code2 class="size-4" />
            开发环境
          </CardTitle>
          <Badge variant="default">{{ developmentEnvironment.status || 'ready' }}</Badge>
        </CardHeader>
        <CardContent class="space-y-4">
          <div class="grid gap-3 lg:grid-cols-3">
            <div class="rounded border border-slate-200 px-3 py-2">
              <div class="text-xs text-slate-500">GitHub 仓库</div>
              <div class="mt-1 truncate font-medium text-slate-900">{{ githubSettings.repository_url || developmentEnvironment.repository_url || '-' }}</div>
              <div class="mt-2 flex gap-2">
                <Button size="sm" variant="outline" @click="openUrl(githubSettings.repository_url || developmentEnvironment.repository_url)">
                  <Github class="size-4" />
                  打开
                </Button>
                <Button size="sm" variant="ghost" @click="copyText(githubSettings.repository_url || developmentEnvironment.repository_url, '仓库地址')">
                  <Copy class="size-4" />
                </Button>
              </div>
            </div>
            <div class="rounded border border-slate-200 px-3 py-2">
              <div class="text-xs text-slate-500">开发地址</div>
              <div class="mt-1 truncate font-medium text-slate-900">{{ developmentEnvironment.dev_url || '-' }}</div>
              <div class="mt-2 flex gap-2">
                <Button size="sm" variant="outline" @click="openUrl(developmentEnvironment.dev_url)">
                  <ExternalLink class="size-4" />
                  打开
                </Button>
                <Button size="sm" variant="ghost" @click="copyText(developmentEnvironment.dev_url, '开发地址')">
                  <Copy class="size-4" />
                </Button>
              </div>
            </div>
            <div class="rounded border border-slate-200 px-3 py-2">
              <div class="text-xs text-slate-500">工作目录</div>
              <div class="mt-1 truncate font-medium text-slate-900">{{ developmentEnvironment.workspace_path || '-' }}</div>
              <div class="mt-2">
                <Button size="sm" variant="ghost" @click="copyText(developmentEnvironment.workspace_path, '工作目录')">
                  <Copy class="size-4" />
                  复制
                </Button>
              </div>
            </div>
          </div>

          <div class="grid gap-3 lg:grid-cols-3">
            <Button variant="outline" class="justify-start" @click="copyText(developmentEnvironment.ssh_command, 'SSH 命令')">
              <Terminal class="size-4" />
              复制 SSH
            </Button>
            <Button variant="outline" class="justify-start" @click="openUrl(developmentEnvironment.vscode_url)">
              <Code2 class="size-4" />
              用 VS Code 打开
            </Button>
            <Button variant="outline" class="justify-start" @click="copyText(developmentEnvironment.codex_command, 'Codex 命令')">
              <Terminal class="size-4" />
              复制 Codex
            </Button>
          </div>
        </CardContent>
      </Card>

      <div class="grid gap-4 md:grid-cols-4">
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
      </div>
    </section>

    <section v-if="activeTab === 'overview'" class="space-y-5">
      <div class="grid gap-4 md:grid-cols-4">
        <Card>
          <CardContent class="px-4 py-3">
            <div class="text-xs text-slate-500">30 天请求</div>
            <div class="mt-1 text-xl font-semibold text-slate-900">{{ formatNumber(consoleSummary?.usage.last_30d.requests) }}</div>
          </CardContent>
        </Card>
        <Card>
          <CardContent class="px-4 py-3">
            <div class="text-xs text-slate-500">产品用户</div>
            <div class="mt-1 text-xl font-semibold text-slate-900">{{ formatNumber(consoleSummary?.users.active) }} / {{ formatNumber(consoleSummary?.users.total) }}</div>
          </CardContent>
        </Card>
        <Card>
          <CardContent class="px-4 py-3">
            <div class="text-xs text-slate-500">API Key</div>
            <div class="mt-1 text-xl font-semibold text-slate-900">{{ formatNumber(consoleSummary?.api_keys.active) }} / {{ formatNumber(consoleSummary?.api_keys.total) }}</div>
          </CardContent>
        </Card>
        <Card>
          <CardContent class="px-4 py-3">
            <div class="text-xs text-slate-500">30 天毛利</div>
            <div class="mt-1 text-xl font-semibold text-slate-900">{{ formatMoney(consoleSummary?.usage.last_30d.gross_profit_usd) }}</div>
          </CardContent>
        </Card>
      </div>

      <div class="grid gap-5 xl:grid-cols-[minmax(0,1fr)_360px]">
        <Card>
          <CardHeader><CardTitle class="text-base">热门模型</CardTitle></CardHeader>
          <CardContent>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>模型</TableHead>
                  <TableHead>请求</TableHead>
                  <TableHead>收入</TableHead>
                  <TableHead>成本</TableHead>
                  <TableHead>积分</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                <TableRow v-for="item in consoleSummary?.usage.top_models_30d || []" :key="item.model">
                  <TableCell class="font-medium text-slate-900">{{ item.model }}</TableCell>
                  <TableCell>{{ formatNumber(item.requests) }}</TableCell>
                  <TableCell>{{ formatMoney(item.revenue_amount_usd) }}</TableCell>
                  <TableCell>{{ formatMoney(item.total_cost_usd) }}</TableCell>
                  <TableCell>{{ formatCredits(item.charged_credits) }}</TableCell>
                </TableRow>
                <TableRow v-if="!(consoleSummary?.usage.top_models_30d || []).length">
                  <TableCell colspan="5" class="h-20 text-center text-slate-500">暂无模型调用数据</TableCell>
                </TableRow>
              </TableBody>
            </Table>
          </CardContent>
        </Card>

        <div class="space-y-4">
          <Card>
            <CardHeader><CardTitle class="text-base">模型管理</CardTitle></CardHeader>
            <CardContent class="space-y-2 text-sm text-slate-600">
              <div class="flex justify-between"><span>启用供应商</span><span class="font-medium text-slate-900">{{ consoleSummary?.models.enabled_provider_count || 0 }} / {{ consoleSummary?.models.provider_count || 0 }}</span></div>
              <div class="flex justify-between"><span>启用模型</span><span class="font-medium text-slate-900">{{ consoleSummary?.models.active_model_count || 0 }} / {{ consoleSummary?.models.model_pricing_count || 0 }}</span></div>
              <div class="flex justify-between"><span>虚拟模型</span><span class="font-medium text-slate-900">{{ consoleSummary?.models.active_virtual_model_count || 0 }} / {{ consoleSummary?.models.virtual_model_count || 0 }}</span></div>
              <Button variant="outline" size="sm" class="mt-2 w-full" @click="router.push('/admin/model-gateway/providers')">进入平台模型配置</Button>
            </CardContent>
          </Card>

          <Card>
            <CardHeader><CardTitle class="text-base">支付和套餐</CardTitle></CardHeader>
            <CardContent class="space-y-2 text-sm text-slate-600">
              <div class="flex justify-between"><span>支付渠道</span><span class="font-medium text-slate-900">{{ consoleSummary?.payment.enabled_providers.length || 0 }}</span></div>
              <div class="flex justify-between"><span>启用套餐</span><span class="font-medium text-slate-900">{{ consoleSummary?.packages.active_package_count || 0 }} / {{ consoleSummary?.packages.package_count || 0 }}</span></div>
              <div class="flex justify-between"><span>订单</span><span class="font-medium text-slate-900">{{ consoleSummary?.orders.paid || 0 }} / {{ consoleSummary?.orders.total || 0 }}</span></div>
              <Button variant="outline" size="sm" class="mt-2 w-full" @click="router.push('/admin/operations/packages')">进入套餐管理</Button>
            </CardContent>
          </Card>
        </div>
      </div>

    </section>

    <section v-if="activeTab === 'users'" class="space-y-5">
      <Card>
        <CardHeader class="gap-3 sm:flex-row sm:items-center sm:justify-between">
          <CardTitle class="flex items-center gap-2 text-base"><Users class="size-4" />产品用户</CardTitle>
          <Button size="sm" @click="openAddUserDialog">
            <UserPlus class="size-4" />
            添加产品用户
          </Button>
        </CardHeader>
        <CardContent>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>用户</TableHead>
                <TableHead>余额</TableHead>
                <TableHead>API Key</TableHead>
                <TableHead>30 天请求</TableHead>
                <TableHead>订单</TableHead>
                <TableHead>状态</TableHead>
                <TableHead class="text-right">操作</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              <TableRow v-for="user in productUsers" :key="user.id">
                <TableCell>
                  <div class="font-medium text-slate-900">{{ user.display_name || user.username }}</div>
                  <div class="text-xs text-slate-500">{{ user.email || user.username }}</div>
                </TableCell>
                <TableCell>{{ formatCredits(user.balance) }}</TableCell>
                <TableCell>{{ user.api_key_count }}</TableCell>
                <TableCell>{{ formatNumber(user.requests_30d) }}</TableCell>
                <TableCell>{{ user.order_count }}</TableCell>
                <TableCell><Badge :variant="statusVariant(user.status)">{{ user.status }}</Badge></TableCell>
                <TableCell class="text-right">
                  <Button variant="ghost" size="sm" @click="openBalanceDialog(user)">
                    调余额
                  </Button>
                  <Button variant="ghost" size="sm" @click="openResetPasswordDialog(user)">
                    重置密码
                  </Button>
                  <Button variant="ghost" size="sm" :disabled="actionId === user.id" @click="toggleProductUser(user)">
                    <LoaderCircle v-if="actionId === user.id" class="size-4 animate-spin" />
                    <span v-else>{{ user.status === 'active' ? '禁用' : '启用' }}</span>
                  </Button>
                </TableCell>
              </TableRow>
              <TableRow v-if="!productUsers.length">
                <TableCell colspan="7" class="h-20 text-center text-slate-500">暂无产品用户</TableCell>
              </TableRow>
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </section>

    <section v-if="activeTab === 'models'" class="space-y-5">
      <Card>
        <CardHeader class="gap-3 sm:flex-row sm:items-center sm:justify-between">
          <CardTitle class="flex items-center gap-2 text-base"><Cpu class="size-4" />模型管理</CardTitle>
          <label class="flex items-center gap-2 text-sm text-slate-600">
            <input :checked="productModels?.config.inherit_platform_models" type="checkbox" class="size-4" @change="saveModelInheritance(($event.target as HTMLInputElement).checked)" />
            继承平台启用模型
          </label>
        </CardHeader>
        <CardContent>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>模型</TableHead>
                <TableHead>提供商</TableHead>
                <TableHead>上下文</TableHead>
                <TableHead>能力</TableHead>
                <TableHead class="text-right">产品启用</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              <TableRow v-for="model in productModels?.models || []" :key="model.model_id">
                <TableCell>
                  <div class="font-medium text-slate-900">{{ displayModelName(model) }}</div>
                  <div class="text-xs text-slate-500">{{ model.model_id }}</div>
                </TableCell>
                <TableCell>{{ displayModelProviders(model) }}</TableCell>
                <TableCell>{{ model.context_length || '-' }}</TableCell>
                <TableCell>
                  <div class="flex flex-wrap gap-1">
                    <Badge v-if="model.is_virtual" variant="secondary">virtual</Badge>
                    <Badge v-if="model.supports_vision" variant="outline">vision</Badge>
                    <Badge v-if="model.supports_function_calling" variant="outline">tools</Badge>
                  </div>
                </TableCell>
                <TableCell class="text-right">
                  <input :checked="model.product_enabled" type="checkbox" class="size-4" @change="toggleProductModel(model.model_id, ($event.target as HTMLInputElement).checked)" />
                </TableCell>
              </TableRow>
              <TableRow v-if="!(productModels?.models || []).length">
                <TableCell colspan="5" class="h-20 text-center text-slate-500">暂无可配置模型</TableCell>
              </TableRow>
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </section>

    <section v-if="activeTab === 'overview' && product?.enabled_capabilities?.api_management" class="space-y-5">
      <Card>
        <CardHeader><CardTitle class="flex items-center gap-2 text-base"><KeyRound class="size-4" />API Key</CardTitle></CardHeader>
        <CardContent class="text-sm text-slate-600">
          API Key 归属于产品用户。当前产品共有 {{ consoleSummary?.api_keys.active || 0 }} 个启用 Key，{{ consoleSummary?.api_keys.total || 0 }} 个 Key。
        </CardContent>
      </Card>
    </section>

    <section v-if="activeTab === 'commerce' && product?.enabled_capabilities?.billing" class="space-y-5">
      <Card>
        <CardHeader class="gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <CardTitle class="flex items-center gap-2 text-base"><PackagePlus class="size-4" />会员订阅基准套餐</CardTitle>
            <p class="mt-1 text-sm text-slate-500">价格继承平台会员套餐，积分按当前产品倍率发放。倍率修改只影响新购买用户。</p>
          </div>
          <label class="flex items-center gap-2 text-sm text-slate-600">
            <input :checked="productPackages?.config.inherit_platform_plans" type="checkbox" class="size-4" @change="savePlanInheritance(($event.target as HTMLInputElement).checked)" />
            继承平台会员
          </label>
        </CardHeader>
        <CardContent class="space-y-4">
          <div class="grid gap-2 sm:max-w-xs">
            <Label for="subscription-credit-multiplier">会员积分倍率</Label>
            <Input
              id="subscription-credit-multiplier"
              :model-value="productPackages?.config.subscription_credit_multiplier || '1'"
              type="number"
              min="0"
              step="0.0001"
              placeholder="1"
              @change="saveSubscriptionMultiplier(($event.target as HTMLInputElement).value)"
            />
            <p class="text-xs text-slate-500">例如 0.5 表示发放基准积分的一半，2 表示发放两倍积分。</p>
          </div>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>档位</TableHead>
                <TableHead>基准积分/月</TableHead>
                <TableHead>产品积分/月</TableHead>
                <TableHead>价格</TableHead>
                <TableHead class="text-right">产品启用</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              <TableRow v-for="plan in membershipPlansForDisplay()" :key="plan.id">
                <TableCell>
                  <div class="font-medium text-slate-900">{{ plan.tier_name || plan.name }}</div>
                  <div class="text-xs text-slate-500">{{ plan.plan_code || plan.slug }}</div>
                </TableCell>
                <TableCell>{{ formatCredits(plan.base_monthly_credits || plan.monthly_credits) }}</TableCell>
                <TableCell>{{ effectivePlanCredits(plan) }}</TableCell>
                <TableCell>{{ plan.price_amount }} {{ plan.price_currency }} / 月</TableCell>
                <TableCell class="text-right">
                  <input
                    :checked="plan.product_enabled"
                    type="checkbox"
                    class="size-4"
                    @change="togglePlatformPlan(plan.plan_code || plan.slug, ($event.target as HTMLInputElement).checked)"
                  />
                </TableCell>
              </TableRow>
              <TableRow v-if="!membershipPlansForDisplay().length">
                <TableCell colspan="5" class="h-20 text-center text-slate-500">暂无平台会员套餐</TableCell>
              </TableRow>
            </TableBody>
          </Table>
        </CardContent>
      </Card>

      <Card>
        <CardHeader class="gap-3 sm:flex-row sm:items-center sm:justify-between">
          <CardTitle class="flex items-center gap-2 text-base"><PackagePlus class="size-4" />套餐管理</CardTitle>
          <div class="flex items-center gap-3">
            <label class="flex items-center gap-2 text-sm text-slate-600">
              <input :checked="productPackages?.config.inherit_platform_packages" type="checkbox" class="size-4" @change="savePackageInheritance(($event.target as HTMLInputElement).checked)" />
              继承平台套餐
            </label>
            <Button size="sm" @click="openPackageDialog">
              <PackagePlus class="size-4" />
              新建产品套餐
            </Button>
          </div>
        </CardHeader>
        <CardContent>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>套餐</TableHead>
                <TableHead>来源</TableHead>
                <TableHead>价格</TableHead>
                <TableHead>权益</TableHead>
                <TableHead>状态</TableHead>
                <TableHead class="text-right">产品启用</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              <TableRow v-for="pkg in productPackages?.packages || []" :key="pkg.id">
                <TableCell>
                  <div class="font-medium text-slate-900">{{ pkg.name }}</div>
                  <div class="text-xs text-slate-500">{{ pkg.description }}</div>
                </TableCell>
                <TableCell>{{ pkg.source === 'platform' ? '平台继承' : '产品专属' }}</TableCell>
                <TableCell>{{ pkg.price_amount }} {{ pkg.price_currency }}</TableCell>
                <TableCell>{{ pkg.credit_amount }} 积分 / {{ pkg.request_count }} 次</TableCell>
                <TableCell><Badge :variant="pkg.is_active ? 'default' : 'secondary'">{{ pkg.is_active ? '启用' : '停用' }}</Badge></TableCell>
                <TableCell class="text-right">
                  <input
                    :checked="pkg.product_enabled"
                    :disabled="pkg.source === 'product'"
                    type="checkbox"
                    class="size-4"
                    @change="togglePlatformPackage(pkg.id, ($event.target as HTMLInputElement).checked)"
                  />
                </TableCell>
              </TableRow>
              <TableRow v-if="!(productPackages?.packages || []).length">
                <TableCell colspan="6" class="h-20 text-center text-slate-500">暂无套餐</TableCell>
              </TableRow>
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </section>

    <section v-if="activeTab === 'commerce' && product?.enabled_capabilities?.payment" class="space-y-5">
      <Card>
        <CardHeader class="gap-3 sm:flex-row sm:items-center sm:justify-between">
          <CardTitle class="flex items-center gap-2 text-base"><CreditCard class="size-4" />支付设置</CardTitle>
          <label class="flex items-center gap-2 text-sm text-slate-600">
            <input :checked="productPayment?.config.inherit_platform_payment" type="checkbox" class="size-4" @change="savePaymentInheritance(($event.target as HTMLInputElement).checked)" />
            继承平台支付渠道
          </label>
        </CardHeader>
        <CardContent class="space-y-3">
          <div
            v-for="provider in paymentProvidersForDisplay()"
            :key="provider.key"
            class="flex flex-col gap-3 rounded border border-slate-200 px-3 py-3 text-sm sm:flex-row sm:items-center sm:justify-between"
          >
            <div>
              <div class="font-medium text-slate-900">{{ provider.label }}</div>
              <div class="mt-1 text-xs text-slate-500">{{ provider.source }}</div>
            </div>
            <div class="flex items-center gap-3">
              <Badge :variant="provider.available ? 'default' : 'outline'">
                {{ provider.available ? '可支付' : '配置未完整' }}
              </Badge>
              <label class="flex items-center gap-2 text-slate-600">
                <span class="text-xs">产品启用</span>
                <input
                  :checked="provider.product_enabled"
                  type="checkbox"
                  class="size-4"
                  @change="togglePaymentProvider(provider.key, ($event.target as HTMLInputElement).checked)"
                />
              </label>
            </div>
          </div>
          <div v-if="!paymentProvidersForDisplay().length" class="text-sm text-slate-500">系统设置尚未启用支付渠道。</div>
        </CardContent>
      </Card>
    </section>

    <section v-if="activeTab === 'domains'" class="space-y-5">
      <div class="grid gap-5 xl:grid-cols-[minmax(0,1fr)_420px]">
        <Card>
          <CardHeader class="gap-3 sm:flex-row sm:items-center sm:justify-between">
            <CardTitle class="flex items-center gap-2 text-base"><Globe2 class="size-4" />产品访问域名</CardTitle>
          </CardHeader>
          <CardContent class="space-y-4">
            <div class="rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-600">
              产品用户请从产品域名访问登录页。开发环境可用 <span class="font-medium text-slate-900">{{ product?.slug }}.soloapi.local</span> 模拟；生产环境只接受这里绑定并启用的真实域名。
            </div>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>域名</TableHead>
                  <TableHead>类型</TableHead>
                  <TableHead>DNS</TableHead>
                  <TableHead>状态</TableHead>
                  <TableHead class="text-right">操作</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                <TableRow v-for="domain in productDomains" :key="domain.id">
                  <TableCell>
                    <div class="font-medium text-slate-900">{{ domain.domain }}</div>
                    <div v-if="domain.is_primary" class="text-xs text-slate-500">主域名</div>
                  </TableCell>
                  <TableCell>{{ domainTypeLabel(domain) }}</TableCell>
                  <TableCell>{{ domain.dns_provider || 'manual' }}</TableCell>
                  <TableCell><Badge :variant="statusVariant(domain.status)">{{ domain.status }}</Badge></TableCell>
                  <TableCell class="text-right">
                    <Button v-if="!domain.is_primary" variant="ghost" size="sm" :disabled="actionId === `domain-${domain.id}`" @click="makeDomainPrimary(domain)">
                      设为主域名
                    </Button>
                    <Button variant="ghost" size="sm" :disabled="actionId === `domain-${domain.id}`" @click="removeProductDomain(domain)">
                      <Trash2 class="size-4" />
                    </Button>
                  </TableCell>
                </TableRow>
                <TableRow v-if="!productDomains.length">
                  <TableCell colspan="5" class="h-20 text-center text-slate-500">尚未绑定生产域名</TableCell>
                </TableRow>
              </TableBody>
            </Table>
          </CardContent>
        </Card>

        <Card>
          <CardHeader><CardTitle class="text-base">绑定域名</CardTitle></CardHeader>
          <CardContent class="space-y-4">
            <div class="grid gap-2">
              <Label>类型</Label>
              <select v-model="domainForm.domain_type" class="h-9 rounded-md border border-slate-200 bg-white px-3 text-sm" @change="syncDomainTypeDefaults">
                <option value="platform_subdomain">平台二级域名</option>
                <option value="managed_domain">托管域名</option>
                <option value="custom">自定义域名</option>
              </select>
            </div>
            <template v-if="domainForm.domain_type === 'platform_subdomain' || domainForm.domain_type === 'managed_domain'">
              <div class="grid gap-2">
                <Label>托管主域名</Label>
                <select v-model="domainForm.base_domain" :disabled="domainForm.domain_type === 'platform_subdomain'" class="h-9 rounded-md border border-slate-200 bg-white px-3 text-sm disabled:bg-slate-50" @change="syncDomainZoneProvider">
                  <option v-for="zone in (domainForm.domain_type === 'platform_subdomain' ? domainZones.filter((item) => item.domain === platformBaseDomain()) : managedDomainZones())" :key="`${zone.provider}-${zone.domain}`" :value="zone.domain">
                    {{ zone.domain }} / {{ zone.deployment_integration_name }}{{ zone.wildcard_ready ? ' / wildcard' : '' }}
                  </option>
                </select>
              </div>
              <div class="grid gap-2">
                <Label>产品前缀</Label>
                <div class="flex items-center gap-2">
                  <Input v-model="domainForm.subdomain_prefix" placeholder="tokenrouter" />
                  <span class="shrink-0 text-sm text-slate-500">.{{ domainForm.base_domain || 'soloapi.cloud' }}</span>
                </div>
              </div>
            </template>
            <div v-else class="grid gap-2">
              <Label>自定义域名</Label>
              <Input v-model="domainForm.custom_domain" placeholder="app.example.com" />
            </div>
            <Button class="w-full" :disabled="saving" @click="addProductDomainBinding">
              <LoaderCircle v-if="saving" class="size-4 animate-spin" />
              <Link2 v-else class="size-4" />
              绑定域名
            </Button>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader><CardTitle class="text-base">产品登录设置</CardTitle></CardHeader>
        <CardContent class="grid gap-5 xl:grid-cols-3">
          <div class="space-y-3 rounded border border-slate-200 px-3 py-3">
            <div class="font-medium text-slate-900">邮箱登录</div>
            <label class="flex items-center justify-between gap-3 text-sm text-slate-600">
              密码登录
              <input v-model="loginForm.email_login_enabled" type="checkbox" class="size-4" />
            </label>
            <label class="flex items-center justify-between gap-3 text-sm text-slate-600">
              邮箱验证码
              <input v-model="loginForm.email_code_login_enabled" type="checkbox" class="size-4" />
            </label>
            <label class="flex items-center justify-between gap-3 text-sm text-slate-600">
              允许注册
              <input v-model="loginForm.email_registration_enabled" type="checkbox" class="size-4" />
            </label>
          </div>
          <div class="space-y-3 rounded border border-slate-200 px-3 py-3">
            <label class="flex items-center justify-between gap-3 font-medium text-slate-900">
              Google
              <input v-model="loginForm.google.enabled" type="checkbox" class="size-4" />
            </label>
            <p class="text-xs leading-5 text-slate-500">使用平台统一的 SoloAPI Cloud Google OAuth 配置。</p>
            <p
              class="flex items-start gap-1.5 text-xs leading-5"
              :class="googlePlatformConfigured ? 'text-emerald-600' : 'text-amber-600'"
            >
              <CheckCircle2 v-if="googlePlatformConfigured" class="mt-0.5 size-3.5 shrink-0" />
              <AlertTriangle v-else class="mt-0.5 size-3.5 shrink-0" />
              <span>{{ googlePlatformStatusText }}</span>
            </p>
          </div>
          <div class="space-y-3 rounded border border-slate-200 px-3 py-3">
            <label class="flex items-center justify-between gap-3 font-medium text-slate-900">
              GitHub
              <input v-model="loginForm.github.enabled" type="checkbox" class="size-4" />
            </label>
            <p class="text-xs leading-5 text-slate-500">使用平台统一的 SoloAPI Cloud GitHub OAuth 配置。</p>
            <p
              class="flex items-start gap-1.5 text-xs leading-5"
              :class="githubPlatformConfigured ? 'text-emerald-600' : 'text-amber-600'"
            >
              <CheckCircle2 v-if="githubPlatformConfigured" class="mt-0.5 size-3.5 shrink-0" />
              <AlertTriangle v-else class="mt-0.5 size-3.5 shrink-0" />
              <span>{{ githubPlatformStatusText }}</span>
            </p>
          </div>
          <div class="xl:col-span-3">
            <Button :disabled="saving" @click="saveLoginSettings">
              <LoaderCircle v-if="saving" class="size-4 animate-spin" />
              <Save v-else class="size-4" />
              保存登录设置
            </Button>
          </div>
        </CardContent>
      </Card>
    </section>

    <section v-if="activeTab === 'versions'" class="space-y-5">
      <div class="grid gap-5 xl:grid-cols-[360px_minmax(0,1fr)]">
        <Card>
          <CardHeader><CardTitle class="text-base">保存配置版本</CardTitle></CardHeader>
          <CardContent class="space-y-4">
            <div class="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800">
              当前页面修改会先进入草稿；保存为配置版本并发布 Release 后，才会成为测试或正式配置。
            </div>
            <div class="grid gap-2">
              <Label>版本名称</Label>
              <Input v-model="configVersionName" placeholder="例如：新增导出任务" />
            </div>
            <Button :disabled="saving" class="w-full" @click="saveConfigVersion">
              <LoaderCircle v-if="saving" class="size-4 animate-spin" />
              <Save v-else class="size-4" />
              保存为配置版本
            </Button>
            <div class="space-y-2 border-t border-slate-200 pt-4 text-sm text-slate-600">
              <div class="flex justify-between">
                <span>当前草稿版本</span>
                <span class="font-medium text-slate-900">{{ currentConfig?.draft_config_version_id ? '已保存' : '未保存' }}</span>
              </div>
              <div class="flex justify-between">
                <span>测试 Release</span>
                <span class="font-medium text-slate-900">{{ currentConfig?.testing_release_id ? '已绑定' : '-' }}</span>
              </div>
              <div class="flex justify-between">
                <span>正式 Release</span>
                <span class="font-medium text-slate-900">{{ currentConfig?.live_release_id ? '已绑定' : '-' }}</span>
              </div>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader><CardTitle class="text-base">创建 Release</CardTitle></CardHeader>
          <CardContent class="grid gap-4 md:grid-cols-2">
            <div class="grid gap-2">
              <Label>Release 版本</Label>
              <Input v-model="releaseForm.version" placeholder="0.1.0" />
            </div>
            <div class="grid gap-2">
              <Label>配置版本</Label>
              <select v-model="releaseForm.config_version_id" class="h-9 rounded-md border border-slate-200 bg-white px-3 text-sm">
                <option value="">请选择配置版本</option>
                <option v-for="version in configVersions" :key="version.id" :value="version.id">
                  v{{ version.version }} / {{ version.name }}
                </option>
              </select>
            </div>
            <div class="grid gap-2">
              <Label>代码来源</Label>
              <select v-model="releaseForm.code_ref_type" class="h-9 rounded-md border border-slate-200 bg-white px-3 text-sm">
                <option value="manual">手动</option>
                <option value="commit">Commit</option>
                <option value="artifact">Artifact</option>
              </select>
            </div>
            <div class="grid gap-2">
              <Label>代码引用</Label>
              <Input v-model="releaseForm.code_ref" placeholder="commit sha / artifact id" />
            </div>
            <div class="grid gap-2 md:col-span-2">
              <Label>发布说明</Label>
              <Textarea v-model="releaseForm.release_notes" />
            </div>
            <div class="md:col-span-2">
              <Button :disabled="saving || !releaseForm.version || !releaseForm.config_version_id" @click="createReleaseForProduct">
                <LoaderCircle v-if="saving" class="size-4 animate-spin" />
                <PackagePlus v-else class="size-4" />
                创建 Release
              </Button>
            </div>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader><CardTitle class="text-base">配置版本</CardTitle></CardHeader>
        <CardContent>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>版本</TableHead>
                <TableHead>名称</TableHead>
                <TableHead>变更类型</TableHead>
                <TableHead>变更区块</TableHead>
                <TableHead>补丁</TableHead>
                <TableHead>哈希</TableHead>
                <TableHead>创建时间</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              <TableRow v-for="version in configVersions" :key="version.id">
                <TableCell class="font-medium text-slate-900">v{{ version.version }}</TableCell>
                <TableCell>{{ version.name }}</TableCell>
                <TableCell><Badge variant="outline">{{ version.change_type }}</Badge></TableCell>
                <TableCell>{{ version.diff_summary.changed_sections?.join(', ') || '-' }}</TableCell>
                <TableCell>
                  <Badge :variant="version.requires_code_patch ? 'destructive' : 'secondary'">
                    {{ version.requires_code_patch ? '需要' : '不需要' }}
                  </Badge>
                </TableCell>
                <TableCell class="font-mono text-xs">{{ shortHash(version.config_hash) }}</TableCell>
                <TableCell>{{ formatTime(version.created_at) }}</TableCell>
              </TableRow>
              <TableRow v-if="!configVersions.length">
                <TableCell colspan="7" class="h-20 text-center text-slate-500">暂无配置版本</TableCell>
              </TableRow>
            </TableBody>
          </Table>
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle class="text-base">Release</CardTitle></CardHeader>
        <CardContent>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>版本</TableHead>
                <TableHead>配置</TableHead>
                <TableHead>代码</TableHead>
                <TableHead>状态</TableHead>
                <TableHead>发布时间</TableHead>
                <TableHead class="text-right">操作</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              <TableRow v-for="release in releases" :key="release.id">
                <TableCell>
                  <div class="font-medium text-slate-900">{{ release.version }}</div>
                  <div class="text-xs text-slate-500">{{ release.release_notes || '-' }}</div>
                </TableCell>
                <TableCell>config v{{ release.config_version_number || '-' }}</TableCell>
                <TableCell>
                  <div>{{ release.code_ref_type }}</div>
                  <div class="font-mono text-xs text-slate-500">{{ release.code_ref || '-' }}</div>
                </TableCell>
                <TableCell><Badge :variant="releaseStatusVariant(release.status)">{{ release.status }}</Badge></TableCell>
                <TableCell>{{ formatTime(release.published_at || release.created_at) }}</TableCell>
                <TableCell class="text-right">
                  <div class="flex justify-end gap-2">
                    <Button variant="outline" size="sm" :disabled="!canPublishTesting(release) || actionId === `testing-${release.id}`" @click="publishRelease(release, 'testing')">测试</Button>
                    <Button variant="outline" size="sm" :disabled="!canPublishLive(release) || actionId === `live-${release.id}`" @click="publishRelease(release, 'live')">正式</Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      :disabled="!canRollbackTo(release) || actionId === `rollback-${release.id}`"
                      @click="rollbackLiveRelease(release)"
                    >
                      回滚
                    </Button>
                  </div>
                </TableCell>
              </TableRow>
              <TableRow v-if="!releases.length">
                <TableCell colspan="6" class="h-20 text-center text-slate-500">暂无 Release</TableCell>
              </TableRow>
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </section>

    <section v-if="activeTab === 'config'" class="max-w-3xl">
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

    <section v-if="activeTab === 'overview' && product?.enabled_capabilities?.database && isBuiltinProduct" class="max-w-4xl">
      <Card>
        <CardHeader>
          <CardTitle class="flex items-center gap-2 text-base">
            <CheckCircle2 class="size-4 text-emerald-600" />
            内置资源
          </CardTitle>
        </CardHeader>
        <CardContent class="space-y-4 text-sm text-slate-600">
          <div class="flex items-center justify-between rounded border border-slate-200 px-4 py-3">
            <div>
              <div class="font-medium text-slate-900">SoloAPI 内置网关</div>
              <div class="mt-1">TokenRouter 运行在 SoloAPI 平台内置网关中，不需要单独绑定部署环境。</div>
            </div>
            <Badge variant="default">已内置</Badge>
          </div>
          <div class="grid gap-3 md:grid-cols-3">
            <div class="rounded border border-slate-200 px-3 py-2">
              <div class="text-xs text-slate-500">模型能力</div>
              <div class="mt-1 font-medium text-slate-900">继承平台模型网关</div>
            </div>
            <div class="rounded border border-slate-200 px-3 py-2">
              <div class="text-xs text-slate-500">支付能力</div>
              <div class="mt-1 font-medium text-slate-900">继承平台支付配置</div>
            </div>
            <div class="rounded border border-slate-200 px-3 py-2">
              <div class="text-xs text-slate-500">套餐能力</div>
              <div class="mt-1 font-medium text-slate-900">支持产品专属套餐</div>
            </div>
          </div>
        </CardContent>
      </Card>
    </section>

    <section v-if="activeTab === 'overview' && product?.enabled_capabilities?.database && !isBuiltinProduct" class="grid gap-5 xl:grid-cols-[420px_minmax(0,1fr)]">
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

    <section v-if="activeTab === 'config'" class="max-w-4xl">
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

    <Dialog v-model:open="addUserDialogOpen">
      <DialogContent class="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>添加产品用户</DialogTitle>
          <DialogDescription>输入终端用户邮箱。若账号不存在，系统会创建普通用户账号并加入当前产品。</DialogDescription>
        </DialogHeader>
        <div class="grid gap-4">
          <div class="grid gap-2">
            <Label>邮箱</Label>
            <Input v-model="productUserEmail" type="email" placeholder="user@example.com" />
          </div>
          <div class="grid gap-2">
            <Label>显示名</Label>
            <Input v-model="productUserDisplayName" placeholder="可选" />
          </div>
        </div>
        <DialogFooter>
          <Button variant="secondary" @click="addUserDialogOpen = false">取消</Button>
          <Button :disabled="saving || !productUserEmail.trim()" @click="addSelectedProductUser">
            <LoaderCircle v-if="saving" class="size-4 animate-spin" />
            <UserPlus v-else class="size-4" />
            添加
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <Dialog v-model:open="resetPasswordDialogOpen">
      <DialogContent class="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>重置产品用户密码</DialogTitle>
          <DialogDescription>{{ selectedProductUser?.email || selectedProductUser?.username }}</DialogDescription>
        </DialogHeader>
        <div class="grid gap-2">
          <Label>新密码</Label>
          <Input v-model="resetPasswordForm.newPassword" type="password" placeholder="至少 8 位" />
        </div>
        <DialogFooter>
          <Button variant="secondary" @click="resetPasswordDialogOpen = false">取消</Button>
          <Button
            :disabled="!!actionId || resetPasswordForm.newPassword.trim().length < 8"
            @click="confirmResetProductUserPassword"
          >
            <LoaderCircle v-if="actionId.startsWith('reset-')" class="size-4 animate-spin" />
            <KeyRound v-else class="size-4" />
            重置密码
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <Dialog v-model:open="balanceDialogOpen">
      <DialogContent class="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>调整产品用户余额</DialogTitle>
          <DialogDescription>{{ selectedProductUser?.email || selectedProductUser?.username }}</DialogDescription>
        </DialogHeader>
        <div class="grid gap-4">
          <div class="grid gap-2">
            <Label>变动积分</Label>
            <Input v-model="balanceForm.amount" placeholder="例如 100000 或 -1000" />
          </div>
          <div class="grid gap-2">
            <Label>备注</Label>
            <Input v-model="balanceForm.description" placeholder="可选" />
          </div>
        </div>
        <DialogFooter>
          <Button variant="secondary" @click="balanceDialogOpen = false">取消</Button>
          <Button :disabled="!!actionId || !balanceForm.amount.trim()" @click="confirmAdjustProductUserBalance">
            <LoaderCircle v-if="actionId.startsWith('balance-')" class="size-4 animate-spin" />
            <WalletCards v-else class="size-4" />
            保存
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <Dialog v-model:open="packageDialogOpen">
      <DialogContent class="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>新建产品套餐</DialogTitle>
          <DialogDescription>产品专属套餐只在当前产品下可购买。</DialogDescription>
        </DialogHeader>
        <div class="grid gap-4 md:grid-cols-2">
          <div class="grid gap-2">
            <Label>套餐名称</Label>
            <Input v-model="packageForm.name" />
          </div>
          <div class="grid gap-2">
            <Label>发放内容</Label>
            <select v-model="packageForm.package_type" class="h-9 rounded-md border border-slate-200 bg-white px-3 text-sm">
              <option value="credit">积分</option>
              <option value="request_quota">请求次数</option>
              <option value="mixed">混合</option>
            </select>
          </div>
          <div class="grid gap-2">
            <Label>价格</Label>
            <Input v-model="packageForm.price_amount" />
          </div>
          <div class="grid gap-2">
            <Label>支付方式</Label>
            <select
              v-model="packageForm.payment_provider"
              class="h-9 rounded-md border border-slate-200 bg-white px-3 text-sm"
              @change="syncPackagePaymentCurrency"
            >
              <option
                v-for="provider in productPackagePaymentProviders()"
                :key="provider.key"
                :value="provider.key"
              >
                {{ provider.label }} / {{ provider.currency }}
              </option>
            </select>
          </div>
          <div class="grid gap-2">
            <Label>币种</Label>
            <Input v-model="packageForm.price_currency" readonly class="bg-slate-50 text-slate-600" />
          </div>
          <div class="grid gap-2">
            <Label>积分数量</Label>
            <Input v-model="packageForm.credit_amount" />
          </div>
          <div class="grid gap-2">
            <Label>请求次数</Label>
            <Input v-model.number="packageForm.request_count" type="number" />
          </div>
          <div class="grid gap-2">
            <Label>模型范围</Label>
            <Input v-model="packageForm.model_scope" />
          </div>
          <div class="grid gap-2">
            <Label>有效天数</Label>
            <Input :model-value="packageForm.valid_days ?? ''" type="number" @update:model-value="(value) => updatePackageValidDays(String(value))" />
          </div>
          <div class="grid gap-2 md:col-span-2">
            <Label>描述</Label>
            <Textarea v-model="packageForm.description" />
          </div>
        </div>
        <DialogFooter>
          <Button variant="secondary" @click="packageDialogOpen = false">取消</Button>
          <Button :disabled="saving" @click="createPackageForProduct">
            <LoaderCircle v-if="saving" class="size-4 animate-spin" />
            <PackagePlus v-else class="size-4" />
            创建套餐
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  </div>
</template>
