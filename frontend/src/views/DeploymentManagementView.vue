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
  connectCloudflare,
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

const cloudflareForm = ref({
  name: 'Cloudflare',
  account_id: '',
  api_token: '',
})

const tencentForm = ref({
  name: 'Tencent Cloud',
  secret_id: '',
  secret_key: '',
  region: 'ap-guangzhou',
})

const sshForm = ref({
  name: '',
  host: '',
  port: 22,
  username: '',
  private_key: '',
  key_path: '',
})

const deployTabs: Array<{ id: DeployTab; labelKey: string; icon: typeof Cloud }> = [
  { id: 'cloudflare', labelKey: 'platformOps.deployments.tabs.cloudflare', icon: Cloud },
  { id: 'servers', labelKey: 'platformOps.deployments.tabs.servers', icon: Server },
  { id: 'tokens', labelKey: 'platformOps.deployments.tabs.tokens', icon: KeyRound },
]

const connection = computed(() => ({
  baseUrl: adminBaseUrl.value.trim(),
  token: adminToken.value.trim(),
}))

const cloudflareIntegrations = computed(() => integrations.value.filter((item) => item.provider === 'cloudflare'))
const serverIntegrations = computed(() => integrations.value.filter((item) => item.provider === 'tencent' || item.provider === 'ssh'))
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

function formatTime(ts: number | null | undefined) {
  if (!ts) return '-'
  return new Date(ts * 1000).toLocaleString()
}

