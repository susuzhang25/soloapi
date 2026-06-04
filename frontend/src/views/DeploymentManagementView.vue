<script setup lang="ts">
import { useStorage } from '@vueuse/core'
import {
  AlertTriangle,
  Cloud,
  KeyRound,
  LoaderCircle,
  RefreshCw,
  Server,
  ShieldCheck,
  Trash2,
} from 'lucide-vue-next'
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'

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
import {
  connectAliyun,
  connectCloudflare,
  connectLocalSSH,
  connectSSH,
  connectTencent,
  deleteDeploymentIntegration,
  listDeploymentIntegrations,
  refreshDeploymentIntegration,
  type DeploymentIntegration,
  type DeploymentPermission,
} from '@/lib/deployment-api'
import { cn } from '@/lib/utils'

const adminBaseUrl = useStorage('soloapi.admin.base-url', '')
const adminToken = useStorage('soloapi.admin.token', '')
const { t } = useI18n()

type DeployTab = 'cloudflare' | 'servers' | 'tokens'

const activeTab = ref<DeployTab>('cloudflare')
const integrations = ref<DeploymentIntegration[]>([])
const isLoading = ref(false)
const savingProvider = ref<string | null>(null)
const refreshingId = ref<string | null>(null)
const feedback = ref<{ type: 'success' | 'error'; message: string } | null>(null)
const selectedIntegrationId = ref('')
const cloudflareDialogOpen = ref(false)
const publicCloudDialogOpen = ref(false)
const sshDialogOpen = ref(false)
const publicCloudProvider = ref<'tencent' | 'aliyun'>('tencent')

const cloudflareForm = ref({
  name: 'Cloudflare',
  environment: 'shared' as DeploymentIntegration['environment'],
  account_id: '',
  api_token: '',
})

const tencentForm = ref({
  name: 'Tencent Cloud',
  environment: 'shared' as DeploymentIntegration['environment'],
  secret_id: '',
  secret_key: '',
  region: 'ap-guangzhou',
})

const aliyunForm = ref({
  name: 'Alibaba Cloud',
  environment: 'shared' as DeploymentIntegration['environment'],
  access_key_id: '',
  access_key_secret: '',
  region: 'cn-hangzhou',
})

const sshForm = ref({
  name: '',
  environment: 'dev' as DeploymentIntegration['environment'],
  host: '',
  port: 22,
  username: '',
  private_key: '',
  key_path: '',
})

const deployTabs: Array<{ id: DeployTab; label: string; icon: typeof Cloud }> = [
  { id: 'cloudflare', label: '云资源账号', icon: Cloud },
  { id: 'servers', label: 'SSH 主机', icon: Server },
  { id: 'tokens', label: '权限总览', icon: KeyRound },
]

const connection = computed(() => ({
  baseUrl: adminBaseUrl.value.trim(),
  token: adminToken.value.trim(),
}))

const cloudResourceIntegrations = computed(() => integrations.value.filter((item) => item.provider === 'cloudflare' || item.provider === 'tencent' || item.provider === 'aliyun'))
const serverIntegrations = computed(() => integrations.value.filter((item) => item.provider === 'ssh'))
const selectedIntegration = computed(() => {
  if (!selectedIntegrationId.value && integrations.value.length) return integrations.value[0]
  return integrations.value.find((item) => item.id === selectedIntegrationId.value) || null
})

function setFeedback(type: 'success' | 'error', message: string) {
  feedback.value = { type, message }
}

function providerLabel(provider: DeploymentIntegration['provider']) {
  if (provider === 'cloudflare') return 'Cloudflare'
  if (provider === 'tencent') return '腾讯云'
  if (provider === 'aliyun') return '阿里云'
  return 'SSH'
}

function statusLabel(status: DeploymentIntegration['status']) {
  if (status === 'healthy') return '正常'
  if (status === 'error') return '异常'
  return '未知'
}

function statusVariant(status: DeploymentIntegration['status']): 'default' | 'destructive' | 'secondary' {
  if (status === 'healthy') return 'default'
  if (status === 'error') return 'destructive'
  return 'secondary'
}

function environmentLabel(environment: DeploymentIntegration['environment'] | string | undefined) {
  if (environment === 'dev') return '开发'
  if (environment === 'staging') return '测试'
  if (environment === 'production') return '生产'
  return '共享'
}

