<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useStorage } from '@vueuse/core'
import { Bot, CheckCircle2, Download, Play, RefreshCw, Save, Server, Settings2, Terminal, X } from 'lucide-vue-next'

import {
  activateAgentModelProfile,
  checkAgentRuntime,
  configureSoloAPIProfile,
  createAgentMessage,
  createAgentSession,
  detectDeploymentAgents,
  detectLocalAgents,
  installLocalAgent,
  listAgentModelProfiles,
  listAgentRuntimes,
  listAgentSessions,
  listWorkspaceProducts,
  updateAgentRuntime,
  type AgentModelProfile,
  type AgentRuntime,
  type AgentRuntimeStatus,
  type AgentSession,
  type WorkspaceProductOption,
} from '@/lib/agent-api'
import { listDeploymentIntegrations, type DeploymentIntegration } from '@/lib/deployment-api'

const adminToken = useStorage('soloapi.admin.token', '')
const adminBaseUrl = useStorage('soloapi.admin.baseUrl', '')
const config = computed(() => ({ baseUrl: adminBaseUrl.value, token: adminToken.value }))

const runtimes = ref<AgentRuntime[]>([])
const sessions = ref<AgentSession[]>([])
const integrations = ref<DeploymentIntegration[]>([])
const workspaceProducts = ref<WorkspaceProductOption[]>([])
const loading = ref(false)
const actionLoading = ref('')
const error = ref('')
const selectedSshId = ref('')
const editingRuntime = ref<AgentRuntime | null>(null)
const modelDraft = reactive({ display_name: '', default_model: '', configured_models: '', enabled: true })
const newSession = reactive({ workspace_product_id: '', runtime_id: '', title: '', goal: '', workdir: '' })
const selectedSessionId = ref('')
const messageDraft = ref('')
const modelProfiles = ref<AgentModelProfile[]>([])

const sshIntegrations = computed(() => integrations.value.filter((item) => item.provider === 'ssh'))
const selectedSession = computed(() => sessions.value.find((item) => item.id === selectedSessionId.value) || null)
const profileReadyCliNames = new Set(['claude', 'opencode'])

const statusClass: Record<AgentRuntimeStatus, string> = {
  available: 'border-emerald-200 bg-emerald-50 text-emerald-700',
  not_installed: 'border-slate-200 bg-slate-100 text-slate-500',
  misconfigured: 'border-amber-200 bg-amber-50 text-amber-700',
  error: 'border-rose-200 bg-rose-50 text-rose-700',
  disabled: 'border-slate-200 bg-slate-100 text-slate-500',
}

function formatTime(value: number | null) {
  if (!value) return '-'
  return new Date(value * 1000).toLocaleString()
}

function mergeRuntimeRows(current: AgentRuntime[], incoming: AgentRuntime[]) {
  const rows = new Map(current.map((item) => [item.id, item]))
  for (const item of incoming) rows.set(item.id, item)
  return Array.from(rows.values())
}

async function loadRuntimes() {
  const runtimeRows = await listAgentRuntimes(config.value)
  runtimes.value = runtimeRows
}

async function loadSupportingData() {
  const [integrationResult, productResult, sessionResult] = await Promise.allSettled([
    listDeploymentIntegrations(config.value),
    listWorkspaceProducts(config.value),
    listAgentSessions(config.value),
  ])
  if (integrationResult.status === 'fulfilled') {
    integrations.value = Array.isArray(integrationResult.value) ? integrationResult.value : []
  }
  if (productResult.status === 'fulfilled') {
    workspaceProducts.value = Array.isArray(productResult.value) ? productResult.value : []
  }
  if (sessionResult.status === 'fulfilled') {
    sessions.value = Array.isArray(sessionResult.value) ? sessionResult.value : []
  }
  if (!selectedSshId.value && sshIntegrations.value[0]) selectedSshId.value = sshIntegrations.value[0].id
}

async function loadAll() {
  loading.value = true
  error.value = ''
  try {
    await loadRuntimes()
    await loadSupportingData()
  } catch (e) {
    error.value = e instanceof Error ? e.message : '加载失败'
  } finally {
    loading.value = false
  }
}

async function runDetectLocal() {
  actionLoading.value = 'local'
  error.value = ''
  try {
    const detected = await detectLocalAgents(config.value)
    runtimes.value = mergeRuntimeRows(runtimes.value, detected)
    void loadSupportingData()
  } catch (e) {
    error.value = e instanceof Error ? e.message : '检测失败'
  } finally {
    actionLoading.value = ''
  }
}

