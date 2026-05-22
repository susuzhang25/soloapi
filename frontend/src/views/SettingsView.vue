<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import {
  AlertTriangle,
  CheckCircle2,
  Database,
  Download,
  LoaderCircle,
  RefreshCw,
  RotateCcw,
  Trash2,
  Upload,
  Link,
  Eye,
  EyeOff,
} from 'lucide-vue-next'
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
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
  listBackups,
  deleteBackup,
  restoreBackup,
  uploadDatabaseBackup,
  downloadCurrentDatabase,
  downloadBackup,
  type BackupStatus,
  type BackupRecord,
} from '@/lib/settings-api'

const adminBaseUrl = useStorage('soloapi.admin.base-url', '')
const adminToken = useStorage('soloapi.admin.token', '')
const { t, locale } = useI18n()

const status = ref<BackupStatus | null>(null)
const backups = ref<BackupRecord[]>([])
const isLoading = ref(false)
const isBackingUp = ref(false)
const isUploading = ref(false)
const isDownloadingCurrent = ref(false)
const restoringFilename = ref<string | null>(null)
const downloadingFilename = ref<string | null>(null)
const uploadInput = ref<HTMLInputElement | null>(null)
const feedback = ref<{ type: 'success' | 'error'; message: string } | null>(null)

// ── Confirm dialogs ───────────────────────────────────────────────────────────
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
    setFeedback('success', t('settings.backupSuccess', { file: result.filename }))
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
</script>