function formatTime(ts: number | null | undefined) {
  if (!ts) return '-'
  return new Date(ts * 1000).toLocaleString()
}

function resourceText(permission: DeploymentPermission) {
  if (!permission.resources || Object.keys(permission.resources).length === 0) return '-'
  return JSON.stringify(permission.resources)
}

function openCloudflareDialog() {
  cloudflareDialogOpen.value = true
}

function openTencentDialog() {
  publicCloudProvider.value = 'tencent'
  publicCloudDialogOpen.value = true
}

function openSSHDialog() {
  sshDialogOpen.value = true
}

function capabilityBadges(item: DeploymentIntegration): Array<{ name: string; status: string; detail?: string }> {
  const capabilities = item.capabilities
  if (Array.isArray(capabilities)) return capabilities.slice(0, 6)
  if (!capabilities || typeof capabilities !== 'object') return []
  const docker = capabilities.docker
  const system = capabilities.system
  const postgresql = capabilities.postgresql
  const agents = capabilities.agent_cli || {}
  const badges: Array<{ name: string; status: string; detail?: string }> = [
    {
      name: 'Docker',
      status: docker?.available ? 'ok' : 'missing',
      detail: docker?.version || (docker?.compose ? 'Compose' : ''),
    },
    {
      name: '磁盘',
      status: system?.disk_free_gb ? `${system.disk_free_gb}GB` : 'unknown',
    },
    {
      name: '内存',
      status: system?.memory_gb ? `${system.memory_gb}GB` : 'unknown',
    },
  ]
  const installedAgents = Object.entries(agents).filter(([, value]) => value?.installed).map(([name]) => name)
  if (installedAgents.length) badges.push({ name: 'Agent', status: installedAgents.join(', ') })
  if (postgresql?.containers?.length) badges.push({ name: 'PostgreSQL', status: String(postgresql.containers.length) })
  return badges
}

function verifiedCapabilityCount(item: DeploymentIntegration) {
  const capabilities = capabilityBadges(item)
  return capabilities.filter((cap) => ['ok', 'active', 'healthy', 'available'].includes(String(cap.status).toLowerCase())).length
}

function effectivePermissionCount(item: DeploymentIntegration) {
  return item.permissions.length || verifiedCapabilityCount(item)
}

async function fetchIntegrations() {
  isLoading.value = true
  feedback.value = null
  try {
    integrations.value = await listDeploymentIntegrations(connection.value)
    if (!selectedIntegrationId.value && integrations.value.length) {
      selectedIntegrationId.value = integrations.value[0].id
    }
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    isLoading.value = false
  }
}

async function handleCloudflareConnect() {
  if (!cloudflareForm.value.api_token.trim()) {
    setFeedback('error', '请填写 Cloudflare API Token')
    return
  }
  savingProvider.value = 'cloudflare'
  feedback.value = null
  try {
    const created = await connectCloudflare(connection.value, {
      name: cloudflareForm.value.name,
      environment: cloudflareForm.value.environment,
      account_id: cloudflareForm.value.account_id,
      api_token: cloudflareForm.value.api_token,
    })
    cloudflareForm.value.api_token = ''
    selectedIntegrationId.value = created.id
    cloudflareDialogOpen.value = false
    setFeedback('success', 'Cloudflare 已接入并完成权限探测')
    await fetchIntegrations()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    savingProvider.value = null
  }
}

async function handleTencentConnect() {
  if (!tencentForm.value.secret_id.trim() || !tencentForm.value.secret_key.trim()) {
    setFeedback('error', '请填写腾讯云 SecretId 和 SecretKey')
    return
  }
  savingProvider.value = 'tencent'
  feedback.value = null
  try {
    const created = await connectTencent(connection.value, { ...tencentForm.value })
    tencentForm.value.secret_key = ''
    selectedIntegrationId.value = created.id
    publicCloudDialogOpen.value = false
    setFeedback('success', '腾讯云密钥已保存并完成服务器权限探测')
    await fetchIntegrations()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    savingProvider.value = null
  }
}