async function runDetectSsh() {
  if (!selectedSshId.value) return
  actionLoading.value = 'ssh'
  error.value = ''
  try {
    const detected = await detectDeploymentAgents(config.value, selectedSshId.value)
    runtimes.value = mergeRuntimeRows(runtimes.value, detected)
    void loadSupportingData()
  } catch (e) {
    error.value = e instanceof Error ? e.message : '检测失败'
  } finally {
    actionLoading.value = ''
  }
}

async function runCheck(runtime: AgentRuntime) {
  actionLoading.value = runtime.id
  error.value = ''
  try {
    const updated = await checkAgentRuntime(config.value, runtime.id)
    runtimes.value = runtimes.value.map((item) => item.id === updated.id ? updated : item)
  } catch (e) {
    error.value = e instanceof Error ? e.message : '检查失败'
  } finally {
    actionLoading.value = ''
  }
}

async function runInstallLocal(runtime: AgentRuntime) {
  actionLoading.value = `install-${runtime.id}`
  error.value = ''
  try {
    const updated = await installLocalAgent(config.value, runtime.cli_name)
    runtimes.value = runtimes.value.map((item) => item.id === updated.id ? updated : item)
  } catch (e) {
    error.value = e instanceof Error ? e.message : '安装失败'
  } finally {
    actionLoading.value = ''
  }
}

async function runConfigureSoloAPI(runtime: AgentRuntime) {
  actionLoading.value = `soloapi-${runtime.id}`
  error.value = ''
  try {
    const profile = await configureSoloAPIProfile(config.value, runtime.id, {
      model_id: runtime.default_model || runtime.active_profile_model || '',
    })
    modelProfiles.value = [profile, ...modelProfiles.value.filter((item) => item.id !== profile.id)]
    await loadRuntimes()
  } catch (e) {
    error.value = e instanceof Error ? e.message : '配置失败'
  } finally {
    actionLoading.value = ''
  }
}

async function openEditor(runtime: AgentRuntime) {
  editingRuntime.value = runtime
  modelDraft.display_name = runtime.display_name
  modelDraft.default_model = runtime.default_model
  modelDraft.configured_models = runtime.configured_models.join('\n')
  modelDraft.enabled = runtime.enabled
  modelProfiles.value = []
  try {
    modelProfiles.value = await listAgentModelProfiles(config.value, runtime.id)
  } catch {
    modelProfiles.value = []
  }
}

async function saveRuntime() {
  if (!editingRuntime.value) return
  actionLoading.value = 'save-runtime'
  error.value = ''
  try {
    const updated = await updateAgentRuntime(config.value, editingRuntime.value.id, {
      display_name: modelDraft.display_name,
      default_model: modelDraft.default_model,
      configured_models: modelDraft.configured_models.split('\n').map((item) => item.trim()).filter(Boolean),
      enabled: modelDraft.enabled,
    })
    runtimes.value = runtimes.value.map((item) => item.id === updated.id ? updated : item)
    editingRuntime.value = null
  } catch (e) {
    error.value = e instanceof Error ? e.message : '保存失败'
  } finally {
    actionLoading.value = ''
  }
}

async function activateProfile(profile: AgentModelProfile) {
  actionLoading.value = `profile-${profile.id}`
  error.value = ''
  try {
    const updated = await activateAgentModelProfile(config.value, profile.id)
    modelProfiles.value = modelProfiles.value.map((item) => ({
      ...item,
      is_active: item.id === updated.id,
    }))
    await loadRuntimes()
  } catch (e) {
    error.value = e instanceof Error ? e.message : '切换失败'
  } finally {
    actionLoading.value = ''
  }
}

async function submitSession() {
  if (!newSession.workspace_product_id) return
  actionLoading.value = 'new-session'
  error.value = ''
  try {
    const session = await createAgentSession(config.value, newSession.workspace_product_id, {
      runtime_id: newSession.runtime_id || null,
      title: newSession.title,
      goal: newSession.goal,
      status: 'active',
      workdir: newSession.workdir,
    })
    sessions.value = [session, ...sessions.value]
    selectedSessionId.value = session.id
    newSession.title = ''
    newSession.goal = ''
    newSession.workdir = ''
  } catch (e) {
    error.value = e instanceof Error ? e.message : '创建失败'
  } finally {
    actionLoading.value = ''
  }
}

