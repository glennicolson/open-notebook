/**
 * Agents batch API: agent mode (tools, permissions, custom agents,
 * conversations, flows, plugins), deep and scheduled research, MCP servers,
 * email/calendar integrations, webhooks and web search settings.
 */
import apiClient from './client'
import { ChatStreamError } from './chat'
import type { ApiRequest, ApiResponse } from './schema'
import { getAuthToken } from '@/lib/auth-token'

const enc = encodeURIComponent

export type AgentTool = ApiResponse<'ToolInfo'>
export type AgentSettings = ApiResponse<'AgentSettingsResponse'>
export type AgentSettingsUpdate = ApiRequest<'AgentSettingsUpdate'>
export type PluginInfo = ApiResponse<'PluginInfo'>
export type CustomAgent = ApiResponse<'AgentResponse'>
export type CustomAgentInput = ApiRequest<'AgentBody'>
export type AgentRun = ApiResponse<'api__routers__agents__RunResponse'>
export type AgentRunCreate = ApiRequest<'RunCreate'>
export type AgentFlow = ApiResponse<'FlowResponse'>
export type AgentFlowInput = ApiRequest<'FlowBody'>
export type FlowRunRequest = ApiRequest<'FlowRunRequest'>
export type FlowRunResult = ApiResponse<'FlowRunResponse'>
export type ResearchRun = ApiResponse<'ResearchRunResponse'>
export type ResearchStart = ApiRequest<'ResearchStart'>
export type ResearchConfig = ApiRequest<'ResearchConfig'>
export type AddPagesResult = ApiResponse<'AddPagesResponse'>
export type ResearchSchedule = ApiResponse<'ScheduleResponse'>
export type ResearchScheduleInput = ApiRequest<'ScheduleBody'>
export type McpServer = ApiResponse<'McpServerResponse'>
export type McpServerCreate = ApiRequest<'McpServerCreate'>
export type McpServerUpdate = ApiRequest<'McpServerUpdate'>
export type StdioPolicy = ApiResponse<'StdioPolicy'>
export type IntegrationSettings = ApiResponse<'IntegrationSettingsResponse'>
export type IntegrationSettingsUpdate = ApiRequest<'IntegrationSettingsUpdate'>
export type Webhook = ApiResponse<'WebhookResponse'>
export type WebhookCreated = ApiResponse<'WebhookCreated'>
export type WebhookCreate = ApiRequest<'WebhookCreate'>
export type WebhookUpdate = ApiRequest<'WebhookUpdate'>
export type WebhookEventInfo = ApiResponse<'WebhookEventInfo'>
export type WebhookDelivery = ApiResponse<'DeliveryResponse'>
export type SearchProviderInfo = ApiResponse<'ProviderInfo'>
export type WebSearchSettings = ApiResponse<'DiscoverySettingsResponse'>
export type WebSearchSettingsUpdate = ApiRequest<'DiscoverySettingsUpdate'>

export interface WebhookTestResult {
  status: string
  http_status?: number | null
  error?: string | null
  duration_ms?: number | null
}

export const agentsApi = {
  tools: async () => (await apiClient.get<AgentTool[]>('/agents/tools')).data,
  settings: async () => (await apiClient.get<AgentSettings>('/agents/settings')).data,
  updateSettings: async (payload: AgentSettingsUpdate) =>
    (await apiClient.put<AgentSettings>('/agents/settings', payload)).data,
  plugins: async () => (await apiClient.get<PluginInfo[]>('/agents/plugins')).data,

  list: async () => (await apiClient.get<CustomAgent[]>('/agents')).data,
  create: async (payload: CustomAgentInput) =>
    (await apiClient.post<CustomAgent>('/agents', payload)).data,
  update: async (id: string, payload: CustomAgentInput) =>
    (await apiClient.put<CustomAgent>(`/agents/${enc(id)}`, payload)).data,
  remove: async (id: string) => {
    await apiClient.delete(`/agents/${enc(id)}`)
  },
  exportAgent: async (id: string) =>
    (await apiClient.get<Record<string, unknown>>(`/agents/${enc(id)}/export`)).data,
  importAgent: async (document: Record<string, unknown>) =>
    (await apiClient.post<CustomAgent>('/agents/import', document)).data,

  runs: async (notebookId?: string | null) =>
    (
      await apiClient.get<AgentRun[]>('/agents/runs', {
        params: notebookId ? { notebook_id: notebookId } : undefined,
      })
    ).data,
  createRun: async (payload: AgentRunCreate) =>
    (await apiClient.post<AgentRun>('/agents/runs', payload)).data,
  getRun: async (id: string) => (await apiClient.get<AgentRun>(`/agents/runs/${enc(id)}`)).data,
  removeRun: async (id: string) => {
    await apiClient.delete(`/agents/runs/${enc(id)}`)
  },

  /**
   * One turn as server-sent events, through the dedicated route handler
   * (the rewrite proxy would buffer the stream). Body: a message, or the
   * decisions on pending approvals.
   */
  streamTurn: async (
    runId: string,
    body: { message?: string; decisions?: Record<string, boolean> },
    signal?: AbortSignal
  ) => {
    const token = getAuthToken()
    const response = await fetch(`/api/agents/runs/${enc(runId)}/stream`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(token && { Authorization: `Bearer ${token}` }),
      },
      body: JSON.stringify(body),
      signal,
    })
    if (!response.ok || !response.body) {
      let detail: string | undefined
      try {
        const data = await response.json()
        if (typeof data?.detail === 'string') detail = data.detail
      } catch {
        detail = response.statusText || undefined
      }
      throw new ChatStreamError(response.status, detail)
    }
    return response.body
  },

  flows: async () => (await apiClient.get<AgentFlow[]>('/agents/flows')).data,
  createFlow: async (payload: AgentFlowInput) =>
    (await apiClient.post<AgentFlow>('/agents/flows', payload)).data,
  updateFlow: async (id: string, payload: AgentFlowInput) =>
    (await apiClient.put<AgentFlow>(`/agents/flows/${enc(id)}`, payload)).data,
  removeFlow: async (id: string) => {
    await apiClient.delete(`/agents/flows/${enc(id)}`)
  },
  runFlow: async (id: string, payload: FlowRunRequest) =>
    (await apiClient.post<FlowRunResult>(`/agents/flows/${enc(id)}/run`, payload)).data,
}

