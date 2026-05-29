<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import {
  AlertTriangle,
  CheckCircle2,
  CloudUpload,
  CreditCard,
  Database,
  Download,
  LoaderCircle,
  RefreshCw,
  RotateCcw,
  Trash2,
  Upload,
  Link,
  LogIn,
  Eye,
  EyeOff,
  Save,
} from 'lucide-vue-next'
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { Badge } from '@/components/ui/badge'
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
  getBackupStatus,
  createBackupNow,
  setBackupFrequency,
  updateBackupR2Settings,
  testBackupR2Settings,
  listBackups,
  deleteBackup,
  restoreBackup,
  uploadDatabaseBackup,
  downloadCurrentDatabase,
  downloadBackup,
  getGatewaySettings,
  getPaymentSettings,
  getLoginSettings,
  updateGatewaySettings,
  updatePaymentSettings,
  updateLoginSettings,
  type BackupStatus,
  type BackupRecord,
  type BackupR2Settings,
  type GatewaySettings,
  type PaymentSettings,
  type LoginSettings,
} from '@/lib/settings-api'

const adminBaseUrl = useStorage('soloapi.admin.base-url', '')
const adminToken = useStorage('soloapi.admin.token', '')
const { t, locale } = useI18n()

// ── Tab state ─────────────────────────────────────────────────────────────────
type SettingsTab = 'backup' | 'gateway' | 'payment' | 'login'

const activeTab = ref<SettingsTab>('backup')

// ── Backup state ──────────────────────────────────────────────────────────────
const status = ref<BackupStatus | null>(null)
const backups = ref<BackupRecord[]>([])
const isLoading = ref(false)
const isBackingUp = ref(false)
const isUploading = ref(false)
const isDownloadingCurrent = ref(false)
const r2Settings = ref<BackupR2Settings | null>(null)
const r2Saving = ref(false)
const r2Testing = ref(false)
const showR2Secret = ref(false)
const restoringFilename = ref<string | null>(null)
const downloadingFilename = ref<string | null>(null)
const uploadInput = ref<HTMLInputElement | null>(null)
const feedback = ref<{ type: 'success' | 'error'; message: string } | null>(null)

const restoreTarget = ref<string | null>(null)
const isRestoring = ref(false)

const connection = computed(() => ({
  baseUrl: adminBaseUrl.value.trim(),
  token: adminToken.value.trim(),
}))

const frequencyOptions = [
  { value: 'daily', label: t('settings.daily') },
  { value: 'weekly', label: t('settings.weekly') },
  { value: 'monthly', label: t('settings.monthly') },
]

function setFeedback(type: 'success' | 'error', message: string) {
  feedback.value = { type, message }
}

async function fetchAll() {
  isLoading.value = true
  feedback.value = null
  try {
    const [s, b] = await Promise.all([
      getBackupStatus(connection.value),
      listBackups(connection.value),
    ])
    status.value = s
    r2Settings.value = s.r2
    backups.value = b
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    isLoading.value = false
  }
}