async function handleAliyunConnect() {
  if (!aliyunForm.value.access_key_id.trim() || !aliyunForm.value.access_key_secret.trim()) {
    setFeedback('error', '请填写阿里云 AccessKey ID 和 AccessKey Secret')
    return
  }
  savingProvider.value = 'aliyun'
  feedback.value = null
  try {
    const created = await connectAliyun(connection.value, { ...aliyunForm.value })
    aliyunForm.value.access_key_secret = ''
    selectedIntegrationId.value = created.id
    publicCloudDialogOpen.value = false
    setFeedback('success', '阿里云密钥已保存并完成云资源权限探测')
    await fetchIntegrations()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    savingProvider.value = null
  }
}

async function handlePublicCloudConnect() {
  if (publicCloudProvider.value === 'aliyun') {
    await handleAliyunConnect()
  } else {
    await handleTencentConnect()
  }
}

async function handleSSHConnect() {
  if (!sshForm.value.host.trim()) {
    setFeedback('error', '请填写 SSH 主机或本机 SSH alias')
    return
  }
  savingProvider.value = 'ssh'
  feedback.value = null
  try {
    const created = await connectSSH(connection.value, { ...sshForm.value })
    sshForm.value.private_key = ''
    selectedIntegrationId.value = created.id
    sshDialogOpen.value = false
    setFeedback('success', 'SSH 服务器已接入并完成能力探测')
    await fetchIntegrations()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    savingProvider.value = null
  }
}

async function handleLocalSSHConnect() {
  savingProvider.value = 'ssh-local'
  feedback.value = null
  try {
    const created = await connectLocalSSH(connection.value)
    activeTab.value = 'servers'
    selectedIntegrationId.value = created.id
    setFeedback('success', '本机已内置为 SSH 开发环境')
    await fetchIntegrations()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    savingProvider.value = null
  }
}

async function handleRefresh(integration: DeploymentIntegration) {
  refreshingId.value = integration.id
  feedback.value = null
  try {
    const updated = await refreshDeploymentIntegration(connection.value, integration.id)
    selectedIntegrationId.value = updated.id
    setFeedback('success', `${integration.name} 已重新探测`)
    await fetchIntegrations()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    refreshingId.value = null
  }
}

async function handleDelete(integration: DeploymentIntegration) {
  if (!window.confirm(`删除 ${integration.name || providerLabel(integration.provider)}？`)) return
  feedback.value = null
  try {
    await deleteDeploymentIntegration(connection.value, integration.id)
    if (selectedIntegrationId.value === integration.id) selectedIntegrationId.value = ''
    setFeedback('success', '集成已删除')
    await fetchIntegrations()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  }
}

onMounted(fetchIntegrations)
</script>

