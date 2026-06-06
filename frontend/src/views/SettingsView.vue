<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  CreditCard,
  Database,
  Download,
  Gauge,
  LoaderCircle,
  RotateCcw,
  Trash2,
  Upload,
  Link,
  LogIn,
  Eye,
  EyeOff,
  Save,
  Play,
} from 'lucide-vue-next'
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Switch } from '@/components/ui/switch'
import { Label } from '@/components/ui/label'
import ConfirmDialog from '@/components/ConfirmDialog.vue'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import {
  listBackupPlans,
  listBackups,
  createBackupPlan,
  updateBackupPlan,
  deleteBackupPlan,
  runBackupPlan,
  testBackupPlan,
  listBackupPlanRecords,
  deleteBackup,
  deleteBackupRecord,
  restoreBackup,
  restoreBackupRecord,
  downloadBackup,
  downloadBackupRecord,
  downloadCurrentDatabase,
  uploadDatabaseBackup,
  getGatewaySettings,
  getPaymentSettings,
  getLoginSettings,
  testLoginEmailSettings,
  updateGatewaySettings,
  updatePaymentSettings,
  updateLoginSettings,
  type BackupRecord,
  type BackupPlan,
  type GatewaySettings,
  type PaymentSettings,
  type LoginSettings,
} from '@/lib/settings-api'
import {
  listDeploymentIntegrations,
  type DeploymentIntegration,
} from '@/lib/deployment-api'

const adminBaseUrl = useStorage('soloapi.admin.base-url', '')
const adminToken = useStorage('soloapi.admin.token', '')
const { t, locale } = useI18n()
const githubCallbackUrl = computed(() => loginSettings.value?.github_redirect_uri || `${window.location.origin}/auth/github-callback`)
const googleCallbackUrl = computed(() => loginSettings.value?.google_redirect_uri || `${window.location.origin}/auth/google-callback`)
const googleOauthClientUrl = 'https://console.cloud.google.com/apis/credentials/oauthclient'
const githubOauthClientUrl = 'https://github.com/settings/applications/new'
const resendApiKeyUrl = 'https://resend.com/api-keys'
const cloudflareDashboardUrl = 'https://dash.cloudflare.com/'
const edgeOneDashboardUrl = 'https://console.cloud.tencent.com/edgeone'

// ── Tab state ─────────────────────────────────────────────────────────────────
type SettingsTab = 'backup' | 'gateway' | 'cdn' | 'payment' | 'login'

const activeTab = ref<SettingsTab>('backup')

// ── Backup state ──────────────────────────────────────────────────────────────
const backupPlans = ref<BackupPlan[]>([])
const localBackupRecords = ref<BackupRecord[]>([])
const recordsByPlan = ref<Record<string, BackupRecord[]>>({})
const expandedPlanId = ref<string | null>(null)
const draftBackupPlan = ref<Partial<BackupPlan>>({
  name: 'Cloudflare R2 backup',
  enabled: true,
  target: 'r2',
  mode: 'auto',
  frequency: 'weekly',
  r2_bucket: 'soloapi-backups',
  r2_prefix: 'soloapi-backups',
  server_directory: '/var/backups/soloapi',
  retention_count: 7,
})
const savingBackupPlanId = ref<string | null>(null)
const testingBackupPlanId = ref<string | null>(null)
const runningBackupPlanId = ref<string | null>(null)
const deletingBackupPlanId = ref<string | null>(null)
const isLoading = ref(false)
const uploadInputRef = ref<HTMLInputElement | null>(null)
const isUploadingBackup = ref(false)
const isDownloadingCurrentDatabase = ref(false)
const deploymentIntegrations = ref<DeploymentIntegration[]>([])
const backupPlanTestResults = ref<Record<string, { type: 'success' | 'error'; message: string }>>({})
const restoringRecordId = ref<string | null>(null)
const downloadingRecordId = ref<string | null>(null)
const feedback = ref<{ type: 'success' | 'error'; message: string } | null>(null)

const restoreTarget = ref<BackupRecord | null>(null)
const isRestoring = ref(false)

const connection = computed(() => ({
  baseUrl: adminBaseUrl.value.trim(),
  token: adminToken.value.trim(),
}))

const backupTargetOptions = [
  { value: 'local', label: t('settings.backupTargetLocal') },
  { value: 'r2', label: t('settings.backupTargetR2') },
  { value: 'server', label: t('settings.backupTargetServer') },
]

const planFrequencyOptions = [
  { value: 'manual', label: t('settings.manual') },
  { value: 'daily', label: t('settings.daily') },
  { value: 'weekly', label: t('settings.weekly') },
  { value: 'monthly', label: t('settings.monthly') },
]

const healthyCloudflareIntegrations = computed(() =>
  deploymentIntegrations.value.filter((item) => item.provider === 'cloudflare' && item.status === 'healthy'),
)

const healthyServerIntegrations = computed(() =>
  deploymentIntegrations.value.filter((item) => item.provider === 'ssh' && item.status === 'healthy'),
)

function setFeedback(type: 'success' | 'error', message: string) {
  feedback.value = { type, message }
}

async function copyText(value: string, label: string) {
  try {
    await navigator.clipboard.writeText(value)
    setFeedback('success', `${label}已复制`)
  } catch {
    setFeedback('error', `${label}复制失败`)
  }
}

async function fetchAll() {
  isLoading.value = true
  feedback.value = null
  try {
    const [plans, localBackups, integrations] = await Promise.all([
      listBackupPlans(connection.value),
      listBackups(connection.value),
      listDeploymentIntegrations(connection.value),
    ])
    backupPlans.value = plans
    localBackupRecords.value = localBackups
    deploymentIntegrations.value = integrations
    if (expandedPlanId.value && plans.some((plan) => plan.id === expandedPlanId.value)) {
      await loadPlanRecords(expandedPlanId.value)
    }
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    isLoading.value = false
  }
}

function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}

async function loadPlanRecords(planId: string) {
  recordsByPlan.value = {
    ...recordsByPlan.value,
    [planId]: await listBackupPlanRecords(connection.value, planId),
  }
}

async function togglePlan(planId: string) {
  expandedPlanId.value = expandedPlanId.value === planId ? null : planId
  if (expandedPlanId.value) {
    await loadPlanRecords(planId)
  }
}

async function handleDownloadRecord(record: BackupRecord) {
  downloadingRecordId.value = record.id || record.filename
  feedback.value = null
  try {
    const blob = record.id
      ? await downloadBackupRecord(connection.value, record.id)
      : await downloadBackup(connection.value, record.filename)
    saveBlob(blob, record.filename)
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    downloadingRecordId.value = null
  }
}

async function handleDeleteRecord(record: BackupRecord) {
  feedback.value = null
  try {
    if (record.id) {
      await deleteBackupRecord(connection.value, record.id)
    } else {
      await deleteBackup(connection.value, record.filename)
    }
    setFeedback('success', t('settings.deleted'))
    if (record.plan_id) {
      await loadPlanRecords(record.plan_id)
    } else {
      localBackupRecords.value = await listBackups(connection.value)
    }
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  }
}

async function handleRestoreRecord(record: BackupRecord) {
  restoreTarget.value = record
}

async function confirmRestore() {
  if (!restoreTarget.value) return
  const record = restoreTarget.value
  isRestoring.value = true
  restoringRecordId.value = record.id || record.filename
  feedback.value = null
  try {
    const result = record.id
      ? await restoreBackupRecord(connection.value, record.id)
      : await restoreBackup(connection.value, record.filename)
    setFeedback('success', t('settings.restoreSuccess', {
      file: result.filename,
      backup: result.safety_backup?.filename || '-',
    }))
    restoreTarget.value = null
    await fetchAll()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    isRestoring.value = false
    restoringRecordId.value = null
  }
}

async function handleDownloadCurrentDatabase() {
  isDownloadingCurrentDatabase.value = true
  feedback.value = null
  try {
    const blob = await downloadCurrentDatabase(connection.value)
    saveBlob(blob, `soloapi_backup_${new Date().toISOString().slice(0, 10)}.json`)
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    isDownloadingCurrentDatabase.value = false
  }
}

function triggerBackupUpload() {
  uploadInputRef.value?.click()
}

async function handleUploadBackup(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  isUploadingBackup.value = true
  feedback.value = null
  try {
    const result = await uploadDatabaseBackup(connection.value, file)
    setFeedback('success', t('settings.uploadSuccess', { file: result.filename }))
    localBackupRecords.value = await listBackups(connection.value)
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    isUploadingBackup.value = false
    input.value = ''
  }
}

