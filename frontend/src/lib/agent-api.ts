import { apiClient, normalizeAxiosError, type AdminConnectionConfig } from './http'

export type AgentRuntimeStatus = 'available' | 'not_installed' | 'misconfigured' | 'error' | 'disabled'

export interface AgentRuntime {
  id: string
  cli_name: 'claude' | 'codex' | 'opencode'
  display_name: string
  host_type: 'local' | 'ssh'
  deployment_integration_id: string | null
  deployment_integration_name: string | null
  status: AgentRuntimeStatus
  executable_path: string
  version: string
  default_model: string
  configured_models: string[]
  enabled: boolean
  active_profile_id: string | null
  active_profile_name: string | null
  active_profile_model: string | null
  last_checked_at: number | null
  last_error: string
  created_at: number | null
  updated_at: number | null
}

export interface AgentRuntimePatch {
  display_name?: string
  default_model?: string
  configured_models?: string[]
  enabled?: boolean
}

export interface AgentModelProfile {
  id: string
  runtime_id: string
  provider: string
  profile_name: string
  model_id: string
  base_url: string
  api_key_env: string
  config_path: string
  config_payload: Record<string, unknown>
  is_active: boolean
  created_at: number | null
  updated_at: number | null
}

export interface WorkspaceProductOption {
  id: string
  name: string
  status: string
  workspace_name: string
  product_name: string
}

export interface AgentSession {
  id: string
  workspace_product_id: string
  workspace_product_name: string
  runtime_id: string | null
  runtime_display_name: string | null
  title: string
  goal: string
  status: string
  workdir: string
  created_by_id: string | null
  created_at: number | null
  updated_at: number | null
  messages: AgentMessage[]
}

export interface AgentMessage {
  id: string
  role: string
  content: string
  metadata: Record<string, unknown>
  created_at: number | null
}

export interface AgentSessionCreate {
  runtime_id?: string | null
  title: string
  goal: string
  status?: string
  workdir?: string
}

function normalizeArray<T>(data: unknown): T[] {
  return Array.isArray(data) ? data : []
}

const validCliNames = new Set(['claude', 'codex', 'opencode'])
const validHostTypes = new Set(['local', 'ssh'])
const validRuntimeStatuses = new Set(['available', 'not_installed', 'misconfigured', 'error', 'disabled'])

function normalizeRuntimeRows(data: unknown): AgentRuntime[] {
  if (!Array.isArray(data)) return []
  return data.filter((row): row is AgentRuntime => {
    if (!row || typeof row !== 'object') return false
    const runtime = row as Partial<AgentRuntime>
    return Boolean(
      runtime.id &&
      runtime.cli_name &&
      validCliNames.has(runtime.cli_name) &&
      runtime.host_type &&
      validHostTypes.has(runtime.host_type) &&
      runtime.status &&
      validRuntimeStatuses.has(runtime.status),
    )
  })
}

export async function listAgentRuntimes(config: AdminConnectionConfig): Promise<AgentRuntime[]> {
  try {
    const r = await apiClient(config).get<unknown>('/admin/agents/runtimes')
    return normalizeRuntimeRows(r.data)
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function detectLocalAgents(config: AdminConnectionConfig): Promise<AgentRuntime[]> {
  try {
    const r = await apiClient(config, { timeout: 60_000 }).post<unknown>('/admin/agents/detect-local')
    return normalizeRuntimeRows(r.data)
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function installLocalAgent(config: AdminConnectionConfig, cliName: AgentRuntime['cli_name']): Promise<AgentRuntime> {
  try {
    const r = await apiClient(config, { timeout: 360_000 }).post<AgentRuntime>('/admin/agents/install-local', {
      cli_name: cliName,
    })
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function detectDeploymentAgents(config: AdminConnectionConfig, integrationId: string): Promise<AgentRuntime[]> {
  try {
    const r = await apiClient(config, { timeout: 60_000 }).post<unknown>(
      `/admin/agents/deployment-integrations/${encodeURIComponent(integrationId)}/detect`,
    )
    return normalizeRuntimeRows(r.data)
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function checkAgentRuntime(config: AdminConnectionConfig, runtimeId: string): Promise<AgentRuntime> {
  try {
    const r = await apiClient(config, { timeout: 60_000 }).post<AgentRuntime>(
      `/admin/agents/runtimes/${encodeURIComponent(runtimeId)}/check`,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function updateAgentRuntime(
  config: AdminConnectionConfig,
  runtimeId: string,
  payload: AgentRuntimePatch,
): Promise<AgentRuntime> {
  try {
    const r = await apiClient(config).patch<AgentRuntime>(
      `/admin/agents/runtimes/${encodeURIComponent(runtimeId)}`,
      payload,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function listAgentModelProfiles(config: AdminConnectionConfig, runtimeId: string): Promise<AgentModelProfile[]> {
  try {
    const r = await apiClient(config).get<unknown>(
      `/admin/agents/runtimes/${encodeURIComponent(runtimeId)}/model-profiles`,
    )
    return normalizeArray<AgentModelProfile>(r.data)
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function configureSoloAPIProfile(
  config: AdminConnectionConfig,
  runtimeId: string,
  payload: { base_url?: string; model_id?: string },
): Promise<AgentModelProfile> {
  try {
    const r = await apiClient(config).post<AgentModelProfile>(
      `/admin/agents/runtimes/${encodeURIComponent(runtimeId)}/soloapi-profile`,
      payload,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function activateAgentModelProfile(config: AdminConnectionConfig, profileId: string): Promise<AgentModelProfile> {
  try {
    const r = await apiClient(config).post<AgentModelProfile>(
      `/admin/agents/model-profiles/${encodeURIComponent(profileId)}/activate`,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function listWorkspaceProducts(config: AdminConnectionConfig): Promise<WorkspaceProductOption[]> {
  try {
    const r = await apiClient(config).get<unknown>('/admin/workspace-products')
    return normalizeArray<WorkspaceProductOption>(r.data)
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function createAgentSession(
  config: AdminConnectionConfig,
  workspaceProductId: string,
  payload: AgentSessionCreate,
): Promise<AgentSession> {
  try {
    const r = await apiClient(config).post<AgentSession>(
      `/admin/workspace-products/${encodeURIComponent(workspaceProductId)}/agent-sessions`,
      payload,
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function listAgentSessions(config: AdminConnectionConfig, workspaceProductId = ''): Promise<AgentSession[]> {
  try {
    const r = await apiClient(config).get<unknown>('/admin/agent-sessions', {
      params: workspaceProductId ? { workspace_product_id: workspaceProductId } : undefined,
    })
    return normalizeArray<AgentSession>(r.data)
  } catch (e) { throw normalizeAxiosError(e) }
}

export async function createAgentMessage(
  config: AdminConnectionConfig,
  sessionId: string,
  content: string,
): Promise<AgentMessage> {
  try {
    const r = await apiClient(config).post<AgentMessage>(
      `/admin/agent-sessions/${encodeURIComponent(sessionId)}/messages`,
      { content },
    )
    return r.data
  } catch (e) { throw normalizeAxiosError(e) }
}