<template>
  <div class="space-y-5">
    <div class="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
      <div>
        <h1 class="text-2xl font-semibold tracking-normal text-slate-900">{{ t('layout.nav.deployments') }}</h1>
        <p class="mt-1 text-sm text-slate-500">{{ t('platformOps.deployments.description') }}</p>
      </div>
      <Button variant="outline" :disabled="isLoading" @click="fetchIntegrations">
        <LoaderCircle v-if="isLoading" class="size-4 animate-spin" />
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
      <ShieldCheck v-if="feedback.type === 'success'" class="mt-0.5 size-4 shrink-0" />
      <AlertTriangle v-else class="mt-0.5 size-4 shrink-0" />
      <span>{{ feedback.message }}</span>
    </div>

    <div class="grid gap-3 md:grid-cols-3">
      <div class="rounded-md border border-slate-200 bg-white px-4 py-3">
        <div class="text-xs text-slate-500">云资源账号</div>
        <div class="mt-1 text-xl font-semibold text-slate-900">{{ cloudResourceIntegrations.length }}</div>
      </div>
      <div class="rounded-md border border-slate-200 bg-white px-4 py-3">
        <div class="text-xs text-slate-500">SSH 主机</div>
        <div class="mt-1 text-xl font-semibold text-slate-900">{{ serverIntegrations.length }}</div>
      </div>
      <div class="rounded-md border border-slate-200 bg-white px-4 py-3">
        <div class="text-xs text-slate-500">可用权限组</div>
        <div class="mt-1 text-xl font-semibold text-slate-900">
          {{ integrations.reduce((sum, item) => sum + effectivePermissionCount(item), 0) }}
        </div>
      </div>
    </div>

    <div class="inline-flex rounded-md border border-slate-200 bg-white p-1">
      <button
        v-for="tab in deployTabs"
        :key="tab.id"
        :class="cn(
          'flex h-8 items-center gap-2 rounded px-3 text-sm text-slate-500',
          activeTab === tab.id && 'bg-slate-100 text-slate-900'
        )"
        @click="activeTab = tab.id"
      >
        <component :is="tab.icon" class="size-4" />
          {{ tab.label }}
      </button>
    </div>

    <section v-if="activeTab === 'cloudflare'" class="space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="text-sm text-slate-500">云资源账号用于 DNS、域名、证书、对象存储和云资源发现。</div>
        <div class="flex flex-wrap gap-2">
          <Button variant="outline" @click="openCloudflareDialog">
            <Cloud class="size-4" />
            添加 Cloudflare
          </Button>
          <Button @click="openTencentDialog">
            <Server class="size-4" />
            添加公有云
          </Button>
        </div>
      </div>
      <Card>
        <CardHeader>
          <CardTitle class="text-base">云资源账号</CardTitle>
        </CardHeader>
        <CardContent>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>名称</TableHead>
                <TableHead>状态</TableHead>
                <TableHead>Token</TableHead>
                <TableHead>权限/能力</TableHead>
                <TableHead>最后探测</TableHead>
                <TableHead class="text-right">操作</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              <TableRow v-for="item in cloudResourceIntegrations" :key="item.id">
                <TableCell class="font-medium">{{ item.name }}</TableCell>
                <TableCell><Badge :variant="statusVariant(item.status)">{{ statusLabel(item.status) }}</Badge></TableCell>
                <TableCell class="font-mono text-xs">{{ item.secret_preview.api_token || item.secret_preview.secret_id || item.secret_preview.access_key_id || '-' }}</TableCell>
                <TableCell>{{ effectivePermissionCount(item) }}</TableCell>
                <TableCell>{{ formatTime(item.last_checked_at) }}</TableCell>
                <TableCell>
                  <div class="flex justify-end gap-1">
                    <Button variant="ghost" size="icon-sm" :disabled="refreshingId === item.id" @click="handleRefresh(item)">
                      <LoaderCircle v-if="refreshingId === item.id" class="size-4 animate-spin" />
                      <RefreshCw v-else class="size-4" />
                    </Button>
                    <Button variant="ghost" size="icon-sm" @click="handleDelete(item)">
                      <Trash2 class="size-4" />
                    </Button>
                  </div>
                </TableCell>
              </TableRow>
              <TableRow v-if="!cloudResourceIntegrations.length">
                <TableCell colspan="6" class="h-20 text-center text-slate-500">暂无云资源账号</TableCell>
              </TableRow>
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </section>

    <section v-if="activeTab === 'servers'" class="space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="text-sm text-slate-500">SSH 主机承载 Docker、PostgreSQL 和 Agent Runtime；本机也通过 localhost SSH 接入。</div>
        <div class="flex flex-wrap gap-2">
          <Button variant="outline" :disabled="savingProvider === 'ssh-local'" @click="handleLocalSSHConnect">
            <LoaderCircle v-if="savingProvider === 'ssh-local'" class="size-4 animate-spin" />
            <Server v-else class="size-4" />
            添加本机
          </Button>
          <Button @click="openSSHDialog">
            <KeyRound class="size-4" />
            添加 SSH 主机
          </Button>
        </div>
      </div>

      <Card>
        <CardHeader>
          <CardTitle class="text-base">服务器接入列表</CardTitle>
        </CardHeader>
        <CardContent>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>名称</TableHead>
                <TableHead>类型</TableHead>
                <TableHead>状态</TableHead>
                <TableHead>能力</TableHead>
                <TableHead>最后探测</TableHead>
                <TableHead class="text-right">操作</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              <TableRow v-for="item in serverIntegrations" :key="item.id">
                <TableCell class="font-medium">{{ item.name }}</TableCell>
                <TableCell>{{ providerLabel(item.provider) }}</TableCell>
                <TableCell><Badge :variant="statusVariant(item.status)">{{ statusLabel(item.status) }}</Badge></TableCell>
                <TableCell>
                  <div class="flex flex-wrap gap-1">
                    <Badge v-for="cap in capabilityBadges(item)" :key="`${item.id}-${cap.name}`" variant="outline">
                      {{ cap.name }}: {{ cap.status }}
                    </Badge>
                  </div>
                </TableCell>
                <TableCell>{{ formatTime(item.last_checked_at) }}</TableCell>
                <TableCell>
                  <div class="flex justify-end gap-1">
                    <Button variant="ghost" size="icon-sm" :disabled="refreshingId === item.id" @click="handleRefresh(item)">
                      <LoaderCircle v-if="refreshingId === item.id" class="size-4 animate-spin" />
                      <RefreshCw v-else class="size-4" />
                    </Button>
                    <Button variant="ghost" size="icon-sm" @click="handleDelete(item)">
                      <Trash2 class="size-4" />
                    </Button>
                  </div>
                </TableCell>
              </TableRow>
              <TableRow v-if="!serverIntegrations.length">
                <TableCell colspan="6" class="h-20 text-center text-slate-500">暂无 SSH 主机</TableCell>
              </TableRow>
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </section>

    <section v-if="activeTab === 'tokens'" class="grid gap-5 xl:grid-cols-[340px_minmax(0,1fr)]">
      <Card>
        <CardHeader>
          <CardTitle class="text-base">已接入令牌</CardTitle>
        </CardHeader>
        <CardContent class="space-y-2">
          <button
            v-for="item in integrations"
            :key="item.id"
            :class="cn(
              'flex w-full items-center justify-between rounded-md border px-3 py-2 text-left text-sm',
              selectedIntegration?.id === item.id ? 'border-slate-900 bg-slate-50' : 'border-slate-200 bg-white hover:bg-slate-50'
            )"
            @click="selectedIntegrationId = item.id"
          >
            <span>
              <span class="block font-medium text-slate-900">{{ item.name }}</span>
              <span class="text-xs text-slate-500">{{ providerLabel(item.provider) }} · {{ environmentLabel(item.environment) }} · {{ formatTime(item.last_checked_at) }}</span>
            </span>
            <Badge :variant="statusVariant(item.status)">{{ statusLabel(item.status) }}</Badge>
          </button>
          <div v-if="!integrations.length" class="rounded-md border border-dashed border-slate-200 px-3 py-8 text-center text-sm text-slate-500">
            暂无令牌
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle class="text-base">
            {{ selectedIntegration ? `${selectedIntegration.name} 权限列表` : '权限列表' }}
          </CardTitle>
        </CardHeader>
        <CardContent class="space-y-4">
          <div v-if="selectedIntegration?.last_error" class="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800">
            {{ selectedIntegration.last_error }}
          </div>

          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>权限</TableHead>
                <TableHead>范围</TableHead>
                <TableHead>效果</TableHead>
                <TableHead>资源</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              <TableRow v-for="permission in selectedIntegration?.permissions || []" :key="`${permission.name}-${permission.scope}-${permission.label}`">
                <TableCell class="font-medium">{{ permission.name }}</TableCell>
                <TableCell>{{ permission.scope || permission.label || '-' }}</TableCell>
                <TableCell>
                  <Badge :variant="permission.effect === 'deny' ? 'destructive' : 'outline'">{{ permission.effect || 'allow' }}</Badge>
                </TableCell>
                <TableCell class="max-w-[360px] truncate font-mono text-xs" :title="resourceText(permission)">
                  {{ resourceText(permission) }}
                </TableCell>
              </TableRow>
              <TableRow v-if="!selectedIntegration || !selectedIntegration.permissions.length">
                <TableCell colspan="4" class="h-24 text-center text-slate-500">
                  没有读取到令牌策略；Cloudflare 已通过资源探测确认账号、域名、D1、R2 或 Pages 权限。
                </TableCell>
              </TableRow>
            </TableBody>
          </Table>

          <div v-if="selectedIntegration && capabilityBadges(selectedIntegration).length" class="space-y-2">
            <div class="text-sm font-medium text-slate-900">能力探测</div>
            <div class="flex flex-wrap gap-2">
              <Badge v-for="cap in capabilityBadges(selectedIntegration)" :key="`${cap.name}-${cap.status}`" variant="outline">
                {{ cap.name }}: {{ cap.status }}{{ cap.detail ? ` · ${cap.detail}` : '' }}
              </Badge>
            </div>
          </div>
        </CardContent>
      </Card>
    </section>

    <Dialog v-model:open="cloudflareDialogOpen">
      <DialogContent class="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>添加 Cloudflare</DialogTitle>
          <DialogDescription>接入后可用于 D1、R2、Workers、域名和 DNS 自动化。</DialogDescription>
        </DialogHeader>
        <div class="space-y-4">
          <div class="space-y-1.5">
            <Label>名称</Label>
            <Input v-model="cloudflareForm.name" />
          </div>
          <div class="space-y-1.5">
            <Label>默认环境</Label>
            <select v-model="cloudflareForm.environment" class="h-9 w-full rounded-md border border-slate-200 bg-white px-3 text-sm">
              <option value="shared">共享</option>
              <option value="dev">开发</option>
              <option value="staging">测试</option>
              <option value="production">生产</option>
            </select>
          </div>
          <div class="space-y-1.5">
            <Label>Account ID</Label>
            <Input v-model="cloudflareForm.account_id" placeholder="可选；用于后续 R2/Workers/Pages 自动化" />
          </div>
          <div class="space-y-1.5">
            <Label>API Token</Label>
            <Textarea
              v-model="cloudflareForm.api_token"
              autocomplete="off"
              autocapitalize="off"
              spellcheck="false"
              class="min-h-24 font-mono text-xs"
              placeholder="粘贴 Cloudflare API Token"
            />
          </div>
        </div>
        <DialogFooter>
          <Button variant="secondary" @click="cloudflareDialogOpen = false">取消</Button>
          <Button :disabled="savingProvider === 'cloudflare'" @click="handleCloudflareConnect">
            <LoaderCircle v-if="savingProvider === 'cloudflare'" class="size-4 animate-spin" />
            <ShieldCheck v-else class="size-4" />
            保存并获取权限
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <Dialog v-model:open="publicCloudDialogOpen">
      <DialogContent class="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>添加公有云账号</DialogTitle>
          <DialogDescription>先支持腾讯云和阿里云，用于云服务器发现、DNS、证书和对象存储等云资源管理。</DialogDescription>
        </DialogHeader>
        <div class="space-y-4">
          <div class="space-y-1.5">
            <Label>云厂商</Label>
            <select v-model="publicCloudProvider" class="h-9 w-full rounded-md border border-slate-200 bg-white px-3 text-sm">
              <option value="tencent">腾讯云</option>
              <option value="aliyun">阿里云</option>
            </select>
          </div>
          <div class="grid gap-4 sm:grid-cols-2">
            <div class="space-y-1.5">
              <Label>名称</Label>
              <Input v-if="publicCloudProvider === 'tencent'" v-model="tencentForm.name" />
              <Input v-else v-model="aliyunForm.name" />
            </div>
            <div class="space-y-1.5">
              <Label>默认环境</Label>
              <select v-if="publicCloudProvider === 'tencent'" v-model="tencentForm.environment" class="h-9 w-full rounded-md border border-slate-200 bg-white px-3 text-sm">
                <option value="shared">共享</option>
                <option value="dev">开发</option>
                <option value="staging">测试</option>
                <option value="production">生产</option>
              </select>
              <select v-else v-model="aliyunForm.environment" class="h-9 w-full rounded-md border border-slate-200 bg-white px-3 text-sm">
                <option value="shared">共享</option>
                <option value="dev">开发</option>
                <option value="staging">测试</option>
                <option value="production">生产</option>
              </select>
            </div>
          </div>
          <div class="space-y-1.5">
            <Label>地域</Label>
            <Input v-if="publicCloudProvider === 'tencent'" v-model="tencentForm.region" placeholder="ap-guangzhou" />
            <Input v-else v-model="aliyunForm.region" placeholder="cn-hangzhou" />
          </div>
          <div v-if="publicCloudProvider === 'tencent'" class="space-y-1.5">
            <Label>SecretId</Label>
            <Input v-model="tencentForm.secret_id" autocomplete="off" autocapitalize="off" spellcheck="false" />
          </div>
          <div v-if="publicCloudProvider === 'tencent'" class="space-y-1.5">
            <Label>SecretKey</Label>
            <Textarea
              v-model="tencentForm.secret_key"
              autocomplete="off"
              autocapitalize="off"
              spellcheck="false"
              class="min-h-20 font-mono text-xs"
            />
          </div>
          <div v-if="publicCloudProvider === 'aliyun'" class="space-y-1.5">
            <Label>AccessKey ID</Label>
            <Input v-model="aliyunForm.access_key_id" autocomplete="off" autocapitalize="off" spellcheck="false" />
          </div>
          <div v-if="publicCloudProvider === 'aliyun'" class="space-y-1.5">
            <Label>AccessKey Secret</Label>
            <Textarea
              v-model="aliyunForm.access_key_secret"
              autocomplete="off"
              autocapitalize="off"
              spellcheck="false"
              class="min-h-20 font-mono text-xs"
            />
          </div>
        </div>
        <DialogFooter>
          <Button variant="secondary" @click="publicCloudDialogOpen = false">取消</Button>
          <Button :disabled="savingProvider === 'tencent' || savingProvider === 'aliyun'" @click="handlePublicCloudConnect">
            <LoaderCircle v-if="savingProvider === 'tencent' || savingProvider === 'aliyun'" class="size-4 animate-spin" />
            <ShieldCheck v-else class="size-4" />
            保存并探测云资源权限
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <Dialog v-model:open="sshDialogOpen">
      <DialogContent class="sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>添加 SSH 主机</DialogTitle>
          <DialogDescription>SSH 主机用于远端 Docker、PostgreSQL 和 Agent Runtime 管理。</DialogDescription>
        </DialogHeader>
        <div class="space-y-4">
          <Button variant="outline" class="w-full" :disabled="savingProvider === 'ssh-local'" @click="handleLocalSSHConnect">
            <LoaderCircle v-if="savingProvider === 'ssh-local'" class="size-4 animate-spin" />
            <Server v-else class="size-4" />
            内置本机 SSH
          </Button>
          <div class="grid gap-4 sm:grid-cols-2">
            <div class="space-y-1.5">
              <Label>名称</Label>
              <Input v-model="sshForm.name" placeholder="生产服务器" />
            </div>
            <div class="space-y-1.5">
              <Label>端口</Label>
              <Input v-model.number="sshForm.port" type="number" min="1" />
            </div>
          </div>
          <div class="space-y-1.5">
            <Label>默认环境</Label>
            <select v-model="sshForm.environment" class="h-9 w-full rounded-md border border-slate-200 bg-white px-3 text-sm">
              <option value="shared">共享</option>
              <option value="dev">开发</option>
              <option value="staging">测试</option>
              <option value="production">生产</option>
            </select>
          </div>
          <div class="grid gap-4 sm:grid-cols-2">
            <div class="space-y-1.5">
              <Label>主机</Label>
              <Input v-model="sshForm.host" placeholder="1.2.3.4 或 example.com" />
            </div>
            <div class="space-y-1.5">
              <Label>用户名</Label>
              <Input v-model="sshForm.username" placeholder="可选；留空时使用本机 SSH 配置" />
            </div>
          </div>
          <div class="space-y-1.5">
            <Label>私钥内容</Label>
            <Textarea
              v-model="sshForm.private_key"
              autocomplete="off"
              autocapitalize="off"
              spellcheck="false"
              class="min-h-24 font-mono text-xs"
              placeholder="-----BEGIN OPENSSH PRIVATE KEY-----"
            />
          </div>
          <div class="space-y-1.5">
            <Label>或私钥路径</Label>
            <Input v-model="sshForm.key_path" placeholder="/root/.ssh/id_rsa" />
          </div>
          <p class="text-xs text-slate-500">私钥和路径都留空时，会直接调用本机 ssh 配置或 ssh-agent，例如 host 填写 soloapi测试容器。</p>
        </div>
        <DialogFooter>
          <Button variant="secondary" @click="sshDialogOpen = false">取消</Button>
          <Button :disabled="savingProvider === 'ssh'" @click="handleSSHConnect">
            <LoaderCircle v-if="savingProvider === 'ssh'" class="size-4 animate-spin" />
            <ShieldCheck v-else class="size-4" />
            保存并探测服务器能力
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  </div>
</template>