function formatTime(ts: number | null | undefined): string {
  if (!ts) return '—'
  return new Date(ts * 1000).toLocaleString(locale.value)
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

onMounted(fetchAll)

// ── Connection config ─────────────────────────────────────────────────────────
const pendingBaseUrl = ref(adminBaseUrl.value)
const showToken = ref(false)
const isTesting = ref(false)
const testResult = ref<{ ok: boolean; msg: string } | null>(null)

function saveBaseUrl() {
  adminBaseUrl.value = pendingBaseUrl.value.trim().replace(/\/+$/, '')
  testResult.value = null
  setFeedback('success', t('settings.urlSaved'))
}

async function testConnection() {
  isTesting.value = true
  testResult.value = null
  const base = pendingBaseUrl.value.trim().replace(/\/+$/, '') || window.location.origin
  try {
    const r = await fetch(`${base}/health`, { signal: AbortSignal.timeout(6000) })
    if (r.ok) {
      testResult.value = { ok: true, msg: t('settings.testOk') }
    } else {
      testResult.value = { ok: false, msg: t('settings.testFailed', { msg: `HTTP ${r.status}` }) }
    }
  } catch (e) {
    testResult.value = { ok: false, msg: t('settings.testFailed', { msg: e instanceof Error ? e.message : String(e) }) }
  } finally {
    isTesting.value = false
  }
}

// ── Gateway settings state ────────────────────────────────────────────────────
const gwSettings = ref<GatewaySettings | null>(null)
const gwLoading = ref(false)
const gwSaving = ref(false)
const gwFieldsUpdated = ref<string[]>([])

async function fetchGwSettings() {
  gwLoading.value = true
  try {
    gwSettings.value = await getGatewaySettings(connection.value)
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    gwLoading.value = false
  }
}

async function saveGwSettings() {
  if (!gwSettings.value) return
  gwSaving.value = true
  feedback.value = null
  try {
    const gatewayPayload = { ...gwSettings.value } as Partial<GatewaySettings> & Record<string, unknown>
    delete gatewayPayload.mbd_enabled
    delete gatewayPayload.mbd_app_id
    delete gatewayPayload.mbd_app_key
    const result = await updateGatewaySettings(connection.value, gatewayPayload)
    gwFieldsUpdated.value = result.fields_updated
    setFeedback('success', t('settings.gatewaySaved'))
    setTimeout(() => gwFieldsUpdated.value = [], 3000)
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    gwSaving.value = false
  }
}

const cdnProviderName = computed(() => gwSettings.value?.cdn_provider === 'edgeone' ? 'EdgeOne' : 'Cloudflare')
const cdnDashboardUrl = computed(() => gwSettings.value?.cdn_provider === 'edgeone' ? edgeOneDashboardUrl : cloudflareDashboardUrl)
const cdnOrigin = computed(() => gwSettings.value?.cdn_origin_host?.trim() || '<服务器公网 IP 或 origin 域名>')
const cdnPrimaryDomain = computed(() => gwSettings.value?.cdn_primary_domain?.trim() || 'soloapi.cloud')
const cdnWildcardDomain = computed(() => gwSettings.value?.cdn_wildcard_domain?.trim() || '*.soloapi.cloud')
const cdnStaticPaths = '/assets/*, /favicon.ico, /favicon.svg, /manifest.webmanifest, 图片/CSS/JS/字体'
const cdnBypassPaths = '/api/*, /auth/*, /v1/*, /v1beta/*, /admin/*, /health, /docs, /openapi.json'
const cdnConfigText = computed(() => {
  const origin = cdnOrigin.value
  const primary = cdnPrimaryDomain.value
  const wildcard = cdnWildcardDomain.value
  if (gwSettings.value?.cdn_provider === 'edgeone') {
    return [
      'EdgeOne CDN 配置',
      '',
      '加速域名：',
      `- ${primary}`,
      `- ${wildcard}`,
      '',
      '源站：',
      `- 源站地址：${origin}`,
      '- 回源协议：HTTPS',
      '- 回源端口：443',
      '- 回源 Host：跟随客户端请求 Host',
      '',
      '缓存规则：',
      `- 静态资源长缓存：${cdnStaticPaths}`,
      `- 不缓存动态请求：${cdnBypassPaths}`,
      '- /v1/* 和 /v1beta/* 关闭缓存，避免影响模型流式输出',
      '',
      '自定义域名：',
      '- 默认可直连 Caddy；需要 CDN 时，再添加为 EdgeOne 加速域名或按 EdgeOne 泛域名策略接入。',
    ].join('\n')
  }
  return [
    'Cloudflare CDN 配置',
    '',
    'DNS：',
    `- A @ ${origin} Proxied`,
    `- A * ${origin} Proxied`,
    `- 或 CNAME @ ${origin} Proxied`,
    `- 或 CNAME * ${origin} Proxied`,
    '',
    '域名：',
    `- 平台主域名：${primary}`,
    `- 产品泛域名：${wildcard}`,
    '',
    'SSL/TLS：',
    '- 优先 Full strict；首次证书不稳定时可先用 Full 跑通，再切 Full strict。',
    '',
    'Cache Rules：',
    `- 缓存静态资源：${cdnStaticPaths}`,
    `- Bypass Cache：${cdnBypassPaths}`,
    '- /v1/* 和 /v1beta/* 禁止缓存，避免影响 streaming。',
    '',
    'Origin Rules：',
    '- 不要配置 Host Header override，必须保留用户访问域名回源。',
  ].join('\n')
})

function integrationLabel(integration: DeploymentIntegration): string {
  if (integration.provider === 'cloudflare') {
    const accountName = typeof integration.public_config?.account_name === 'string' ? integration.public_config.account_name : ''
    const accountId = typeof integration.public_config?.account_id === 'string' ? integration.public_config.account_id : ''
    return accountName || `${integration.name}${accountId ? ` (${accountId.slice(0, 8)})` : ''}`
  }
  if (integration.provider === 'ssh') {
    const host = typeof integration.public_config?.host === 'string' ? integration.public_config.host : ''
    const port = typeof integration.public_config?.port === 'number' ? integration.public_config.port : ''
    return host ? `${integration.name} (${host}${port ? `:${port}` : ''})` : integration.name
  }
  return integration.name
}

function backupPlanPayload(plan: Partial<BackupPlan>): Partial<BackupPlan> {
  return {
    name: plan.name || '',
    enabled: plan.enabled ?? true,
    target: plan.target || 'r2',
    mode: plan.mode || 'auto',
    frequency: plan.frequency || 'weekly',
    cloudflare_integration_id: plan.cloudflare_integration_id || '',
    server_integration_id: plan.server_integration_id || '',
    server_directory: plan.server_directory || '',
    r2_account_id: plan.r2_account_id || '',
    r2_bucket: plan.r2_bucket || 'soloapi-backups',
    r2_access_key_id: plan.r2_access_key_id || '',
    r2_secret_access_key: plan.r2_secret_access_key || '',
    r2_endpoint_url: plan.r2_endpoint_url || '',
    r2_prefix: plan.r2_prefix || 'soloapi-backups',
    retention_count: plan.retention_count || 7,
  }
}

async function createPlan() {
  savingBackupPlanId.value = 'new'
  feedback.value = null
  try {
    const plan = await createBackupPlan(connection.value, backupPlanPayload(draftBackupPlan.value))
    recordsByPlan.value = { ...recordsByPlan.value, [plan.id]: [] }
    setFeedback('success', t('settings.backupPlanCreated'))
    await fetchAll()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    savingBackupPlanId.value = null
  }
}

async function savePlan(plan: BackupPlan) {
  savingBackupPlanId.value = plan.id
  feedback.value = null
  try {
    await updateBackupPlan(connection.value, plan.id, backupPlanPayload(plan))
    setFeedback('success', t('settings.backupPlanSaved'))
    await fetchAll()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    savingBackupPlanId.value = null
  }
}

async function setPlanEnabled(plan: BackupPlan, enabled: boolean) {
  const previous = plan.enabled
  plan.enabled = enabled
  savingBackupPlanId.value = plan.id
  feedback.value = null
  try {
    await updateBackupPlan(connection.value, plan.id, backupPlanPayload(plan))
    setFeedback('success', t('settings.backupPlanSaved'))
    await fetchAll()
  } catch (error) {
    plan.enabled = previous
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    savingBackupPlanId.value = null
  }
}

async function testPlan(plan: BackupPlan) {
  testingBackupPlanId.value = plan.id
  feedback.value = null
  const { [plan.id]: _current, ...rest } = backupPlanTestResults.value
  backupPlanTestResults.value = rest
  try {
    await updateBackupPlan(connection.value, plan.id, backupPlanPayload(plan))
    const result = await testBackupPlan(connection.value, plan.id)
    backupPlanTestResults.value = {
      ...backupPlanTestResults.value,
      [plan.id]: { type: 'success', message: t('settings.backupPlanTestOk', { key: result.key || '-' }) },
    }
    setFeedback('success', t('settings.backupPlanTestOk', { key: result.key || '-' }))
    await fetchAll()
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error)
    backupPlanTestResults.value = {
      ...backupPlanTestResults.value,
      [plan.id]: { type: 'error', message },
    }
    setFeedback('error', message)
  } finally {
    testingBackupPlanId.value = null
  }
}

async function runPlan(plan: BackupPlan) {
  runningBackupPlanId.value = plan.id
  feedback.value = null
  try {
    await updateBackupPlan(connection.value, plan.id, backupPlanPayload(plan))
    const result = await runBackupPlan(connection.value, plan.id)
    const remote = result.remote_uploaded ? ` (${result.remote_key})` : result.remote_error ? ` (${result.remote_error})` : ''
    setFeedback('success', `${t('settings.backupSuccess', { file: result.filename })}${remote}`)
    expandedPlanId.value = plan.id
    await fetchAll()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    runningBackupPlanId.value = null
  }
}

async function removePlan(plan: BackupPlan) {
  deletingBackupPlanId.value = plan.id
  feedback.value = null
  try {
    await deleteBackupPlan(connection.value, plan.id)
    setFeedback('success', t('settings.backupPlanDeleted'))
    await fetchAll()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    deletingBackupPlanId.value = null
  }
}

// ── Payment settings state ───────────────────────────────────────────────────
type PaymentSection = 'mbd' | 'paddle' | 'stripe' | 'alipay' | 'wechat'

const paymentSettings = ref<PaymentSettings | null>(null)
const paymentLoading = ref(false)
const paymentSaving = ref(false)
const activePaymentSection = ref<PaymentSection | null>(null)
const showMbdKey = ref(false)
const showPaddleApiKey = ref(false)
const showPaddleWebhookSecret = ref(false)
const showStripeSecretKey = ref(false)
const showStripeWebhookSecret = ref(false)
const showAlipayPrivateKey = ref(false)
const showAlipayPublicKey = ref(false)
const showWechatApiKey = ref(false)
const showWechatPrivateKey = ref(false)
const showWechatPlatformPublicKey = ref(false)
const showGithubClientSecret = ref(false)
const showGoogleClientSecret = ref(false)
const showResendApiKey = ref(false)

async function fetchPaymentSettings() {
  paymentLoading.value = true
  try {
    paymentSettings.value = await getPaymentSettings(connection.value)
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    paymentLoading.value = false
  }
}

async function savePaymentSettings() {
  if (!paymentSettings.value) return
  paymentSaving.value = true
  feedback.value = null
  try {
    paymentSettings.value = await updatePaymentSettings(connection.value, paymentSettings.value)
    setFeedback('success', t('settings.paymentSaved'))
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    paymentSaving.value = false
  }
}

function togglePaymentSection(section: PaymentSection) {
  activePaymentSection.value = activePaymentSection.value === section ? null : section
}

// Login settings state
const loginSettings = ref<LoginSettings | null>(null)
const loginLoading = ref(false)
const loginSaving = ref(false)
const loginTestEmailRecipient = ref('')
const loginTestingEmail = ref(false)

function isMaskedSecret(value: string | null | undefined): boolean {
  const stripped = (value || '').trim()
  return stripped.startsWith('****') || (!!stripped && [...stripped].every((char) => char === '*' || char === '•' || char === '●'))
}

function cleanLoginSecretInputs(settings: LoginSettings): LoginSettings {
  return {
    ...settings,
    resend_api_key: isMaskedSecret(settings.resend_api_key) ? '' : settings.resend_api_key,
    google_client_secret: isMaskedSecret(settings.google_client_secret) ? '' : settings.google_client_secret,
    github_client_secret: isMaskedSecret(settings.github_client_secret) ? '' : settings.github_client_secret,
  }
}