async function handleBackupNow() {
  isBackingUp.value = true
  feedback.value = null
  try {
    const result = await createBackupNow(connection.value)
    const remote = result.remote_uploaded ? ` (${t('settings.r2Uploaded')}: ${result.remote_key})` : ''
    const remoteError = result.remote_error ? ` (${t('settings.r2UploadFailed')}: ${result.remote_error})` : ''
    setFeedback('success', `${t('settings.backupSuccess', { file: result.filename })}${remote}${remoteError}`)
    await fetchAll()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    isBackingUp.value = false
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

async function handleDownloadCurrent() {
  isDownloadingCurrent.value = true
  feedback.value = null
  try {
    const blob = await downloadCurrentDatabase(connection.value)
    saveBlob(blob, `soloapi_backup_${new Date().toISOString().slice(0, 10)}.json`)
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    isDownloadingCurrent.value = false
  }
}

async function handleDownloadBackup(filename: string) {
  downloadingFilename.value = filename
  feedback.value = null
  try {
    const blob = await downloadBackup(connection.value, filename)
    saveBlob(blob, filename)
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    downloadingFilename.value = null
  }
}

async function handleUploadChange(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return

  isUploading.value = true
  feedback.value = null
  try {
    const result = await uploadDatabaseBackup(connection.value, file)
    setFeedback('success', t('settings.uploadSuccess', { file: result.filename }))
    await fetchAll()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    isUploading.value = false
  }
}

async function handleFrequencyChange(val: unknown) {
  if (typeof val !== 'string') return
  feedback.value = null
  try {
    await setBackupFrequency(connection.value, val)
    setFeedback('success', t('settings.frequencyUpdated', { freq: t(`settings.${val}`) }))
    await fetchAll()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  }
}

async function handleDelete(filename: string) {
  feedback.value = null
  try {
    await deleteBackup(connection.value, filename)
    setFeedback('success', t('settings.deleted'))
    await fetchAll()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  }
}

async function handleRestore(filename: string) {
  restoreTarget.value = filename
}

async function confirmRestore() {
  if (!restoreTarget.value) return
  const filename = restoreTarget.value
  isRestoring.value = true
  restoringFilename.value = filename
  feedback.value = null
  try {
    const result = await restoreBackup(connection.value, filename)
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
    restoringFilename.value = null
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

async function saveR2Settings() {
  if (!r2Settings.value) return
  r2Saving.value = true
  feedback.value = null
  try {
    r2Settings.value = await updateBackupR2Settings(connection.value, r2Payload())
    setFeedback('success', t('settings.r2Saved'))
    await fetchAll()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    r2Saving.value = false
  }
}

async function testR2Settings() {
  if (!r2Settings.value) return
  r2Testing.value = true
  feedback.value = null
  try {
    await updateBackupR2Settings(connection.value, r2Payload())
    const result = await testBackupR2Settings(connection.value)
    setFeedback('success', t('settings.r2TestOk', { key: result.key }))
    await fetchAll()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    r2Testing.value = false
  }
}

function r2Payload(): Partial<BackupR2Settings> {
  if (!r2Settings.value) return {}
  return {
    enabled: r2Settings.value.enabled,
    account_id: r2Settings.value.account_id,
    bucket: r2Settings.value.bucket,
    access_key_id: r2Settings.value.access_key_id,
    secret_access_key: r2Settings.value.secret_access_key,
    endpoint_url: r2Settings.value.endpoint_url,
    prefix: r2Settings.value.prefix,
  }
}

// ── Payment settings state ───────────────────────────────────────────────────
const paymentSettings = ref<PaymentSettings | null>(null)
const paymentLoading = ref(false)
const paymentSaving = ref(false)
const showMbdKey = ref(false)
const showLemonApiKey = ref(false)
const showLemonSigningSecret = ref(false)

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

// Login settings state
const loginSettings = ref<LoginSettings | null>(null)
const loginLoading = ref(false)
const loginSaving = ref(false)

async function fetchLoginSettings() {
  loginLoading.value = true
  try {
    loginSettings.value = await getLoginSettings(connection.value)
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
    loginSettings.value = await updateLoginSettings(connection.value, loginSettings.value)
    setFeedback('success', t('settings.loginSaved'))
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    loginSaving.value = false
  }
}

// Load gateway settings when tab is activated
function onTabChange(tab: SettingsTab) {
  activeTab.value = tab
  if (tab === 'gateway' && !gwSettings.value) {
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

      <!-- Backup settings -->
      <Card class="border-border/60 shadow-sm">
        <CardHeader>
          <div class="flex flex-wrap items-start justify-between gap-3">
            <div>
              <CardTitle class="text-base font-medium">{{ t('settings.backupTitle') }}</CardTitle>
              <p class="mt-1 text-sm text-muted-foreground">{{ t('settings.backupDescription') }}</p>
            </div>
            <Button variant="outline" size="sm" @click="fetchAll">
              <RefreshCw class="mr-2 size-4" />{{ t('common.refresh') }}
            </Button>
          </div>
        </CardHeader>
        <CardContent class="space-y-4">
          <div class="flex flex-wrap items-center gap-6">
            <div class="flex items-center gap-2">
              <span class="text-sm text-muted-foreground">{{ t('settings.frequency') }}</span>
              <Select :model-value="status?.frequency || 'weekly'" @update:model-value="handleFrequencyChange">
                <SelectTrigger class="w-32"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem v-for="opt in frequencyOptions" :key="opt.value" :value="opt.value">{{ opt.label }}</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div class="flex items-center gap-2 text-sm">
              <span class="text-muted-foreground">{{ t('settings.status') }}</span>
              <Badge :variant="status?.running ? 'default' : 'secondary'">{{ status?.running ? t('settings.running') : t('settings.stopped') }}</Badge>
            </div>
            <div class="text-sm"><span class="text-muted-foreground">{{ t('settings.lastBackup') }}: </span><span class="font-medium">{{ formatTime(status?.last_backup_at) }}</span></div>
            <div class="text-sm"><span class="text-muted-foreground">{{ t('settings.nextBackup') }}: </span><span class="font-medium">{{ formatTime(status?.next_backup_at) }}</span></div>
          </div>
          <div class="flex flex-wrap items-center gap-2">
            <Button :disabled="isBackingUp" @click="handleBackupNow"><Database class="mr-2 size-4" /><LoaderCircle v-if="isBackingUp" class="mr-2 size-4 animate-spin" />{{ t('settings.backupNow') }}</Button>
            <Button variant="outline" :disabled="isDownloadingCurrent" @click="handleDownloadCurrent"><LoaderCircle v-if="isDownloadingCurrent" class="mr-2 size-4 animate-spin" /><Download v-else class="mr-2 size-4" />{{ t('settings.downloadDatabase') }}</Button>
            <Button variant="outline" :disabled="isUploading" @click="uploadInput?.click()"><LoaderCircle v-if="isUploading" class="mr-2 size-4 animate-spin" /><Upload v-else class="mr-2 size-4" />{{ t('settings.uploadDatabase') }}</Button>
            <input ref="uploadInput" class="hidden" type="file" accept=".db,.sqlite,.sqlite3,application/octet-stream" @change="handleUploadChange" />
          </div>
        </CardContent>
      </Card>

      <!-- Cloudflare R2 settings -->
      <Card v-if="r2Settings" class="border-border/60 shadow-sm">
        <CardHeader>
          <div class="flex flex-wrap items-start justify-between gap-3">
            <div>
              <div class="flex items-center gap-2">
                <CloudUpload class="size-4 text-muted-foreground" />
                <CardTitle class="text-base font-medium">{{ t('settings.r2Title') }}</CardTitle>
              </div>
              <p class="mt-1 text-sm text-muted-foreground">{{ t('settings.r2Description') }}</p>
            </div>
            <Badge :variant="r2Settings.enabled ? 'default' : 'secondary'">
              {{ r2Settings.enabled ? t('settings.r2Enabled') : t('settings.r2Disabled') }}
            </Badge>
          </div>
        </CardHeader>
        <CardContent class="space-y-4">
          <div class="flex items-center justify-between">
            <Label>{{ t('settings.r2Enabled') }}</Label>
            <Switch v-model:model-value="r2Settings.enabled" />
          </div>
          <div class="grid gap-4 md:grid-cols-2">
            <div class="space-y-2">
              <Label>{{ t('settings.r2AccountId') }}</Label>
              <Input v-model="r2Settings.account_id" class="font-mono text-xs" placeholder="Cloudflare Account ID" />
            </div>
            <div class="space-y-2">
              <Label>{{ t('settings.r2Bucket') }}</Label>
              <Input v-model="r2Settings.bucket" class="font-mono text-xs" placeholder="soloapi-backups" />
            </div>
            <div class="space-y-2">
              <Label>{{ t('settings.r2AccessKeyId') }}</Label>
              <Input v-model="r2Settings.access_key_id" class="font-mono text-xs" placeholder="Access Key ID" />
            </div>
            <div class="space-y-2">
              <Label>{{ t('settings.r2SecretAccessKey') }}</Label>
              <div class="flex items-center gap-2">
                <Input
                  v-model="r2Settings.secret_access_key"
                  :type="showR2Secret ? 'text' : 'password'"
                  class="font-mono text-xs"
                  placeholder="Secret Access Key"
                />
                <Button variant="ghost" size="sm" class="shrink-0" @click="showR2Secret = !showR2Secret">
                  <Eye v-if="!showR2Secret" class="size-4" />
                  <EyeOff v-else class="size-4" />
                </Button>
              </div>
            </div>
            <div class="space-y-2">
              <Label>{{ t('settings.r2Endpoint') }}</Label>
              <Input v-model="r2Settings.endpoint_url" class="font-mono text-xs" placeholder="https://ACCOUNT_ID.r2.cloudflarestorage.com" />
            </div>
            <div class="space-y-2">
              <Label>{{ t('settings.r2Prefix') }}</Label>
              <Input v-model="r2Settings.prefix" class="font-mono text-xs" placeholder="soloapi-backups" />
            </div>
          </div>
          <div class="grid gap-2 rounded-md border border-border bg-muted/30 p-3 text-xs text-muted-foreground md:grid-cols-2">
            <div>{{ t('settings.r2LastUpload') }}: <span class="font-mono">{{ r2Settings.last_upload_key || '-' }}</span></div>
            <div>{{ t('settings.r2LastUploadAt') }}: {{ formatTime(r2Settings.last_upload_at) }}</div>
            <div v-if="r2Settings.last_error" class="md:col-span-2 text-rose-600">{{ t('settings.r2LastError') }}: {{ r2Settings.last_error }}</div>
          </div>
          <div class="flex flex-wrap items-center gap-2">
            <Button :disabled="r2Saving" @click="saveR2Settings">
              <LoaderCircle v-if="r2Saving" class="mr-2 size-4 animate-spin" />
              <Save v-else class="mr-2 size-4" />
              {{ t('common.saveChanges') }}
            </Button>
            <Button variant="outline" :disabled="r2Testing" @click="testR2Settings">
              <LoaderCircle v-if="r2Testing" class="mr-2 size-4 animate-spin" />
              <CloudUpload v-else class="mr-2 size-4" />
              {{ t('settings.r2Test') }}
            </Button>
          </div>
        </CardContent>
      </Card>

      <!-- Backup list -->
      <Card class="border-border/60 shadow-sm">
        <CardHeader><CardTitle class="text-base font-medium">{{ t('settings.backupList') }}</CardTitle></CardHeader>
        <CardContent>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{{ t('settings.filename') }}</TableHead>
                <TableHead>{{ t('settings.size') }}</TableHead>
                <TableHead>{{ t('common.createdAt') }}</TableHead>
                <TableHead>{{ t('common.actions') }}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              <TableRow v-for="b in backups" :key="b.filename">
                <TableCell class="font-mono text-sm">{{ b.filename }}</TableCell>
                <TableCell class="text-sm">{{ formatSize(b.size_bytes) }}</TableCell>
                <TableCell class="text-sm text-muted-foreground">{{ formatTime(b.created_at) }}</TableCell>
                <TableCell>
                  <div class="flex items-center gap-1">
                    <Button variant="ghost" size="sm" :disabled="downloadingFilename === b.filename || restoringFilename === b.filename" @click="handleDownloadBackup(b.filename)"><LoaderCircle v-if="downloadingFilename === b.filename" class="size-4 animate-spin" /><Download v-else class="size-4" /></Button>
                    <Button variant="ghost" size="sm" :disabled="restoringFilename === b.filename" @click="handleRestore(b.filename)"><LoaderCircle v-if="restoringFilename === b.filename" class="size-4 animate-spin" /><RotateCcw v-else class="size-4" /><span class="ml-1">{{ t('settings.restore') }}</span></Button>
                    <Button variant="ghost" size="sm" class="text-rose-600" :disabled="restoringFilename === b.filename" @click="handleDelete(b.filename)"><Trash2 class="size-4" /></Button>
                  </div>
                </TableCell>
              </TableRow>
              <TableRow v-if="!isLoading && !backups.length"><TableCell colspan="4" class="py-14 text-center text-sm text-muted-foreground">{{ t('settings.noBackups') }}</TableCell></TableRow>
              <TableRow v-if="isLoading"><TableCell colspan="4" class="py-14 text-center text-sm text-muted-foreground"><LoaderCircle class="mr-2 inline size-4 animate-spin" />{{ t('common.loading') }}</TableCell></TableRow>
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </template>

    <!-- ─── Gateway settings tab ────────────────────────────────────────────── -->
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
          <CardHeader>
            <div class="flex items-center gap-2">
              <CreditCard class="size-4 text-muted-foreground" />
              <CardTitle class="text-base font-medium">{{ t('settings.mbdTitle') }}</CardTitle>
            </div>
            <p class="text-sm text-muted-foreground">{{ t('settings.mbdDescription') }}</p>
          </CardHeader>
          <CardContent class="space-y-4">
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
          <CardHeader>
            <div class="flex items-center gap-2">
              <CreditCard class="size-4 text-muted-foreground" />
              <CardTitle class="text-base font-medium">{{ t('settings.lemonTitle') }}</CardTitle>
            </div>
            <p class="text-sm text-muted-foreground">{{ t('settings.lemonDescription') }}</p>
          </CardHeader>
          <CardContent class="space-y-4">
            <div class="flex items-center justify-between">
              <Label>{{ t('settings.lemonEnabled') }}</Label>
              <Switch v-model:model-value="paymentSettings.lemonsqueezy_enabled" />
            </div>
            <div class="grid gap-4 sm:grid-cols-2">
              <div class="space-y-2">
                <Label>{{ t('settings.lemonStoreId') }}</Label>
                <Input
                  v-model="paymentSettings.lemonsqueezy_store_id"
                  class="font-mono text-xs"
                  :placeholder="t('settings.lemonStoreIdPlaceholder')"
                />
              </div>
              <div class="space-y-2">
                <Label>{{ t('settings.lemonVariantId') }}</Label>
                <Input
                  v-model="paymentSettings.lemonsqueezy_variant_id"
                  class="font-mono text-xs"
                  :placeholder="t('settings.lemonVariantIdPlaceholder')"
                />
              </div>
            </div>
            <div class="space-y-2">
              <Label>{{ t('settings.lemonApiKey') }}</Label>
              <div class="flex items-center gap-2">
                <Input
                  v-model="paymentSettings.lemonsqueezy_api_key"
                  :type="showLemonApiKey ? 'text' : 'password'"
                  class="flex-1 font-mono text-xs"
                  :placeholder="t('settings.lemonApiKeyPlaceholder')"
                />
                <Button variant="ghost" size="sm" class="shrink-0" @click="showLemonApiKey = !showLemonApiKey">
                  <Eye v-if="!showLemonApiKey" class="size-4" />
                  <EyeOff v-else class="size-4" />
                </Button>
              </div>
            </div>
            <div class="space-y-2">
              <Label>{{ t('settings.lemonSigningSecret') }}</Label>
              <div class="flex items-center gap-2">
                <Input
                  v-model="paymentSettings.lemonsqueezy_signing_secret"
                  :type="showLemonSigningSecret ? 'text' : 'password'"
                  class="flex-1 font-mono text-xs"
                  :placeholder="t('settings.lemonSigningSecretPlaceholder')"
                />
                <Button variant="ghost" size="sm" class="shrink-0" @click="showLemonSigningSecret = !showLemonSigningSecret">
                  <Eye v-if="!showLemonSigningSecret" class="size-4" />
                  <EyeOff v-else class="size-4" />
                </Button>
              </div>
              <p class="text-xs text-muted-foreground">{{ t('settings.lemonWebhookHelp') }}</p>
            </div>
            <div class="flex items-center justify-between">
              <Label>{{ t('settings.lemonTestMode') }}</Label>
              <Switch v-model:model-value="paymentSettings.lemonsqueezy_test_mode" />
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
              <CardTitle class="text-base font-medium">{{ t('settings.googleLoginTitle') }}</CardTitle>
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
    :description="t('settings.restoreConfirm', { file: restoreTarget })"
    :confirm-label="t('settings.restore')"
    :cancel-label="t('common.cancel')"
    variant="destructive"
    :loading="isRestoring"
    @confirm="confirmRestore"
    @cancel="restoreTarget = null"
  />
</template>