<template>
  <div class="space-y-5">
    <div>
      <h1 class="text-xl font-semibold tracking-tight">{{ t('settings.title') }}</h1>
      <p class="mt-0.5 text-sm text-muted-foreground">{{ t('settings.description') }}</p>
    </div>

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
        <!-- Backend URL -->
        <div class="space-y-1.5">
          <label class="text-sm font-medium">{{ t('settings.backendUrl') }}</label>
          <div class="flex gap-2">
            <Input
              v-model="pendingBaseUrl"
              class="flex-1"
              :placeholder="t('settings.backendUrlPlaceholder')"
              @keydown.enter="saveBaseUrl"
            />
            <Button variant="outline" size="sm" @click="saveBaseUrl">
              {{ t('common.saveChanges') }}
            </Button>
            <Button
              variant="outline" size="sm"
              :disabled="isTesting"
              @click="testConnection"
            >
              <LoaderCircle v-if="isTesting" class="mr-1.5 size-3.5 animate-spin" />
              {{ isTesting ? t('settings.testingConnection') : t('settings.testConnection') }}
            </Button>
          </div>
          <p class="text-xs text-muted-foreground">{{ t('settings.backendUrlHelp') }}</p>
          <div
            v-if="testResult"
            :class="[
              'mt-1 flex items-center gap-1.5 text-xs',
              testResult.ok ? 'text-emerald-600' : 'text-rose-600',
            ]"
          >
            <CheckCircle2 v-if="testResult.ok" class="size-3.5" />
            <AlertTriangle v-else class="size-3.5" />
            {{ testResult.msg }}
          </div>
        </div>

        <!-- Current token (read-only) -->
        <div class="space-y-1.5">
          <label class="text-sm font-medium">{{ t('settings.adminToken') }}</label>
          <div class="flex items-center gap-2">
            <div
              class="flex-1 truncate rounded-md border border-border bg-muted/40 px-3 py-2 font-mono text-xs text-muted-foreground"
            >
              <template v-if="adminToken">
                {{ showToken ? adminToken : adminToken.slice(0, 8) + '••••••••••••••••••••' }}
              </template>
              <span v-else class="text-slate-400">{{ t('settings.noToken') }}</span>
            </div>
            <Button
              v-if="adminToken"
              variant="ghost" size="sm"
              class="shrink-0"
              @click="showToken = !showToken"
            >
              <Eye v-if="!showToken" class="size-4" />
              <EyeOff v-else class="size-4" />
            </Button>
          </div>
        </div>
      </CardContent>
    </Card>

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

    <!-- Backup settings -->
    <Card class="border-border/60 shadow-sm">
      <CardHeader>
        <div class="flex flex-wrap items-start justify-between gap-3">
          <div>
            <CardTitle class="text-base font-medium">{{ t('settings.backupTitle') }}</CardTitle>
            <p class="mt-1 text-sm text-muted-foreground">{{ t('settings.backupDescription') }}</p>
          </div>
          <div class="flex items-center gap-2">
            <Button variant="outline" size="sm" @click="fetchAll">
              <RefreshCw class="mr-2 size-4" />
              {{ t('common.refresh') }}
            </Button>
          </div>
        </div>
      </CardHeader>
      <CardContent class="space-y-4">
        <!-- Status row -->
        <div class="flex flex-wrap items-center gap-6">
          <div class="flex items-center gap-2">
            <span class="text-sm text-muted-foreground">{{ t('settings.frequency') }}</span>
            <Select
              :model-value="status?.frequency || 'weekly'"
              @update:model-value="handleFrequencyChange"
            >
              <SelectTrigger class="w-32">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem v-for="opt in frequencyOptions" :key="opt.value" :value="opt.value">
                  {{ opt.label }}
                </SelectItem>
              </SelectContent>
            </Select>
          </div>

          <div class="flex items-center gap-2 text-sm">
            <span class="text-muted-foreground">{{ t('settings.status') }}</span>
            <Badge :variant="status?.running ? 'default' : 'secondary'">
              {{ status?.running ? t('settings.running') : t('settings.stopped') }}
            </Badge>
          </div>

          <div class="text-sm">
            <span class="text-muted-foreground">{{ t('settings.lastBackup') }}: </span>
            <span class="font-medium">{{ formatTime(status?.last_backup_at) }}</span>
          </div>

          <div class="text-sm">
            <span class="text-muted-foreground">{{ t('settings.nextBackup') }}: </span>
            <span class="font-medium">{{ formatTime(status?.next_backup_at) }}</span>
          </div>
        </div>

        <!-- Backup now button -->
        <div class="flex flex-wrap items-center gap-2">
          <Button :disabled="isBackingUp" @click="handleBackupNow">
            <Database class="mr-2 size-4" />
            <LoaderCircle v-if="isBackingUp" class="mr-2 size-4 animate-spin" />
            {{ t('settings.backupNow') }}
          </Button>
          <Button variant="outline" :disabled="isDownloadingCurrent" @click="handleDownloadCurrent">
            <LoaderCircle v-if="isDownloadingCurrent" class="mr-2 size-4 animate-spin" />
            <Download v-else class="mr-2 size-4" />
            {{ t('settings.downloadDatabase') }}
          </Button>
          <Button variant="outline" :disabled="isUploading" @click="uploadInput?.click()">
            <LoaderCircle v-if="isUploading" class="mr-2 size-4 animate-spin" />
            <Upload v-else class="mr-2 size-4" />
            {{ t('settings.uploadDatabase') }}
          </Button>
          <input
            ref="uploadInput"
            class="hidden"
            type="file"
            accept=".db,.sqlite,.sqlite3,application/octet-stream"
            @change="handleUploadChange"
          />
        </div>
      </CardContent>
    </Card>

    <!-- Backup list -->
    <Card class="border-border/60 shadow-sm">
      <CardHeader>
        <CardTitle class="text-base font-medium">{{ t('settings.backupList') }}</CardTitle>
      </CardHeader>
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
                  <Button
                    variant="ghost"
                    size="sm"
                    :disabled="downloadingFilename === b.filename || restoringFilename === b.filename"
                    @click="handleDownloadBackup(b.filename)"
                  >
                    <LoaderCircle v-if="downloadingFilename === b.filename" class="size-4 animate-spin" />
                    <Download v-else class="size-4" />
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    :disabled="restoringFilename === b.filename"
                    @click="handleRestore(b.filename)"
                  >
                    <LoaderCircle v-if="restoringFilename === b.filename" class="size-4 animate-spin" />
                    <RotateCcw v-else class="size-4" />
                    <span class="ml-1">{{ t('settings.restore') }}</span>
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    class="text-rose-600"
                    :disabled="restoringFilename === b.filename"
                    @click="handleDelete(b.filename)"
                  >
                    <Trash2 class="size-4" />
                  </Button>
                </div>
              </TableCell>
            </TableRow>
            <TableRow v-if="!isLoading && !backups.length">
              <TableCell colspan="4" class="py-14 text-center text-sm text-muted-foreground">
                {{ t('settings.noBackups') }}
              </TableCell>
            </TableRow>
            <TableRow v-if="isLoading">
              <TableCell colspan="4" class="py-14 text-center text-sm text-muted-foreground">
                <LoaderCircle class="mr-2 inline size-4 animate-spin" />
                {{ t('common.loading') }}
              </TableCell>
            </TableRow>
          </TableBody>
        </Table>
      </CardContent>
    </Card>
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