async function fetchLoginSettings() {
  loginLoading.value = true
  try {
    loginSettings.value = cleanLoginSecretInputs(await getLoginSettings(connection.value))
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    loginLoading.value = false
  }
}

async function saveLoginSettings() {
  if (!loginSettings.value) return
  loginSaving.value = true
  feedback.value = null
  try {
    loginSettings.value = cleanLoginSecretInputs(await updateLoginSettings(connection.value, loginSettings.value))
    setFeedback('success', t('settings.loginSaved'))
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    loginSaving.value = false
  }
}

async function sendLoginTestEmail() {
  if (!loginSettings.value || !loginTestEmailRecipient.value.trim()) return
  loginTestingEmail.value = true
  try {
    await testLoginEmailSettings(connection.value, loginTestEmailRecipient.value.trim())
    setFeedback('success', t('settings.resendTestSent'))
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    loginTestingEmail.value = false
  }
}

// Load gateway settings when tab is activated
function onTabChange(tab: SettingsTab) {
  activeTab.value = tab
  if ((tab === 'gateway' || tab === 'cdn') && !gwSettings.value) {
    fetchGwSettings()
  }
  if (tab === 'payment' && !paymentSettings.value) {
    fetchPaymentSettings()
  }
  if (tab === 'login' && !loginSettings.value) {
    fetchLoginSettings()
  }
}
</script>