async function sendMessage() {
  if (!selectedSession.value || !messageDraft.value.trim()) return
  actionLoading.value = 'message'
  error.value = ''
  try {
    const message = await createAgentMessage(config.value, selectedSession.value.id, messageDraft.value)
    selectedSession.value.messages.push(message)
    messageDraft.value = ''
  } catch (e) {
    error.value = e instanceof Error ? e.message : '发送失败'
  } finally {
    actionLoading.value = ''
  }
}

onMounted(loadAll)
</script>

<template>
  <div class="space-y-6">
    <header class="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h1 class="text-xl font-semibold text-slate-950">Agent 管理</h1>
        <p class="mt-1 text-sm text-slate-500">运行时检测、模型配置与产品会话记录</p>
      </div>
      <button class="inline-flex h-9 items-center gap-2 rounded-md border border-slate-200 bg-white px-3 text-sm font-medium text-slate-700 hover:bg-slate-50" @click="loadAll">
        <RefreshCw class="size-4" />
        刷新
      </button>
    </header>

    <div v-if="error" class="rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">{{ error }}</div>

    <section class="space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <h2 class="text-base font-semibold text-slate-900">Runtime 列表</h2>
        <div class="flex flex-wrap items-center gap-2">
          <button class="inline-flex h-9 items-center gap-2 rounded-md bg-slate-900 px-3 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-60" :disabled="actionLoading === 'local'" @click="runDetectLocal">
            <Terminal class="size-4" />
            检测本机
          </button>
          <select v-model="selectedSshId" class="h-9 rounded-md border border-slate-200 bg-white px-3 text-sm text-slate-700">
            <option value="">选择 SSH 服务器</option>
            <option v-for="item in sshIntegrations" :key="item.id" :value="item.id">{{ item.name }}</option>
          </select>
          <button class="inline-flex h-9 items-center gap-2 rounded-md border border-slate-200 bg-white px-3 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60" :disabled="!selectedSshId || actionLoading === 'ssh'" @click="runDetectSsh">
            <Server class="size-4" />
            检测 SSH
          </button>
        </div>
      </div>

      <div class="overflow-hidden rounded-md border border-slate-200 bg-white">
        <table class="min-w-full divide-y divide-slate-200 text-sm">
          <thead class="bg-slate-50 text-left text-xs font-medium uppercase text-slate-500">
            <tr>
              <th class="px-4 py-3">Agent</th>
              <th class="px-4 py-3">主机</th>
              <th class="px-4 py-3">状态</th>
              <th class="px-4 py-3">版本</th>
              <th class="px-4 py-3">默认模型</th>
              <th class="px-4 py-3">配置</th>
              <th class="px-4 py-3">检查时间</th>
              <th class="px-4 py-3 text-right">操作</th>
            </tr>
          </thead>
          <tbody class="divide-y divide-slate-100">
            <tr v-if="loading">
              <td colspan="8" class="px-4 py-8 text-center text-slate-500">加载中</td>
            </tr>
            <tr v-for="runtime in runtimes" :key="runtime.id" class="align-top">
              <td class="px-4 py-3">
                <div class="font-medium text-slate-900">{{ runtime.display_name || runtime.cli_name }}</div>
                <div class="text-xs text-slate-500">{{ runtime.executable_path || '-' }}</div>
              </td>
              <td class="px-4 py-3 text-slate-600">{{ runtime.host_type === 'local' ? 'SoloAPI 本机' : runtime.deployment_integration_name }}</td>
              <td class="px-4 py-3">
                <span :class="['inline-flex rounded-full border px-2 py-0.5 text-xs font-medium', statusClass[runtime.status]]">{{ runtime.status }}</span>
                <div v-if="runtime.last_error" class="mt-1 max-w-[220px] truncate text-xs text-slate-400">{{ runtime.last_error }}</div>
              </td>
              <td class="px-4 py-3 text-slate-600">{{ runtime.version || '-' }}</td>
              <td class="px-4 py-3 text-slate-600">{{ runtime.default_model || '-' }}</td>
              <td class="px-4 py-3 text-slate-600">
                <span v-if="runtime.active_profile_name" class="inline-flex rounded-full border border-sky-200 bg-sky-50 px-2 py-0.5 text-xs font-medium text-sky-700">
                  {{ runtime.active_profile_name }}
                </span>
                <span v-else class="text-slate-400">-</span>
              </td>
              <td class="px-4 py-3 text-slate-500">{{ formatTime(runtime.last_checked_at) }}</td>
              <td class="px-4 py-3">
                <div class="flex justify-end gap-2">
                  <button class="inline-flex size-8 items-center justify-center rounded-md border border-slate-200 text-slate-600 hover:bg-slate-50" :disabled="actionLoading === runtime.id" title="重新检测" @click="runCheck(runtime)">
                    <RefreshCw class="size-4" />
                  </button>
                  <button v-if="runtime.host_type === 'local' && runtime.status === 'not_installed'" class="inline-flex size-8 items-center justify-center rounded-md border border-slate-200 text-slate-600 hover:bg-slate-50 disabled:opacity-60" :disabled="actionLoading === `install-${runtime.id}`" title="安装 CLI" @click="runInstallLocal(runtime)">
                    <Download class="size-4" />
                  </button>
                  <button v-if="profileReadyCliNames.has(runtime.cli_name)" class="inline-flex h-8 items-center rounded-md border border-slate-200 px-2 text-xs font-medium text-slate-600 hover:bg-slate-50 disabled:opacity-60" :disabled="actionLoading === `soloapi-${runtime.id}`" title="配置 SoloAPI 模型" @click="runConfigureSoloAPI(runtime)">
                    SoloAPI
                  </button>
                  <button class="inline-flex size-8 items-center justify-center rounded-md border border-slate-200 text-slate-600 hover:bg-slate-50" title="模型配置" @click="openEditor(runtime)">
                    <Settings2 class="size-4" />
                  </button>
                </div>
              </td>
            </tr>
            <tr v-if="!loading && runtimes.length === 0">
              <td colspan="8" class="px-4 py-8 text-center text-slate-500">暂无运行时</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <section class="grid gap-4 lg:grid-cols-[360px_1fr]">
      <form class="space-y-3 rounded-md border border-slate-200 bg-white p-4" @submit.prevent="submitSession">
        <div class="flex items-center gap-2 text-base font-semibold text-slate-900">
          <Bot class="size-4" />
          新建会话
        </div>
        <select v-model="newSession.workspace_product_id" class="h-9 w-full rounded-md border border-slate-200 bg-white px-3 text-sm">
          <option value="">选择产品实例</option>
          <option v-for="item in workspaceProducts" :key="item.id" :value="item.id">{{ item.workspace_name }} / {{ item.name }}</option>
        </select>
        <select v-model="newSession.runtime_id" class="h-9 w-full rounded-md border border-slate-200 bg-white px-3 text-sm">
          <option value="">不绑定 Runtime</option>
          <option v-for="item in runtimes" :key="item.id" :value="item.id">{{ item.display_name || item.cli_name }}</option>
        </select>
        <input v-model="newSession.title" class="h-9 w-full rounded-md border border-slate-200 px-3 text-sm" placeholder="标题" />
        <textarea v-model="newSession.goal" class="min-h-24 w-full rounded-md border border-slate-200 px-3 py-2 text-sm" placeholder="目标"></textarea>
        <input v-model="newSession.workdir" class="h-9 w-full rounded-md border border-slate-200 px-3 text-sm" placeholder="工作目录" />
        <button class="inline-flex h-9 w-full items-center justify-center gap-2 rounded-md bg-slate-900 px-3 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-60" :disabled="!newSession.workspace_product_id || actionLoading === 'new-session'">
          <Play class="size-4" />
          创建
        </button>
      </form>

      <div class="overflow-hidden rounded-md border border-slate-200 bg-white">
        <div class="border-b border-slate-200 px-4 py-3 text-base font-semibold text-slate-900">会话记录</div>
        <div class="grid min-h-[320px] lg:grid-cols-[1fr_340px]">
          <div class="overflow-auto">
            <table class="min-w-full divide-y divide-slate-200 text-sm">
              <thead class="bg-slate-50 text-left text-xs font-medium uppercase text-slate-500">
                <tr>
                  <th class="px-4 py-3">标题</th>
                  <th class="px-4 py-3">产品</th>
                  <th class="px-4 py-3">Runtime</th>
                  <th class="px-4 py-3">状态</th>
                  <th class="px-4 py-3">创建时间</th>
                </tr>
              </thead>
              <tbody class="divide-y divide-slate-100">
                <tr v-for="session in sessions" :key="session.id" class="cursor-pointer hover:bg-slate-50" @click="selectedSessionId = session.id">
                  <td class="px-4 py-3 font-medium text-slate-900">{{ session.title }}</td>
                  <td class="px-4 py-3 text-slate-600">{{ session.workspace_product_name }}</td>
                  <td class="px-4 py-3 text-slate-600">{{ session.runtime_display_name || '-' }}</td>
                  <td class="px-4 py-3 text-slate-600">{{ session.status }}</td>
                  <td class="px-4 py-3 text-slate-500">{{ formatTime(session.created_at) }}</td>
                </tr>
                <tr v-if="sessions.length === 0">
                  <td colspan="5" class="px-4 py-8 text-center text-slate-500">暂无会话</td>
                </tr>
              </tbody>
            </table>
          </div>
          <aside class="border-t border-slate-200 p-4 lg:border-l lg:border-t-0">
            <div v-if="selectedSession" class="space-y-3">
              <div>
                <div class="font-medium text-slate-900">{{ selectedSession.title }}</div>
                <div class="mt-1 text-xs text-slate-500">{{ selectedSession.goal || '-' }}</div>
              </div>
              <div class="max-h-48 space-y-2 overflow-auto">
                <div v-for="message in selectedSession.messages" :key="message.id" class="rounded-md bg-slate-50 px-3 py-2 text-sm text-slate-700">
                  <div class="mb-1 text-xs font-medium text-slate-400">{{ message.role }}</div>
                  {{ message.content }}
                </div>
              </div>
              <textarea v-model="messageDraft" class="min-h-24 w-full rounded-md border border-slate-200 px-3 py-2 text-sm" placeholder="记录用户消息"></textarea>
              <button class="inline-flex h-9 items-center gap-2 rounded-md bg-slate-900 px-3 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-60" :disabled="actionLoading === 'message' || !messageDraft.trim()" @click="sendMessage">
                <CheckCircle2 class="size-4" />
                写入消息
              </button>
            </div>
            <div v-else class="flex h-full items-center justify-center text-sm text-slate-500">选择一条会话</div>
          </aside>
        </div>
      </div>
    </section>

    <div v-if="editingRuntime" class="fixed inset-0 z-40 flex justify-end bg-slate-950/30">
      <div class="h-full w-full max-w-md overflow-auto bg-white p-5 shadow-xl">
        <div class="mb-5 flex items-center justify-between">
          <h2 class="text-lg font-semibold text-slate-950">模型配置</h2>
          <button class="inline-flex size-8 items-center justify-center rounded-md text-slate-500 hover:bg-slate-100" @click="editingRuntime = null">
            <X class="size-4" />
          </button>
        </div>
        <div class="space-y-4">
          <label class="block space-y-1">
            <span class="text-sm font-medium text-slate-700">显示名称</span>
            <input v-model="modelDraft.display_name" class="h-9 w-full rounded-md border border-slate-200 px-3 text-sm" />
          </label>
          <label class="block space-y-1">
            <span class="text-sm font-medium text-slate-700">默认模型</span>
            <input v-model="modelDraft.default_model" class="h-9 w-full rounded-md border border-slate-200 px-3 text-sm" />
          </label>
          <label class="block space-y-1">
            <span class="text-sm font-medium text-slate-700">已配置模型</span>
            <textarea v-model="modelDraft.configured_models" class="min-h-32 w-full rounded-md border border-slate-200 px-3 py-2 text-sm"></textarea>
          </label>
          <label class="flex items-center gap-2 text-sm text-slate-700">
            <input v-model="modelDraft.enabled" type="checkbox" class="size-4 rounded border-slate-300" />
            启用 Runtime
          </label>
          <div class="space-y-2 border-t border-slate-200 pt-4">
            <div class="text-sm font-medium text-slate-700">配置文件记录</div>
            <div v-if="modelProfiles.length === 0" class="rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-500">
              暂无配置记录
            </div>
            <div v-for="profile in modelProfiles" :key="profile.id" class="rounded-md border border-slate-200 p-3 text-sm">
              <div class="flex items-center justify-between gap-2">
                <div>
                  <div class="font-medium text-slate-900">{{ profile.profile_name }}</div>
                  <div class="mt-1 text-xs text-slate-500">{{ profile.model_id }} · {{ profile.config_path }}</div>
                </div>
                <button class="inline-flex h-8 items-center rounded-md border border-slate-200 px-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60" :disabled="profile.is_active || actionLoading === `profile-${profile.id}`" @click="activateProfile(profile)">
                  {{ profile.is_active ? '已启用' : '启用' }}
                </button>
              </div>
              <div class="mt-2 truncate text-xs text-slate-400">{{ profile.base_url }} · {{ profile.api_key_env }}</div>
            </div>
          </div>
          <button class="inline-flex h-9 items-center gap-2 rounded-md bg-slate-900 px-3 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-60" :disabled="actionLoading === 'save-runtime'" @click="saveRuntime">
            <Save class="size-4" />
            保存
          </button>
        </div>
      </div>
    </div>
  </div>
</template>