export const researchApi = {
  start: async (notebookId: string, payload: ResearchStart) =>
    (await apiClient.post<ResearchRun>(`/notebooks/${enc(notebookId)}/research`, payload)).data,
  list: async (notebookId: string) =>
    (await apiClient.get<ResearchRun[]>(`/notebooks/${enc(notebookId)}/research`)).data,
  get: async (runId: string) =>
    (await apiClient.get<ResearchRun>(`/research/runs/${enc(runId)}`)).data,
  cancel: async (runId: string) =>
    (await apiClient.post<ResearchRun>(`/research/runs/${enc(runId)}/cancel`)).data,
  remove: async (runId: string) => {
    await apiClient.delete(`/research/runs/${enc(runId)}`)
  },
  addSources: async (runId: string, urls: string[]) =>
    (await apiClient.post<AddPagesResult>(`/research/runs/${enc(runId)}/add-sources`, { urls }))
      .data,

  schedules: async () => (await apiClient.get<ResearchSchedule[]>('/research/schedules')).data,
  createSchedule: async (payload: ResearchScheduleInput) =>
    (await apiClient.post<ResearchSchedule>('/research/schedules', payload)).data,
  updateSchedule: async (id: string, payload: ResearchScheduleInput) =>
    (await apiClient.put<ResearchSchedule>(`/research/schedules/${enc(id)}`, payload)).data,
  removeSchedule: async (id: string) => {
    await apiClient.delete(`/research/schedules/${enc(id)}`)
  },
  runSchedule: async (id: string) =>
    (await apiClient.post<{ command_id?: string | null }>(`/research/schedules/${enc(id)}/run`))
      .data,
}

export const mcpApi = {
  list: async () => (await apiClient.get<McpServer[]>('/mcp-servers')).data,
  policy: async () => (await apiClient.get<StdioPolicy>('/mcp-servers/stdio-policy')).data,
  create: async (payload: McpServerCreate) =>
    (await apiClient.post<McpServer>('/mcp-servers', payload)).data,
  update: async (id: string, payload: McpServerUpdate) =>
    (await apiClient.put<McpServer>(`/mcp-servers/${enc(id)}`, payload)).data,
  remove: async (id: string) => {
    await apiClient.delete(`/mcp-servers/${enc(id)}`)
  },
  refresh: async (id: string) =>
    (await apiClient.post<McpServer>(`/mcp-servers/${enc(id)}/refresh`)).data,
}

export const integrationsApi = {
  settings: async () =>
    (await apiClient.get<IntegrationSettings>('/integrations/settings')).data,
  updateSettings: async (payload: IntegrationSettingsUpdate) =>
    (await apiClient.put<IntegrationSettings>('/integrations/settings', payload)).data,
  testEmail: async (to: string) =>
    (await apiClient.post<{ message: string }>('/integrations/email/test', { to })).data,
}

export const webhooksApi = {
  events: async () => (await apiClient.get<WebhookEventInfo[]>('/webhooks/events')).data,
  list: async () => (await apiClient.get<Webhook[]>('/webhooks')).data,
  create: async (payload: WebhookCreate) =>
    (await apiClient.post<WebhookCreated>('/webhooks', payload)).data,
  update: async (id: string, payload: WebhookUpdate) =>
    (await apiClient.put<Webhook>(`/webhooks/${enc(id)}`, payload)).data,
  remove: async (id: string) => {
    await apiClient.delete(`/webhooks/${enc(id)}`)
  },
  rotate: async (id: string) =>
    (await apiClient.post<{ secret: string }>(`/webhooks/${enc(id)}/rotate-secret`)).data,
  test: async (id: string) =>
    (await apiClient.post<WebhookTestResult>(`/webhooks/${enc(id)}/test`)).data,
  deliveries: async (id: string) =>
    (await apiClient.get<WebhookDelivery[]>(`/webhooks/${enc(id)}/deliveries`)).data,
}

export const webSearchApi = {
  providers: async () =>
    (await apiClient.get<SearchProviderInfo[]>('/discovery/providers')).data,
  settings: async () => (await apiClient.get<WebSearchSettings>('/discovery/settings')).data,
  update: async (payload: WebSearchSettingsUpdate) =>
    (await apiClient.put<WebSearchSettings>('/discovery/settings', payload)).data,
}