<template>
  <div class="space-y-5">
    <div>
      <h1 class="text-xl font-semibold tracking-tight">{{ t('settings.title') }}</h1>
      <p class="mt-0.5 text-sm text-muted-foreground">{{ t('settings.description') }}</p>
    </div>

    <!-- Tab switcher -->
    <div class="flex w-fit flex-wrap gap-1 rounded-lg bg-slate-100 p-1">
      <button
        :class="[
          'rounded-md px-4 py-1.5 text-sm font-medium transition-colors',
          activeTab === 'backup' ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500 hover:text-slate-700',
        ]"
        @click="onTabChange('backup')"
      >
        <Database class="inline size-3.5 mr-1.5" />
        {{ t('settings.backupTitle') }}
      </button>
      <button
        :class="[
          'rounded-md px-4 py-1.5 text-sm font-medium transition-colors',
          activeTab === 'cdn' ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500 hover:text-slate-700',
        ]"
        @click="onTabChange('cdn')"
      >
        <Gauge class="inline size-3.5 mr-1.5" />
        CDN 加速
      </button>
      <button
        :class="[
          'rounded-md px-4 py-1.5 text-sm font-medium transition-colors',
          activeTab === 'payment' ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500 hover:text-slate-700',
        ]"
        @click="onTabChange('payment')"
      >
        <CreditCard class="inline size-3.5 mr-1.5" />
        {{ t('settings.paymentTitle') }}
      </button>
      <button
        :class="[
          'rounded-md px-4 py-1.5 text-sm font-medium transition-colors',
          activeTab === 'login' ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500 hover:text-slate-700',
        ]"
        @click="onTabChange('login')"
      >
        <LogIn class="inline size-3.5 mr-1.5" />
        {{ t('settings.loginTitle') }}
      </button>
    </div>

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

    <!-- ─── Backup tab ─────────────────────────────────────────────────────── -->
    <template v-if="activeTab === 'backup'">
      <!-- Connection config card -->
      <Card class="border-border/60 shadow-sm">
        <CardHeader>
          <div class="flex items-center gap-2">
            <Link class="size-4 text-muted-foreground" />
            <CardTitle class="text-base font-medium">{{ t('settings.connectionTitle') }}</CardTitle>
          </div>
          <p class="text-sm text-muted-foreground">{{ t('settings.connectionDescription') }}</p>
        </CardHeader>
        <CardContent class="space-y-4">
          <div class="space-y-1.5">
            <label class="text-sm font-medium">{{ t('settings.backendUrl') }}</label>
            <div class="flex gap-2">
              <Input v-model="pendingBaseUrl" class="flex-1" :placeholder="t('settings.backendUrlPlaceholder')" @keydown.enter="saveBaseUrl" />
              <Button variant="outline" size="sm" @click="saveBaseUrl">{{ t('common.saveChanges') }}</Button>
              <Button variant="outline" size="sm" :disabled="isTesting" @click="testConnection">
                <LoaderCircle v-if="isTesting" class="mr-1.5 size-3.5 animate-spin" />
                {{ isTesting ? t('settings.testingConnection') : t('settings.testConnection') }}
              </Button>
            </div>
            <div v-if="testResult" :class="['mt-1 flex items-center gap-1.5 text-xs', testResult.ok ? 'text-emerald-600' : 'text-rose-600']">
              <CheckCircle2 v-if="testResult.ok" class="size-3.5" />
              <AlertTriangle v-else class="size-3.5" />
              {{ testResult.msg }}
            </div>
          </div>
          <div class="space-y-1.5">
            <label class="text-sm font-medium">{{ t('settings.adminToken') }}</label>
            <div class="flex items-center gap-2">
              <div class="flex-1 truncate rounded-md border border-border bg-muted/40 px-3 py-2 font-mono text-xs text-muted-foreground">
                <template v-if="adminToken">{{ showToken ? adminToken : adminToken.slice(0, 8) + '••••••••••••••••••••' }}</template>
                <span v-else class="text-slate-400">{{ t('settings.noToken') }}</span>
              </div>
              <Button v-if="adminToken" variant="ghost" size="sm" class="shrink-0" @click="showToken = !showToken">
                <Eye v-if="!showToken" class="size-4" />
                <EyeOff v-else class="size-4" />
              </Button>
            </div>
          </div>
        </CardContent>
      </Card>

      <!-- Local backup files -->
      <Card class="border-border/60 shadow-sm">
        <CardHeader>
          <div class="flex flex-wrap items-start justify-between gap-3">
            <div>
              <CardTitle class="text-base font-medium">{{ t('settings.backupList') }}</CardTitle>
              <p class="mt-1 text-sm text-muted-foreground">{{ t('settings.backupFilesDescription') }}</p>
            </div>
            <div class="flex flex-wrap items-center gap-2">
              <input
                ref="uploadInputRef"
                type="file"
                class="hidden"
                accept=".json,.json.gz,.gz"
                @change="handleUploadBackup"
              />
              <Button variant="outline" size="sm" :disabled="isDownloadingCurrentDatabase" @click="handleDownloadCurrentDatabase">
                <LoaderCircle v-if="isDownloadingCurrentDatabase" class="size-4 animate-spin" />
                <Download v-else class="size-4" />
                {{ t('settings.downloadDatabase') }}
              </Button>
              <Button variant="outline" size="sm" :disabled="isUploadingBackup" @click="triggerBackupUpload">
                <LoaderCircle v-if="isUploadingBackup" class="size-4 animate-spin" />
                <Upload v-else class="size-4" />
                {{ t('settings.uploadDatabase') }}
              </Button>
              <Button variant="outline" size="sm" :disabled="isLoading" @click="fetchAll">{{ t('common.refresh') }}</Button>
            </div>
          </div>
        </CardHeader>
        <CardContent>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{{ t('settings.filename') }}</TableHead>
                <TableHead>{{ t('settings.size') }}</TableHead>
                <TableHead>{{ t('common.createdAt') }}</TableHead>
                <TableHead>{{ t('settings.backupTarget') }}</TableHead>
                <TableHead>{{ t('common.actions') }}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              <TableRow v-for="record in localBackupRecords" :key="record.id || record.filename">
                <TableCell class="font-mono text-sm">{{ record.filename }}</TableCell>
                <TableCell class="text-sm">{{ formatSize(record.size_bytes) }}</TableCell>
                <TableCell class="text-sm text-muted-foreground">{{ formatTime(record.created_at) }}</TableCell>
                <TableCell class="text-sm text-muted-foreground">{{ record.target || 'local' }}</TableCell>
                <TableCell>
                  <div class="flex items-center gap-1">
                    <Button variant="ghost" size="sm" :disabled="downloadingRecordId === (record.id || record.filename) || restoringRecordId === (record.id || record.filename)" @click="handleDownloadRecord(record)">
                      <LoaderCircle v-if="downloadingRecordId === (record.id || record.filename)" class="size-4 animate-spin" />
                      <Download v-else class="size-4" />
                    </Button>
                    <Button variant="ghost" size="sm" :disabled="restoringRecordId === (record.id || record.filename)" @click="handleRestoreRecord(record)">
                      <LoaderCircle v-if="restoringRecordId === (record.id || record.filename)" class="size-4 animate-spin" />
                      <RotateCcw v-else class="size-4" />
                    </Button>
                    <Button variant="ghost" size="sm" class="text-rose-600" :disabled="restoringRecordId === (record.id || record.filename)" @click="handleDeleteRecord(record)">
                      <Trash2 class="size-4" />
                    </Button>
                  </div>
                </TableCell>
              </TableRow>
              <TableRow v-if="!localBackupRecords.length">
                <TableCell colspan="5" class="py-10 text-center text-sm text-muted-foreground">{{ t('settings.noBackups') }}</TableCell>
              </TableRow>
            </TableBody>
          </Table>
        </CardContent>
      </Card>

      <!-- Backup plans -->
      <Card class="border-border/60 shadow-sm">
        <CardHeader>
          <div class="flex flex-wrap items-start justify-between gap-3">
            <div>
              <CardTitle class="text-base font-medium">{{ t('settings.backupPlansTitle') }}</CardTitle>
              <p class="mt-1 text-sm text-muted-foreground">{{ t('settings.backupPlansDescription') }}</p>
            </div>
          </div>
        </CardHeader>
        <CardContent class="space-y-4">
          <div class="rounded-md border border-border p-4">
            <div class="grid gap-3 md:grid-cols-3">
              <div class="space-y-2">
                <Label>{{ t('settings.backupPlanName') }}</Label>
                <Input v-model="draftBackupPlan.name" placeholder="Cloudflare R2 backup" />
              </div>
              <div class="space-y-2">
                <Label>{{ t('settings.backupTarget') }}</Label>
                <Select v-model="draftBackupPlan.target">
                  <SelectTrigger><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem v-for="opt in backupTargetOptions" :key="opt.value" :value="opt.value">{{ opt.label }}</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div class="space-y-2">
                <Label>{{ t('settings.frequency') }}</Label>
                <Select v-model="draftBackupPlan.frequency">
                  <SelectTrigger><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem v-for="opt in planFrequencyOptions" :key="opt.value" :value="opt.value">{{ opt.label }}</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div class="space-y-2">
                <Label>{{ t('settings.retentionCount') }}</Label>
                <Input v-model.number="draftBackupPlan.retention_count" type="number" min="1" max="365" />
              </div>
              <div v-if="draftBackupPlan.target === 'r2'" class="space-y-2">
                <Label>{{ t('settings.r2ProvisionMode') }}</Label>
                <Select v-model="draftBackupPlan.mode">
                  <SelectTrigger><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="auto">{{ t('settings.r2AutoMode') }}</SelectItem>
                    <SelectItem value="manual">{{ t('settings.r2ManualMode') }}</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div v-if="draftBackupPlan.target === 'r2'" class="space-y-2">
                <Label>{{ t('settings.cloudflareIntegration') }}</Label>
                <Select v-model="draftBackupPlan.cloudflare_integration_id">
                  <SelectTrigger><SelectValue :placeholder="t('settings.selectCloudflareIntegration')" /></SelectTrigger>
                  <SelectContent>
                    <SelectItem v-for="item in healthyCloudflareIntegrations" :key="item.id" :value="item.id">{{ integrationLabel(item) }}</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div v-if="draftBackupPlan.target === 'r2'" class="space-y-2">
                <Label>{{ t('settings.r2Bucket') }}</Label>
                <Input v-model="draftBackupPlan.r2_bucket" class="font-mono text-xs" placeholder="soloapi-backups" />
              </div>
              <div v-if="draftBackupPlan.target === 'server'" class="space-y-2">
                <Label>{{ t('settings.serverIntegration') }}</Label>
                <Select v-model="draftBackupPlan.server_integration_id">
                  <SelectTrigger><SelectValue :placeholder="t('settings.selectServerIntegration')" /></SelectTrigger>
                  <SelectContent>
                    <SelectItem v-for="item in healthyServerIntegrations" :key="item.id" :value="item.id">{{ integrationLabel(item) }}</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div v-if="draftBackupPlan.target === 'server'" class="space-y-2 md:col-span-2">
                <Label>{{ t('settings.serverBackupDirectory') }}</Label>
                <Input v-model="draftBackupPlan.server_directory" class="font-mono text-xs" placeholder="/var/backups/soloapi" />
              </div>
            </div>
            <div class="mt-3 flex items-center justify-between gap-3">
              <p class="text-xs text-muted-foreground">{{ t('settings.r2ProvisionNote') }}</p>
              <Button :disabled="savingBackupPlanId === 'new'" @click="createPlan">
                <LoaderCircle v-if="savingBackupPlanId === 'new'" class="mr-2 size-4 animate-spin" />
                <Save v-else class="mr-2 size-4" />
                {{ t('settings.createBackupPlan') }}
              </Button>
            </div>
          </div>

          <div class="space-y-3">
            <div v-for="plan in backupPlans" :key="plan.id" class="rounded-md border border-border p-4">
              <div class="flex flex-wrap items-center justify-between gap-3">
                <div class="min-w-0">
                  <div class="flex flex-wrap items-center gap-2">
                    <button class="text-left text-sm font-medium text-foreground hover:text-primary" @click="togglePlan(plan.id)">
                      {{ plan.name }}
                    </button>
                    <span class="rounded-md bg-muted px-2 py-0.5 text-xs text-muted-foreground">
                      {{ backupTargetOptions.find((item) => item.value === plan.target)?.label }}
                    </span>
                    <span class="rounded-md bg-muted px-2 py-0.5 text-xs text-muted-foreground">
                      {{ planFrequencyOptions.find((item) => item.value === plan.frequency)?.label }}
                    </span>
                    <span class="rounded-md bg-muted px-2 py-0.5 text-xs text-muted-foreground">
                      {{ t('settings.retentionShort', { count: plan.retention_count }) }}
                    </span>
                  </div>
                  <div class="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
                    <span>{{ t('settings.lastBackup') }}: {{ formatTime(plan.last_run_at) }}</span>
                    <span>{{ t('settings.nextBackup') }}: {{ formatTime(plan.next_run_at) }}</span>
                    <span v-if="plan.last_upload_key" class="font-mono">{{ plan.last_upload_key }}</span>
                    <span v-if="plan.last_error" class="text-rose-600">{{ plan.last_error }}</span>
                  </div>
                </div>
                <div class="flex flex-wrap items-center gap-2">
                  <div class="flex items-center gap-2 rounded-md border border-border px-2.5 py-1.5">
                    <Switch
                      :model-value="plan.enabled"
                      :disabled="savingBackupPlanId === plan.id"
                      @update:model-value="setPlanEnabled(plan, $event)"
                    />
                    <span class="text-xs text-muted-foreground">{{ plan.enabled ? t('settings.enabled') : t('settings.disabled') }}</span>
                  </div>
                  <Button size="sm" variant="outline" @click="togglePlan(plan.id)">
                    {{ expandedPlanId === plan.id ? t('settings.collapsePlan') : t('settings.expandPlan') }}
                  </Button>
                  <Button size="sm" variant="outline" :disabled="runningBackupPlanId === plan.id" @click="runPlan(plan)">
                    <LoaderCircle v-if="runningBackupPlanId === plan.id" class="mr-2 size-4 animate-spin" />
                    <Play v-else class="mr-2 size-4" />{{ t('settings.runBackupPlan') }}
                  </Button>
                </div>
              </div>

              <div v-if="expandedPlanId === plan.id" class="mt-4 space-y-4 border-t border-border pt-4">
                <div class="grid gap-3 md:grid-cols-4">
                  <div class="space-y-2">
                    <Label>{{ t('settings.backupPlanName') }}</Label>
                    <Input v-model="plan.name" />
                  </div>
                  <div class="space-y-2">
                    <Label>{{ t('settings.backupTarget') }}</Label>
                    <Select v-model="plan.target">
                      <SelectTrigger><SelectValue /></SelectTrigger>
                      <SelectContent>
                        <SelectItem v-for="opt in backupTargetOptions" :key="opt.value" :value="opt.value">{{ opt.label }}</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                  <div class="space-y-2">
                    <Label>{{ t('settings.frequency') }}</Label>
                    <Select v-model="plan.frequency">
                      <SelectTrigger><SelectValue /></SelectTrigger>
                      <SelectContent>
                        <SelectItem v-for="opt in planFrequencyOptions" :key="opt.value" :value="opt.value">{{ opt.label }}</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                  <div class="space-y-2">
                    <Label>{{ t('settings.retentionCount') }}</Label>
                    <Input v-model.number="plan.retention_count" type="number" min="1" max="365" />
                  </div>
                  <div v-if="plan.target === 'r2'" class="space-y-2">
                    <Label>{{ t('settings.r2ProvisionMode') }}</Label>
                    <Select v-model="plan.mode">
                      <SelectTrigger><SelectValue /></SelectTrigger>
                      <SelectContent>
                        <SelectItem value="auto">{{ t('settings.r2AutoMode') }}</SelectItem>
                        <SelectItem value="manual">{{ t('settings.r2ManualMode') }}</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                  <div v-if="plan.target === 'r2'" class="space-y-2">
                    <Label>{{ t('settings.cloudflareIntegration') }}</Label>
                    <Select v-model="plan.cloudflare_integration_id">
                      <SelectTrigger><SelectValue :placeholder="t('settings.selectCloudflareIntegration')" /></SelectTrigger>
                      <SelectContent>
                        <SelectItem v-for="item in healthyCloudflareIntegrations" :key="item.id" :value="item.id">{{ integrationLabel(item) }}</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                  <div v-if="plan.target === 'r2'" class="space-y-2">
                    <Label>{{ t('settings.r2Bucket') }}</Label>
                    <Input v-model="plan.r2_bucket" class="font-mono text-xs" />
                  </div>
                  <div v-if="plan.target === 'r2'" class="space-y-2">
                    <Label>{{ t('settings.r2Prefix') }}</Label>
                    <Input v-model="plan.r2_prefix" class="font-mono text-xs" />
                  </div>
                  <template v-if="plan.target === 'r2' && plan.mode === 'manual'">
                    <div class="space-y-2">
                      <Label>{{ t('settings.r2AccessKeyId') }}</Label>
                      <Input v-model="plan.r2_access_key_id" class="font-mono text-xs" />
                    </div>
                    <div class="space-y-2">
                      <Label>{{ t('settings.r2SecretAccessKey') }}</Label>
                      <Input v-model="plan.r2_secret_access_key" type="password" class="font-mono text-xs" />
                    </div>
                  </template>
                  <div v-if="plan.target === 'server'" class="space-y-2">
                    <Label>{{ t('settings.serverIntegration') }}</Label>
                    <Select v-model="plan.server_integration_id">
                      <SelectTrigger><SelectValue :placeholder="t('settings.selectServerIntegration')" /></SelectTrigger>
                      <SelectContent>
                        <SelectItem v-for="item in healthyServerIntegrations" :key="item.id" :value="item.id">{{ integrationLabel(item) }}</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                  <div v-if="plan.target === 'server'" class="space-y-2 md:col-span-2">
                    <Label>{{ t('settings.serverBackupDirectory') }}</Label>
                    <Input v-model="plan.server_directory" class="font-mono text-xs" />
                  </div>
                </div>

                <div class="flex flex-wrap items-center gap-2">
                  <Button size="sm" :disabled="savingBackupPlanId === plan.id" @click="savePlan(plan)">
                    <LoaderCircle v-if="savingBackupPlanId === plan.id" class="mr-2 size-4 animate-spin" />
                    <Save v-else class="mr-2 size-4" />{{ t('common.saveChanges') }}
                  </Button>
                  <Button size="sm" variant="outline" :disabled="testingBackupPlanId === plan.id" @click="testPlan(plan)">
                    <LoaderCircle v-if="testingBackupPlanId === plan.id" class="mr-2 size-4 animate-spin" />
                    <CheckCircle2 v-else class="mr-2 size-4" />{{ t('settings.testBackupPlan') }}
                  </Button>
                  <Button size="sm" variant="ghost" class="text-rose-600" :disabled="deletingBackupPlanId === plan.id" @click="removePlan(plan)">
                    <LoaderCircle v-if="deletingBackupPlanId === plan.id" class="size-4 animate-spin" />
                    <Trash2 v-else class="size-4" />
                  </Button>
                </div>
                <div
                  v-if="backupPlanTestResults[plan.id]"
                  :class="[
                    'flex items-start gap-2 rounded-md border px-3 py-2 text-sm',
                    backupPlanTestResults[plan.id].type === 'success'
                      ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                      : 'border-rose-200 bg-rose-50 text-rose-800',
                  ]"
                >
                  <CheckCircle2 v-if="backupPlanTestResults[plan.id].type === 'success'" class="mt-0.5 size-4 shrink-0" />
                  <AlertTriangle v-else class="mt-0.5 size-4 shrink-0" />
                  <span class="break-all">{{ backupPlanTestResults[plan.id].message }}</span>
                </div>

                <div>
                  <div class="mb-2 flex items-center justify-between">
                    <h3 class="text-sm font-medium">{{ t('settings.backupHistory') }}</h3>
                    <Button size="sm" variant="outline" @click="loadPlanRecords(plan.id)">{{ t('common.refresh') }}</Button>
                  </div>
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead>{{ t('settings.filename') }}</TableHead>
                        <TableHead>{{ t('settings.size') }}</TableHead>
                        <TableHead>{{ t('common.createdAt') }}</TableHead>
                        <TableHead>{{ t('settings.remotePath') }}</TableHead>
                        <TableHead>{{ t('common.actions') }}</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      <TableRow v-for="record in recordsByPlan[plan.id] || []" :key="record.id || record.filename">
                        <TableCell class="font-mono text-sm">{{ record.filename }}</TableCell>
                        <TableCell class="text-sm">{{ formatSize(record.size_bytes) }}</TableCell>
                        <TableCell class="text-sm text-muted-foreground">{{ formatTime(record.created_at) }}</TableCell>
                        <TableCell class="max-w-xs truncate font-mono text-xs text-muted-foreground">{{ record.remote_key || '-' }}</TableCell>
                        <TableCell>
                          <div class="flex items-center gap-1">
                            <Button variant="ghost" size="sm" :disabled="downloadingRecordId === record.id || restoringRecordId === record.id" @click="handleDownloadRecord(record)">
                              <LoaderCircle v-if="downloadingRecordId === record.id" class="size-4 animate-spin" />
                              <Download v-else class="size-4" />
                            </Button>
                            <Button variant="ghost" size="sm" :disabled="restoringRecordId === record.id" @click="handleRestoreRecord(record)">
                              <LoaderCircle v-if="restoringRecordId === record.id" class="size-4 animate-spin" />
                              <RotateCcw v-else class="size-4" />
                            </Button>
                            <Button variant="ghost" size="sm" class="text-rose-600" :disabled="restoringRecordId === record.id" @click="handleDeleteRecord(record)">
                              <Trash2 class="size-4" />
                            </Button>
                          </div>
                        </TableCell>
                      </TableRow>
                      <TableRow v-if="!(recordsByPlan[plan.id] || []).length">
                        <TableCell colspan="5" class="py-10 text-center text-sm text-muted-foreground">{{ t('settings.noBackupHistory') }}</TableCell>
                      </TableRow>
                    </TableBody>
                  </Table>
                </div>
              </div>
            </div>
            <div v-if="!backupPlans.length" class="rounded-md border border-dashed border-border py-10 text-center text-sm text-muted-foreground">
              {{ t('settings.noBackupPlans') }}
            </div>
          </div>
        </CardContent>
      </Card>

    </template>

    <!-- ─── Gateway settings tab ────────────────────────────────────────────── -->
    <template v-if="activeTab === 'cdn'">
      <div v-if="gwLoading" class="py-20 text-center text-sm text-muted-foreground">
        <LoaderCircle class="mr-2 inline size-5 animate-spin" />{{ t('common.loading') }}
      </div>

      <div v-else-if="gwSettings" class="space-y-5">
        <Card class="border-border/60 shadow-sm">
          <CardHeader>
            <div class="flex flex-wrap items-center justify-between gap-3">
              <div class="flex items-center gap-2">
                <Gauge class="size-4 text-muted-foreground" />
                <CardTitle class="text-base font-medium">CDN 加速</CardTitle>
              </div>
              <Button as="a" variant="outline" size="sm" :href="cdnDashboardUrl" target="_blank" rel="noreferrer">
                <Link class="size-4" />
                直达 {{ cdnProviderName }} 配置
              </Button>
            </div>
            <p class="text-sm text-muted-foreground">
              CDN 只做反向代理、静态资源缓存和抗压；Caddy 继续作为唯一 origin 入口。
            </p>
          </CardHeader>
          <CardContent class="space-y-5">
            <div class="flex items-center justify-between">
              <Label>开启 CDN 加速</Label>
              <Switch v-model:model-value="gwSettings.cdn_enabled" />
            </div>
            <div class="grid gap-4 md:grid-cols-2">
              <div class="space-y-2">
                <Label>CDN 服务商</Label>
                <select v-model="gwSettings.cdn_provider" class="h-9 w-full rounded-md border border-slate-200 bg-white px-3 text-sm">
                  <option value="cloudflare">Cloudflare</option>
                  <option value="edgeone">EdgeOne</option>
                </select>
              </div>
              <div class="space-y-2">
                <Label>源站地址</Label>
                <Input v-model="gwSettings.cdn_origin_host" class="font-mono text-xs" placeholder="服务器公网 IP 或 origin.example.com" />
              </div>
              <div class="space-y-2">
                <Label>平台主域名</Label>
                <Input v-model="gwSettings.cdn_primary_domain" class="font-mono text-xs" placeholder="soloapi.cloud" />
              </div>
              <div class="space-y-2">
                <Label>产品泛域名</Label>
                <Input v-model="gwSettings.cdn_wildcard_domain" class="font-mono text-xs" placeholder="*.soloapi.cloud" />
              </div>
            </div>

            <div class="grid gap-3 rounded-md border border-amber-200 bg-amber-50 px-3 py-3 text-sm text-amber-800">
              <div class="font-medium">实施建议</div>
              <div>平台主域名和产品泛域名先接 CDN；客户自定义域名默认直连 Caddy，需要加速时再按 CDN 模式接入。</div>
              <div>回源协议使用 HTTPS/443，回源 Host 必须跟随客户端请求 Host。</div>
            </div>

            <div class="space-y-2">
              <div class="flex flex-wrap items-center justify-between gap-3">
                <Label>{{ cdnProviderName }} 需要添加的配置内容</Label>
                <Button variant="outline" size="sm" @click="copyText(cdnConfigText, 'CDN 配置内容')">
                  <Copy class="size-4" />
                  复制配置
                </Button>
              </div>
              <pre class="max-h-[460px] overflow-auto rounded-md border border-slate-200 bg-slate-950 p-4 text-xs leading-6 text-slate-100">{{ cdnConfigText }}</pre>
            </div>

            <div class="flex items-center gap-3">
              <Button :disabled="gwSaving" @click="saveGwSettings">
                <LoaderCircle v-if="gwSaving" class="mr-2 size-4 animate-spin" />
                <Save v-else class="mr-2 size-4" />
                保存 CDN 设置
              </Button>
            </div>
          </CardContent>
        </Card>
      </div>
    </template>

    <template v-if="activeTab === 'gateway'">
      <div v-if="gwLoading" class="py-20 text-center text-sm text-muted-foreground">
        <LoaderCircle class="mr-2 inline size-5 animate-spin" />{{ t('common.loading') }}
      </div>

      <div v-else-if="gwSettings" class="space-y-5">
        <!-- Thinking control -->
        <Card class="border-border/60 shadow-sm">
          <CardHeader>
            <CardTitle class="text-base font-medium">{{ t('settings.thinkingControl') }}</CardTitle>
            <p class="text-sm text-muted-foreground">{{ t('settings.thinkingDescription') }}</p>
          </CardHeader>
          <CardContent>
            <Select v-model="gwSettings.thinking_mode">
              <SelectTrigger class="w-56"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="force_disable">{{ t('settings.thinkingForceDisable') }}</SelectItem>
                <SelectItem value="force_enable">{{ t('settings.thinkingForceEnable') }}</SelectItem>
                <SelectItem value="user_choice">{{ t('settings.thinkingUserChoice') }}</SelectItem>
              </SelectContent>
            </Select>
          </CardContent>
        </Card>

        <!-- Request scheduling -->
        <Card class="border-border/60 shadow-sm">
          <CardHeader>
            <CardTitle class="text-base font-medium">{{ t('settings.requestScheduling') }}</CardTitle>
            <p class="text-sm text-muted-foreground">{{ t('settings.requestSchedulingDescription') }}</p>
          </CardHeader>
          <CardContent class="grid gap-4 sm:grid-cols-2">
            <div class="space-y-2">
              <Label>{{ t('settings.providerSelection') }}</Label>
              <Select v-model="gwSettings.provider_selection_mode">
                <SelectTrigger><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="load_balance">{{ t('settings.loadBalance') }}</SelectItem>
                  <SelectItem value="speed_priority">{{ t('settings.speedPriority') }}</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div class="space-y-2">
              <Label>{{ t('settings.maxProviderAttempts') }}</Label>
              <Input v-model.number="gwSettings.max_provider_attempts" type="number" min="1" max="10" />
            </div>
            <div class="space-y-2">
              <Label>{{ t('settings.maxKeyAttempts') }}</Label>
              <Input v-model.number="gwSettings.max_key_attempts_per_provider" type="number" min="1" max="10" />
            </div>
            <div class="space-y-2">
              <Label>{{ t('settings.providerCacheTtl') }}</Label>
              <Input v-model.number="gwSettings.provider_cache_ttl" type="number" min="5" max="600" />
            </div>
            <div class="flex items-center gap-3">
              <Switch :model-value="gwSettings.provider_cache_enabled" @update:model-value="gwSettings.provider_cache_enabled = $event" />
              <Label>{{ t('settings.providerCacheEnabled') }}</Label>
            </div>
            <div class="flex items-center gap-3">
              <Switch :model-value="gwSettings.failover_enabled" @update:model-value="gwSettings.failover_enabled = $event" />
              <Label>{{ t('settings.failoverEnabled') }}</Label>
            </div>
          </CardContent>
        </Card>

        <!-- Timeout settings -->
        <Card class="border-border/60 shadow-sm">
          <CardHeader>
            <CardTitle class="text-base font-medium">{{ t('settings.timeoutSettings') }}</CardTitle>
          </CardHeader>
          <CardContent class="grid gap-4 sm:grid-cols-3">
            <div class="space-y-2">
              <Label>{{ t('settings.requestTimeout') }} (s)</Label>
              <Input v-model.number="gwSettings.request_timeout" type="number" min="10" max="600" />
            </div>
            <div class="space-y-2">
              <Label>{{ t('settings.streamTimeout') }} (s)</Label>
              <Input v-model.number="gwSettings.stream_timeout" type="number" min="10" max="3600" />
            </div>
            <div class="space-y-2">
              <Label>{{ t('settings.connectTimeout') }} (s)</Label>
              <Input v-model.number="gwSettings.upstream_connect_timeout" type="number" min="1" max="60" />
            </div>
          </CardContent>
        </Card>

        <!-- Circuit breaker -->
        <Card class="border-border/60 shadow-sm">
          <CardHeader>
            <CardTitle class="text-base font-medium">{{ t('settings.circuitBreakerTitle') }}</CardTitle>
          </CardHeader>
          <CardContent class="grid gap-4 sm:grid-cols-2">
            <div class="space-y-2">
              <Label>{{ t('settings.cbFailureThreshold') }}</Label>
              <Input v-model.number="gwSettings.cb_failure_threshold" type="number" min="1" />
            </div>
            <div class="space-y-2">
              <Label>{{ t('settings.cbRecoveryTimeout') }} (s)</Label>
              <Input v-model.number="gwSettings.cb_recovery_timeout" type="number" min="10" />
            </div>
          </CardContent>
          <CardHeader class="pt-0"><CardTitle class="text-sm font-medium">{{ t('settings.cooldownTitle') }}</CardTitle></CardHeader>
          <CardContent class="grid gap-4 sm:grid-cols-3">
            <div class="space-y-2"><Label>{{ t('settings.cooldownAuth') }} (s)</Label><Input v-model.number="gwSettings.cooldown_auth_error" type="number" min="0" /></div>
            <div class="space-y-2"><Label>{{ t('settings.cooldownRateLimit') }} (s)</Label><Input v-model.number="gwSettings.cooldown_rate_limit" type="number" min="0" /></div>
            <div class="space-y-2"><Label>{{ t('settings.cooldownServer') }} (s)</Label><Input v-model.number="gwSettings.cooldown_server_error" type="number" min="0" /></div>
            <div class="space-y-2"><Label>{{ t('settings.cooldownQuota') }} (s)</Label><Input v-model.number="gwSettings.cooldown_quota_exhausted" type="number" min="0" /></div>
            <div class="space-y-2"><Label>{{ t('settings.cooldownTimeout') }} (s)</Label><Input v-model.number="gwSettings.cooldown_timeout" type="number" min="0" /></div>
          </CardContent>
        </Card>

        <!-- Token optimization -->
        <Card class="border-border/60 shadow-sm">
          <CardHeader>
            <CardTitle class="text-base font-medium">{{ t('settings.tokenOptimization') }}</CardTitle>
          </CardHeader>
          <CardContent class="grid gap-4 sm:grid-cols-2">
            <div class="space-y-2">
              <Label>{{ t('settings.maxTokensCap') }}</Label>
              <Input v-model.number="gwSettings.max_tokens_cap" type="number" min="256" />
            </div>
            <div class="space-y-2">
              <Label>{{ t('settings.defaultMaxTokens') }}</Label>
              <Input v-model.number="gwSettings.default_max_tokens" type="number" min="128" />
            </div>
            <div class="flex items-center gap-3">
              <Switch :model-value="gwSettings.prompt_caching_enabled" @update:model-value="gwSettings.prompt_caching_enabled = $event" />
              <Label>{{ t('settings.promptCachingEnabled') }}</Label>
            </div>
          </CardContent>
        </Card>

        <!-- Logging -->
        <Card class="border-border/60 shadow-sm">
          <CardHeader><CardTitle class="text-base font-medium">{{ t('settings.logSettings') }}</CardTitle></CardHeader>
          <CardContent class="grid gap-4 sm:grid-cols-3">
            <div class="space-y-2">
              <Label>{{ t('settings.logLevel') }}</Label>
              <Select v-model="gwSettings.log_level">
                <SelectTrigger><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="DEBUG">DEBUG</SelectItem>
                  <SelectItem value="INFO">INFO</SelectItem>
                  <SelectItem value="WARNING">WARNING</SelectItem>
                  <SelectItem value="ERROR">ERROR</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div class="flex items-center gap-3">
              <Switch :model-value="gwSettings.request_trace_enabled" @update:model-value="gwSettings.request_trace_enabled = $event" />
              <Label>{{ t('settings.requestTraceEnabled') }}</Label>
            </div>
            <div class="flex items-center gap-3">
              <Switch :model-value="gwSettings.log_request_body" @update:model-value="gwSettings.log_request_body = $event" />
              <Label>{{ t('settings.logRequestBody') }}</Label>
            </div>
          </CardContent>
        </Card>

        <!-- Save button -->
        <div class="flex items-center gap-3">
          <Button :disabled="gwSaving" @click="saveGwSettings">
            <LoaderCircle v-if="gwSaving" class="mr-2 size-4 animate-spin" />
            <Save v-else class="mr-2 size-4" />
            {{ t('common.saveChanges') }}
          </Button>
          <span v-if="gwFieldsUpdated.length" class="text-xs text-emerald-600">
            {{ t('settings.gatewaySavedDetails', { count: gwFieldsUpdated.length }) }}
          </span>
        </div>
      </div>
    </template>

    <!-- ─── Payment settings tab ───────────────────────────────────────────── -->
    <template v-if="activeTab === 'payment'">
      <div v-if="paymentLoading" class="py-20 text-center text-sm text-muted-foreground">
        <LoaderCircle class="mr-2 inline size-5 animate-spin" />{{ t('common.loading') }}
      </div>

      <div v-else-if="paymentSettings" class="space-y-5">
        <Card class="border-border/60 shadow-sm">
          <CardHeader class="p-0">
            <button
              type="button"
              class="flex w-full items-start justify-between gap-4 px-6 py-5 text-left"
              :aria-expanded="activePaymentSection === 'mbd'"
              @click="togglePaymentSection('mbd')"
            >
              <span class="space-y-1">
                <span class="flex items-center gap-2">
                  <CreditCard class="size-4 text-muted-foreground" />
                  <CardTitle class="text-base font-medium">{{ t('settings.mbdTitle') }}</CardTitle>
                  <span class="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[11px] font-medium text-slate-500">CNY</span>
                </span>
                <span class="block text-sm text-muted-foreground">{{ t('settings.mbdDescription') }}</span>
              </span>
              <ChevronDown
                class="mt-0.5 size-4 shrink-0 text-muted-foreground transition-transform"
                :class="activePaymentSection === 'mbd' ? 'rotate-180' : ''"
              />
            </button>
          </CardHeader>
          <CardContent v-if="activePaymentSection === 'mbd'" class="space-y-4">
            <div class="flex items-center justify-between">
              <Label>{{ t('settings.mbdEnabled') }}</Label>
              <Switch v-model:model-value="paymentSettings.mbd_enabled" />
            </div>
            <div class="space-y-2">
              <Label>{{ t('settings.mbdAppId') }}</Label>
              <Input
                v-model="paymentSettings.mbd_app_id"
                class="font-mono text-xs"
                :placeholder="t('settings.mbdAppIdPlaceholder')"
              />
            </div>
            <div class="space-y-2">
              <Label>{{ t('settings.mbdAppKey') }}</Label>
              <div class="flex items-center gap-2">
                <Input
                  v-model="paymentSettings.mbd_app_key"
                  :type="showMbdKey ? 'text' : 'password'"
                  class="flex-1 font-mono text-xs"
                  :placeholder="t('settings.mbdAppKeyPlaceholder')"
                />
                <Button variant="ghost" size="sm" class="shrink-0" @click="showMbdKey = !showMbdKey">
                  <Eye v-if="!showMbdKey" class="size-4" />
                  <EyeOff v-else class="size-4" />
                </Button>
              </div>
              <p class="text-xs text-muted-foreground">{{ t('settings.mbdAppKeyHelp') }}</p>
            </div>
          </CardContent>
        </Card>

        <Card class="border-border/60 shadow-sm">
          <CardHeader class="p-0">
            <button
              type="button"
              class="flex w-full items-start justify-between gap-4 px-6 py-5 text-left"
              :aria-expanded="activePaymentSection === 'paddle'"
              @click="togglePaymentSection('paddle')"
            >
              <span class="space-y-1">
                <span class="flex items-center gap-2">
                  <CreditCard class="size-4 text-muted-foreground" />
                  <CardTitle class="text-base font-medium">{{ t('settings.paddleTitle') }}</CardTitle>
                  <span class="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[11px] font-medium text-slate-500">USD</span>
                </span>
                <span class="block text-sm text-muted-foreground">{{ t('settings.paddleDescription') }}</span>
              </span>
              <ChevronDown
                class="mt-0.5 size-4 shrink-0 text-muted-foreground transition-transform"
                :class="activePaymentSection === 'paddle' ? 'rotate-180' : ''"
              />
            </button>
          </CardHeader>
          <CardContent v-if="activePaymentSection === 'paddle'" class="space-y-4">
            <div class="flex items-center justify-between">
              <Label>{{ t('settings.paddleEnabled') }}</Label>
              <Switch v-model:model-value="paymentSettings.paddle_enabled" />
            </div>
            <div class="space-y-2">
              <Label>{{ t('settings.paddleApiKey') }}</Label>
              <div class="flex items-center gap-2">
                <Input
                  v-model="paymentSettings.paddle_api_key"
                  :type="showPaddleApiKey ? 'text' : 'password'"
                  class="flex-1 font-mono text-xs"
                  :placeholder="t('settings.paddleApiKeyPlaceholder')"
                />
                <Button variant="ghost" size="sm" class="shrink-0" @click="showPaddleApiKey = !showPaddleApiKey">
                  <Eye v-if="!showPaddleApiKey" class="size-4" />
                  <EyeOff v-else class="size-4" />
                </Button>
              </div>
            </div>
            <div class="space-y-2">
              <Label>{{ t('settings.paddleClientToken') }}</Label>
              <Input
                v-model="paymentSettings.paddle_client_token"
                class="font-mono text-xs"
                :placeholder="t('settings.paddleClientTokenPlaceholder')"
              />
              <p class="text-xs text-muted-foreground">{{ t('settings.paddleClientTokenHelp') }}</p>
            </div>
            <div class="space-y-2">
              <Label>{{ t('settings.paddleWebhookSecret') }}</Label>
              <div class="flex items-center gap-2">
                <Input
                  v-model="paymentSettings.paddle_webhook_secret"
                  :type="showPaddleWebhookSecret ? 'text' : 'password'"
                  class="flex-1 font-mono text-xs"
                  :placeholder="t('settings.paddleWebhookSecretPlaceholder')"
                />
                <Button variant="ghost" size="sm" class="shrink-0" @click="showPaddleWebhookSecret = !showPaddleWebhookSecret">
                  <Eye v-if="!showPaddleWebhookSecret" class="size-4" />
                  <EyeOff v-else class="size-4" />
                </Button>
              </div>
              <p class="text-xs text-muted-foreground">{{ t('settings.paddleWebhookHelp') }}</p>
            </div>
            <div class="flex items-center justify-between">
              <Label>{{ t('settings.paddleSandbox') }}</Label>
              <Switch v-model:model-value="paymentSettings.paddle_sandbox" />
            </div>
          </CardContent>
        </Card>

        <Card class="border-border/60 shadow-sm">
          <CardHeader class="p-0">
            <button
              type="button"
              class="flex w-full items-start justify-between gap-4 px-6 py-5 text-left"
              :aria-expanded="activePaymentSection === 'stripe'"
              @click="togglePaymentSection('stripe')"
            >
              <span class="space-y-1">
                <span class="flex items-center gap-2">
                  <CreditCard class="size-4 text-muted-foreground" />
                  <CardTitle class="text-base font-medium">{{ t('settings.stripeTitle') }}</CardTitle>
                  <span class="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[11px] font-medium text-slate-500">{{ paymentSettings.stripe_price_currency || 'USD' }}</span>
                </span>
                <span class="block text-sm text-muted-foreground">{{ t('settings.stripeDescription') }}</span>
              </span>
              <ChevronDown
                class="mt-0.5 size-4 shrink-0 text-muted-foreground transition-transform"
                :class="activePaymentSection === 'stripe' ? 'rotate-180' : ''"
              />
            </button>
          </CardHeader>
          <CardContent v-if="activePaymentSection === 'stripe'" class="space-y-4">
            <div class="flex items-center justify-between">
              <Label>{{ t('settings.stripeEnabled') }}</Label>
              <Switch v-model:model-value="paymentSettings.stripe_enabled" />
            </div>
            <div class="space-y-2">
              <Label>{{ t('settings.stripeSecretKey') }}</Label>
              <div class="flex items-center gap-2">
                <Input
                  v-model="paymentSettings.stripe_secret_key"
                  :type="showStripeSecretKey ? 'text' : 'password'"
                  class="flex-1 font-mono text-xs"
                  placeholder="sk_live_..."
                />
                <Button variant="ghost" size="sm" class="shrink-0" @click="showStripeSecretKey = !showStripeSecretKey">
                  <Eye v-if="!showStripeSecretKey" class="size-4" />
                  <EyeOff v-else class="size-4" />
                </Button>
              </div>
            </div>
            <div class="grid gap-4 sm:grid-cols-2">
              <div class="space-y-2">
                <Label>{{ t('settings.stripeWebhookSecret') }}</Label>
                <div class="flex items-center gap-2">
                  <Input
                    v-model="paymentSettings.stripe_webhook_secret"
                    :type="showStripeWebhookSecret ? 'text' : 'password'"
                    class="flex-1 font-mono text-xs"
                    placeholder="whsec_..."
                  />
                  <Button variant="ghost" size="sm" class="shrink-0" @click="showStripeWebhookSecret = !showStripeWebhookSecret">
                    <Eye v-if="!showStripeWebhookSecret" class="size-4" />
                    <EyeOff v-else class="size-4" />
                  </Button>
                </div>
              </div>
              <div class="space-y-2">
                <Label>{{ t('settings.stripeCurrency') }}</Label>
                <Input v-model="paymentSettings.stripe_price_currency" class="font-mono text-xs" placeholder="USD" />
              </div>
            </div>
            <p class="text-xs text-muted-foreground">{{ t('settings.stripeWebhookHelp') }}</p>
          </CardContent>
        </Card>

        <Card class="border-border/60 shadow-sm">
          <CardHeader class="p-0">
            <button
              type="button"
              class="flex w-full items-start justify-between gap-4 px-6 py-5 text-left"
              :aria-expanded="activePaymentSection === 'alipay'"
              @click="togglePaymentSection('alipay')"
            >
              <span class="space-y-1">
                <span class="flex items-center gap-2">
                  <CreditCard class="size-4 text-muted-foreground" />
                  <CardTitle class="text-base font-medium">{{ t('settings.alipayTitle') }}</CardTitle>
                  <span class="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[11px] font-medium text-slate-500">CNY</span>
                </span>
                <span class="block text-sm text-muted-foreground">{{ t('settings.alipayDescription') }}</span>
              </span>
              <ChevronDown
                class="mt-0.5 size-4 shrink-0 text-muted-foreground transition-transform"
                :class="activePaymentSection === 'alipay' ? 'rotate-180' : ''"
              />
            </button>
          </CardHeader>
          <CardContent v-if="activePaymentSection === 'alipay'" class="space-y-4">
            <div class="flex items-center justify-between">
              <Label>{{ t('settings.alipayEnabled') }}</Label>
              <Switch v-model:model-value="paymentSettings.alipay_enabled" />
            </div>
            <div class="grid gap-4 sm:grid-cols-2">
              <div class="space-y-2">
                <Label>{{ t('settings.alipayAppId') }}</Label>
                <Input v-model="paymentSettings.alipay_app_id" class="font-mono text-xs" />
              </div>
              <div class="space-y-2">
                <Label>{{ t('settings.alipayGatewayUrl') }}</Label>
                <Input v-model="paymentSettings.alipay_gateway_url" class="font-mono text-xs" />
              </div>
            </div>
            <div class="space-y-2">
              <Label>{{ t('settings.alipayPrivateKey') }}</Label>
              <div class="flex items-center gap-2">
                <Input
                  v-model="paymentSettings.alipay_private_key"
                  :type="showAlipayPrivateKey ? 'text' : 'password'"
                  class="flex-1 font-mono text-xs"
                />
                <Button variant="ghost" size="sm" class="shrink-0" @click="showAlipayPrivateKey = !showAlipayPrivateKey">
                  <Eye v-if="!showAlipayPrivateKey" class="size-4" />
                  <EyeOff v-else class="size-4" />
                </Button>
              </div>
            </div>
            <div class="space-y-2">
              <Label>{{ t('settings.alipayPublicKey') }}</Label>
              <div class="flex items-center gap-2">
                <Input
                  v-model="paymentSettings.alipay_public_key"
                  :type="showAlipayPublicKey ? 'text' : 'password'"
                  class="flex-1 font-mono text-xs"
                />
                <Button variant="ghost" size="sm" class="shrink-0" @click="showAlipayPublicKey = !showAlipayPublicKey">
                  <Eye v-if="!showAlipayPublicKey" class="size-4" />
                  <EyeOff v-else class="size-4" />
                </Button>
              </div>
              <p class="text-xs text-muted-foreground">{{ t('settings.alipayWebhookHelp') }}</p>
            </div>
          </CardContent>
        </Card>

        <Card class="border-border/60 shadow-sm">
          <CardHeader class="p-0">
            <button
              type="button"
              class="flex w-full items-start justify-between gap-4 px-6 py-5 text-left"
              :aria-expanded="activePaymentSection === 'wechat'"
              @click="togglePaymentSection('wechat')"
            >
              <span class="space-y-1">
                <span class="flex items-center gap-2">
                  <CreditCard class="size-4 text-muted-foreground" />
                  <CardTitle class="text-base font-medium">{{ t('settings.wechatPayTitle') }}</CardTitle>
                  <span class="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[11px] font-medium text-slate-500">CNY</span>
                </span>
                <span class="block text-sm text-muted-foreground">{{ t('settings.wechatPayDescription') }}</span>
              </span>
              <ChevronDown
                class="mt-0.5 size-4 shrink-0 text-muted-foreground transition-transform"
                :class="activePaymentSection === 'wechat' ? 'rotate-180' : ''"
              />
            </button>
          </CardHeader>
          <CardContent v-if="activePaymentSection === 'wechat'" class="space-y-4">
            <div class="flex items-center justify-between">
              <Label>{{ t('settings.wechatPayEnabled') }}</Label>
              <Switch v-model:model-value="paymentSettings.wechat_pay_enabled" />
            </div>
            <div class="grid gap-4 sm:grid-cols-2">
              <div class="space-y-2">
                <Label>{{ t('settings.wechatPayAppId') }}</Label>
                <Input v-model="paymentSettings.wechat_pay_app_id" class="font-mono text-xs" />
              </div>
              <div class="space-y-2">
                <Label>{{ t('settings.wechatPayMchId') }}</Label>
                <Input v-model="paymentSettings.wechat_pay_mch_id" class="font-mono text-xs" />
              </div>
              <div class="space-y-2">
                <Label>{{ t('settings.wechatPaySerialNo') }}</Label>
                <Input v-model="paymentSettings.wechat_pay_cert_serial_no" class="font-mono text-xs" />
              </div>
              <div class="space-y-2">
                <Label>{{ t('settings.wechatPayPlatformKeyId') }}</Label>
                <Input v-model="paymentSettings.wechat_pay_platform_public_key_id" class="font-mono text-xs" />
              </div>
            </div>
            <div class="space-y-2">
              <Label>{{ t('settings.wechatPayApiKey') }}</Label>
              <div class="flex items-center gap-2">
                <Input v-model="paymentSettings.wechat_pay_api_v3_key" :type="showWechatApiKey ? 'text' : 'password'" class="flex-1 font-mono text-xs" />
                <Button variant="ghost" size="sm" class="shrink-0" @click="showWechatApiKey = !showWechatApiKey">
                  <Eye v-if="!showWechatApiKey" class="size-4" />
                  <EyeOff v-else class="size-4" />
                </Button>
              </div>
            </div>
            <div class="space-y-2">
              <Label>{{ t('settings.wechatPayPrivateKey') }}</Label>
              <div class="flex items-center gap-2">
                <Input v-model="paymentSettings.wechat_pay_private_key" :type="showWechatPrivateKey ? 'text' : 'password'" class="flex-1 font-mono text-xs" />
                <Button variant="ghost" size="sm" class="shrink-0" @click="showWechatPrivateKey = !showWechatPrivateKey">
                  <Eye v-if="!showWechatPrivateKey" class="size-4" />
                  <EyeOff v-else class="size-4" />
                </Button>
              </div>
            </div>
            <div class="space-y-2">
              <Label>{{ t('settings.wechatPayPlatformPublicKey') }}</Label>
              <div class="flex items-center gap-2">
                <Input v-model="paymentSettings.wechat_pay_platform_public_key" :type="showWechatPlatformPublicKey ? 'text' : 'password'" class="flex-1 font-mono text-xs" />
                <Button variant="ghost" size="sm" class="shrink-0" @click="showWechatPlatformPublicKey = !showWechatPlatformPublicKey">
                  <Eye v-if="!showWechatPlatformPublicKey" class="size-4" />
                  <EyeOff v-else class="size-4" />
                </Button>
              </div>
              <p class="text-xs text-muted-foreground">{{ t('settings.wechatPayWebhookHelp') }}</p>
            </div>
          </CardContent>
        </Card>

        <div class="flex items-center gap-3">
          <Button :disabled="paymentSaving" @click="savePaymentSettings">
            <LoaderCircle v-if="paymentSaving" class="mr-2 size-4 animate-spin" />
            <Save v-else class="mr-2 size-4" />
            {{ t('common.saveChanges') }}
          </Button>
        </div>
      </div>
    </template>

    <!-- Login settings tab -->
    <template v-if="activeTab === 'login'">
      <div v-if="loginLoading" class="py-20 text-center text-sm text-muted-foreground">
        <LoaderCircle class="mr-2 inline size-5 animate-spin" />{{ t('common.loading') }}
      </div>

      <div v-else-if="loginSettings" class="space-y-5">
        <Card class="border-border/60 shadow-sm">
          <CardHeader>
            <div class="flex items-center gap-2">
              <LogIn class="size-4 text-muted-foreground" />
              <CardTitle class="text-base font-medium">{{ t('settings.emailLoginTitle') }}</CardTitle>
            </div>
            <p class="text-sm text-muted-foreground">{{ t('settings.emailLoginDescription') }}</p>
          </CardHeader>
          <CardContent class="space-y-4">
            <div class="flex items-center justify-between">
              <Label>{{ t('settings.emailLoginEnabled') }}</Label>
              <Switch v-model:model-value="loginSettings.email_login_enabled" />
            </div>
            <div class="flex items-center justify-between">
              <Label>{{ t('settings.emailRegistrationEnabled') }}</Label>
              <Switch v-model:model-value="loginSettings.email_registration_enabled" />
            </div>
            <div class="flex items-center justify-between">
              <Label>{{ t('settings.emailCodeLoginEnabled') }}</Label>
              <Switch v-model:model-value="loginSettings.email_code_login_enabled" />
            </div>
          </CardContent>
        </Card>

        <Card class="border-border/60 shadow-sm">
          <CardHeader>
            <div class="flex flex-wrap items-center justify-between gap-3">
              <div class="flex items-center gap-2">
                <LogIn class="size-4 text-muted-foreground" />
                <CardTitle class="text-base font-medium">{{ t('settings.resendTitle') }}</CardTitle>
              </div>
              <Button
                as="a"
                variant="outline"
                size="sm"
                :href="resendApiKeyUrl"
                target="_blank"
                rel="noreferrer"
              >
                <Link class="size-4" />
                {{ t('settings.resendApiKeyLink') }}
              </Button>
            </div>
            <p class="text-sm text-muted-foreground">{{ t('settings.resendDescription') }}</p>
          </CardHeader>
          <CardContent class="space-y-4">
            <div class="flex items-center justify-between">
              <Label>{{ t('settings.resendEnabled') }}</Label>
              <Switch v-model:model-value="loginSettings.resend_enabled" />
            </div>
            <div class="space-y-2">
              <Label>{{ t('settings.resendApiKey') }}</Label>
              <div class="flex items-center gap-2">
                <Input
                  v-model="loginSettings.resend_api_key"
                  :type="showResendApiKey ? 'text' : 'password'"
                  class="flex-1 font-mono text-xs"
                  placeholder="re_..."
                />
                <Button variant="ghost" size="sm" class="shrink-0" @click="showResendApiKey = !showResendApiKey">
                  <Eye v-if="!showResendApiKey" class="size-4" />
                  <EyeOff v-else class="size-4" />
                </Button>
              </div>
            </div>
            <div class="grid gap-4 sm:grid-cols-2">
              <div class="space-y-2">
                <Label>{{ t('settings.resendFromEmail') }}</Label>
                <Input v-model="loginSettings.resend_from_email" type="email" class="font-mono text-xs" placeholder="noreply@example.com" />
              </div>
              <div class="space-y-2">
                <Label>{{ t('settings.resendFromName') }}</Label>
                <Input v-model="loginSettings.resend_from_name" placeholder="SoloAPI" />
              </div>
            </div>
            <p class="text-xs text-muted-foreground">{{ t('settings.resendHelp') }}</p>
            <div class="grid gap-3 sm:grid-cols-[1fr_auto]">
              <Input
                v-model="loginTestEmailRecipient"
                type="email"
                class="font-mono text-xs"
                :placeholder="t('settings.resendTestRecipientPlaceholder')"
              />
              <Button variant="outline" :disabled="loginTestingEmail || !loginTestEmailRecipient.trim()" @click="sendLoginTestEmail">
                <LoaderCircle v-if="loginTestingEmail" class="mr-2 size-4 animate-spin" />
                {{ t('settings.resendSendTest') }}
              </Button>
            </div>
          </CardContent>
        </Card>

        <Card class="border-border/60 shadow-sm">
          <CardHeader>
            <div class="flex flex-wrap items-center justify-between gap-3">
              <div class="flex items-center gap-2">
                <LogIn class="size-4 text-muted-foreground" />
                <CardTitle class="text-base font-medium">{{ t('settings.googleLoginTitle') }}</CardTitle>
              </div>
              <Button
                as="a"
                variant="outline"
                size="sm"
                :href="googleOauthClientUrl"
                target="_blank"
                rel="noreferrer"
              >
                <Link class="size-4" />
                {{ t('settings.googleClientIdLink') }}
              </Button>
            </div>
            <p class="text-sm text-muted-foreground">{{ t('settings.googleLoginDescription') }}</p>
          </CardHeader>
          <CardContent class="space-y-4">
            <div class="flex items-center justify-between">
              <Label>{{ t('settings.googleLoginEnabled') }}</Label>
              <Switch v-model:model-value="loginSettings.google_login_enabled" />
            </div>
            <div class="space-y-2">
              <Label>{{ t('settings.googleClientIds') }}</Label>
              <Input
                v-model="loginSettings.google_client_ids"
                class="font-mono text-xs"
                :placeholder="t('settings.googleClientIdsPlaceholder')"
              />
              <p class="text-xs text-muted-foreground">{{ t('settings.googleClientIdsHelp') }}</p>
            </div>
            <div class="space-y-2">
              <Label>{{ t('settings.googleClientSecret') }}</Label>
              <div class="flex items-center gap-2">
                <Input
                  v-model="loginSettings.google_client_secret"
                  :type="showGoogleClientSecret ? 'text' : 'password'"
                  class="flex-1 font-mono text-xs"
                  placeholder="已保存则留空；输入新 Secret 会覆盖"
                />
                <Button variant="ghost" size="sm" class="shrink-0" @click="showGoogleClientSecret = !showGoogleClientSecret">
                  <Eye v-if="!showGoogleClientSecret" class="size-4" />
                  <EyeOff v-else class="size-4" />
                </Button>
              </div>
            </div>
            <div class="space-y-2 rounded-md border border-border/70 bg-muted/30 p-3">
              <p class="text-xs font-medium text-muted-foreground">{{ t('settings.googleRedirectUri') }}</p>
              <div class="break-all rounded border border-border/60 bg-background px-2 py-1.5 font-mono text-xs text-foreground">
                {{ googleCallbackUrl }}
              </div>
              <p class="text-xs text-muted-foreground">{{ t('settings.googleRedirectUriHelp') }}</p>
            </div>
          </CardContent>
        </Card>

        <Card class="border-border/60 shadow-sm">
          <CardHeader>
            <div class="flex flex-wrap items-center justify-between gap-3">
              <div class="flex items-center gap-2">
                <LogIn class="size-4 text-muted-foreground" />
                <CardTitle class="text-base font-medium">{{ t('settings.githubLoginTitle') }}</CardTitle>
              </div>
              <Button
                as="a"
                variant="outline"
                size="sm"
                :href="githubOauthClientUrl"
                target="_blank"
                rel="noreferrer"
              >
                <Link class="size-4" />
                {{ t('settings.githubClientIdLink') }}
              </Button>
            </div>
            <p class="text-sm text-muted-foreground">{{ t('settings.githubLoginDescription') }}</p>
          </CardHeader>
          <CardContent class="space-y-4">
            <div class="flex items-center justify-between">
              <Label>{{ t('settings.githubLoginEnabled') }}</Label>
              <Switch v-model:model-value="loginSettings.github_login_enabled" />
            </div>
            <div class="space-y-2">
              <Label>{{ t('settings.githubClientId') }}</Label>
              <Input v-model="loginSettings.github_client_id" class="font-mono text-xs" placeholder="Ov23li..." />
            </div>
            <div class="space-y-2">
              <Label>{{ t('settings.githubClientSecret') }}</Label>
              <div class="flex items-center gap-2">
                <Input
                  v-model="loginSettings.github_client_secret"
                  :type="showGithubClientSecret ? 'text' : 'password'"
                  class="flex-1 font-mono text-xs"
                  placeholder="已保存则留空；输入新 Secret 会覆盖"
                />
                <Button variant="ghost" size="sm" class="shrink-0" @click="showGithubClientSecret = !showGithubClientSecret">
                  <Eye v-if="!showGithubClientSecret" class="size-4" />
                  <EyeOff v-else class="size-4" />
                </Button>
              </div>
            </div>
            <div class="space-y-2 rounded-md border border-border/70 bg-muted/30 p-3">
              <p class="text-xs font-medium text-muted-foreground">{{ t('settings.githubCallbackHelp') }}</p>
              <div class="break-all rounded border border-border/60 bg-background px-2 py-1.5 font-mono text-xs text-foreground">
                {{ githubCallbackUrl }}
              </div>
            </div>
          </CardContent>
        </Card>

        <div class="flex items-center gap-3">
          <Button :disabled="loginSaving" @click="saveLoginSettings">
            <LoaderCircle v-if="loginSaving" class="mr-2 size-4 animate-spin" />
            <Save v-else class="mr-2 size-4" />
            {{ t('common.saveChanges') }}
          </Button>
        </div>
      </div>
    </template>
  </div>

  <!-- Restore Confirm Dialog -->
  <ConfirmDialog
    :open="!!restoreTarget"
    :title="t('settings.restoreConfirmTitle')"
    :description="t('settings.restoreConfirm', { file: restoreTarget?.filename || '' })"
    :confirm-label="t('settings.restore')"
    :cancel-label="t('common.cancel')"
    variant="destructive"
    :loading="isRestoring"
    @confirm="confirmRestore"
    @cancel="restoreTarget = null"
  />
</template>