function resourceText(permission: DeploymentPermission) {
  if (!permission.resources || Object.keys(permission.resources).length === 0) return '-'
  return JSON.stringify(permission.resources)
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
      account_id: cloudflareForm.value.account_id,
      api_token: cloudflareForm.value.api_token,
    })
    cloudflareForm.value.api_token = ''
    selectedIntegrationId.value = created.id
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
    setFeedback('success', '腾讯云密钥已保存并完成服务器权限探测')
    await fetchIntegrations()
  } catch (error) {
    setFeedback('error', error instanceof Error ? error.message : String(error))
  } finally {
    savingProvider.value = null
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
    setFeedback('success', 'SSH 服务器已接入并完成能力探测')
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
        <div class="text-xs text-slate-500">Cloudflare</div>
        <div class="mt-1 text-xl font-semibold text-slate-900">{{ cloudflareIntegrations.length }}</div>
      </div>
      <div class="rounded-md border border-slate-200 bg-white px-4 py-3">
        <div class="text-xs text-slate-500">云服务器/SSH</div>
        <div class="mt-1 text-xl font-semibold text-slate-900">{{ serverIntegrations.length }}</div>
      </div>
      <div class="rounded-md border border-slate-200 bg-white px-4 py-3">
        <div class="text-xs text-slate-500">可用权限组</div>
        <div class="mt-1 text-xl font-semibold text-slate-900">
          {{ integrations.reduce((sum, item) => sum + item.permissions.length, 0) }}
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
          {{ t(tab.labelKey) }}
      </button>
    </div>

    <section v-if="activeTab === 'cloudflare'" class="grid gap-5 xl:grid-cols-[420px_minmax(0,1fr)]">
      <Card>
        <CardHeader>
          <CardTitle class="flex items-center gap-2 text-base">
            <Cloud class="size-4" />
            一键接入 Cloudflare
          </CardTitle>
        </CardHeader>
        <CardContent class="space-y-4">
          <div class="space-y-1.5">
            <Label>名称</Label>
            <Input v-model="cloudflareForm.name" />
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
          <Button class="w-full" :disabled="savingProvider === 'cloudflare'" @click="handleCloudflareConnect">
            <LoaderCircle v-if="savingProvider === 'cloudflare'" class="size-4 animate-spin" />
            <ShieldCheck v-else class="size-4" />
            保存并获取权限
          </Button>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle class="text-base">Cloudflare 接入账号</CardTitle>
        </CardHeader>
        <CardContent>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>名称</TableHead>
                <TableHead>状态</TableHead>
                <TableHead>Token</TableHead>
                <TableHead>权限</TableHead>
                <TableHead>最后探测</TableHead>
                <TableHead class="text-right">操作</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              <TableRow v-for="item in cloudflareIntegrations" :key="item.id">
                <TableCell class="font-medium">{{ item.name }}</TableCell>
                <TableCell><Badge :variant="statusVariant(item.status)">{{ statusLabel(item.status) }}</Badge></TableCell>
                <TableCell class="font-mono text-xs">{{ item.secret_preview.api_token || '-' }}</TableCell>
                <TableCell>{{ item.permissions.length }}</TableCell>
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
              <TableRow v-if="!cloudflareIntegrations.length">
                <TableCell colspan="6" class="h-20 text-center text-slate-500">还没有 Cloudflare 集成</TableCell>
              </TableRow>
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </section>

    <section v-if="activeTab === 'servers'" class="grid gap-5 xl:grid-cols-2">
      <Card>
        <CardHeader>
          <CardTitle class="flex items-center gap-2 text-base">
            <Server class="size-4" />
            添加腾讯云密钥
          </CardTitle>
        </CardHeader>
        <CardContent class="space-y-4">
          <div class="grid gap-4 sm:grid-cols-2">
            <div class="space-y-1.5">
              <Label>名称</Label>
              <Input v-model="tencentForm.name" />
            </div>
            <div class="space-y-1.5">
              <Label>地域</Label>
              <Input v-model="tencentForm.region" placeholder="ap-guangzhou" />
            </div>
          </div>
          <div class="space-y-1.5">
            <Label>SecretId</Label>
            <Input v-model="tencentForm.secret_id" autocomplete="off" autocapitalize="off" spellcheck="false" />
          </div>
          <div class="space-y-1.5">
            <Label>SecretKey</Label>
            <Textarea
              v-model="tencentForm.secret_key"
              autocomplete="off"
              autocapitalize="off"
              spellcheck="false"
              class="min-h-20 font-mono text-xs"
            />
          </div>
          <Button class="w-full" :disabled="savingProvider === 'tencent'" @click="handleTencentConnect">
            <LoaderCircle v-if="savingProvider === 'tencent'" class="size-4 animate-spin" />
            <ShieldCheck v-else class="size-4" />
            保存并探测 CVM 权限
          </Button>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle class="flex items-center gap-2 text-base">
            <KeyRound class="size-4" />
            添加 SSH 连接
          </CardTitle>
        </CardHeader>
        <CardContent class="space-y-4">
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
          <Button class="w-full" :disabled="savingProvider === 'ssh'" @click="handleSSHConnect">
            <LoaderCircle v-if="savingProvider === 'ssh'" class="size-4 animate-spin" />
            <ShieldCheck v-else class="size-4" />
            保存并探测服务器能力
          </Button>
        </CardContent>
      </Card>

      <Card class="xl:col-span-2">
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
                    <Badge v-for="cap in item.capabilities.slice(0, 4)" :key="`${item.id}-${cap.name}`" variant="outline">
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
                <TableCell colspan="6" class="h-20 text-center text-slate-500">还没有云服务器或 SSH 集成</TableCell>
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
              <span class="text-xs text-slate-500">{{ providerLabel(item.provider) }} · {{ formatTime(item.last_checked_at) }}</span>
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
                  没有读取到权限列表；如果 Cloudflare 只验证成功但这里为空，请给令牌增加 User API Tokens Read 后重新探测。
                </TableCell>
              </TableRow>
            </TableBody>
          </Table>

          <div v-if="selectedIntegration?.capabilities.length" class="space-y-2">
            <div class="text-sm font-medium text-slate-900">能力探测</div>
            <div class="flex flex-wrap gap-2">
              <Badge v-for="cap in selectedIntegration.capabilities" :key="`${cap.name}-${cap.status}`" variant="outline">
                {{ cap.name }}: {{ cap.status }}{{ cap.detail ? ` · ${cap.detail}` : '' }}
              </Badge>
            </div>
          </div>
        </CardContent>
      </Card>
    </section>
  </div>
</template>
