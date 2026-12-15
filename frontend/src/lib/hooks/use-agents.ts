import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import {
  agentsApi,
  integrationsApi,
  mcpApi,
  researchApi,
  webhooksApi,
  webSearchApi,
  type AgentFlowInput,
  type AgentRunCreate,
  type AgentSettingsUpdate,
  type CustomAgentInput,
  type FlowRunRequest,
  type IntegrationSettingsUpdate,
  type McpServerCreate,
  type McpServerUpdate,
  type ResearchScheduleInput,
  type ResearchStart,
  type WebhookCreate,
  type WebhookUpdate,
  type WebSearchSettingsUpdate,
} from '@/lib/api/agents'
import { useToast } from '@/lib/hooks/use-toast'
import { useTranslation } from '@/lib/hooks/use-translation'

export const AGENT_QUERY_KEYS = {
  tools: ['agents', 'tools'] as const,
  settings: ['agents', 'settings'] as const,
  plugins: ['agents', 'plugins'] as const,
  agents: ['agents', 'list'] as const,
  runs: (notebookId?: string | null) => ['agents', 'runs', notebookId ?? 'all'] as const,
  allRuns: ['agents', 'runs'] as const,
  run: (id: string) => ['agents', 'run', id] as const,
  flows: ['agents', 'flows'] as const,
  research: (notebookId: string) => ['research', 'runs', notebookId] as const,
  researchRun: (id: string) => ['research', 'run', id] as const,
  schedules: ['research', 'schedules'] as const,
  mcpServers: ['mcp-servers'] as const,
  mcpPolicy: ['mcp-servers', 'policy'] as const,
  integrations: ['integrations', 'settings'] as const,
  webhooks: ['webhooks'] as const,
  webhookEvents: ['webhooks', 'events'] as const,
  webhookDeliveries: (id: string) => ['webhooks', 'deliveries', id] as const,
  webProviders: ['discovery', 'providers'] as const,
  webSettings: ['discovery', 'settings'] as const,
}

/** Research runs still changing: poll these. */
export const ACTIVE_RESEARCH_STATUSES = ['queued', 'running', 'cancelling']

// The server's own message, when it sent one; network errors give ''.
export const serverDetail = (error: unknown): string => {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  return typeof detail === 'string' ? detail : ''
}

function useNotify() {
  const { toast } = useToast()
  const { t } = useTranslation()
  return {
    ok: (key: string) => toast({ title: t('common.success'), description: t(key) }),
    fail: (error: unknown, key: string) =>
      toast({
        title: t('common.error'),
        description: serverDetail(error) || t(key),
        variant: 'destructive',
      }),
  }
}

// --- Tools, settings, plugins ------------------------------------------------

export function useAgentTools() {
  return useQuery({ queryKey: AGENT_QUERY_KEYS.tools, queryFn: agentsApi.tools })
}

export function useAgentSettings() {
  return useQuery({ queryKey: AGENT_QUERY_KEYS.settings, queryFn: agentsApi.settings })
}

export function useUpdateAgentSettings() {
  const queryClient = useQueryClient()
  const notify = useNotify()
  return useMutation({
    mutationFn: (payload: AgentSettingsUpdate) => agentsApi.updateSettings(payload),
    onSuccess: (data) => {
      queryClient.setQueryData(AGENT_QUERY_KEYS.settings, data)
      queryClient.invalidateQueries({ queryKey: AGENT_QUERY_KEYS.tools })
      notify.ok('agents.settingsSaved')
    },
    onError: (error) => notify.fail(error, 'agents.saveFailed'),
  })
}

export function useAgentPlugins() {
  return useQuery({ queryKey: AGENT_QUERY_KEYS.plugins, queryFn: agentsApi.plugins })
}

// --- Custom agents -----------------------------------------------------------

export function useCustomAgents() {
  return useQuery({ queryKey: AGENT_QUERY_KEYS.agents, queryFn: agentsApi.list })
}

export function useSaveCustomAgent() {
  const queryClient = useQueryClient()
  const notify = useNotify()
  return useMutation({
    mutationFn: ({ id, payload }: { id?: string; payload: CustomAgentInput }) =>
      id ? agentsApi.update(id, payload) : agentsApi.create(payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: AGENT_QUERY_KEYS.agents })
      notify.ok('agents.agentSaved')
    },
    onError: (error) => notify.fail(error, 'agents.saveFailed'),
  })
}

export function useDeleteCustomAgent() {
  const queryClient = useQueryClient()
  const notify = useNotify()
  return useMutation({
    mutationFn: (id: string) => agentsApi.remove(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: AGENT_QUERY_KEYS.agents })
      notify.ok('agents.agentDeleted')
    },
    onError: (error) => notify.fail(error, 'agents.deleteFailed'),
  })
}

export function useImportCustomAgent() {
  const queryClient = useQueryClient()
  const notify = useNotify()
  return useMutation({
    mutationFn: (document: Record<string, unknown>) => agentsApi.importAgent(document),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: AGENT_QUERY_KEYS.agents })
      notify.ok('agents.agentImported')
    },
    onError: (error) => notify.fail(error, 'agents.importFailed'),
  })
}

// --- Conversations -----------------------------------------------------------

export function useAgentRuns(notebookId?: string | null) {
  return useQuery({
    queryKey: AGENT_QUERY_KEYS.runs(notebookId),
    queryFn: () => agentsApi.runs(notebookId),
  })
}

export function useAgentRun(id: string | null) {
  return useQuery({
    queryKey: AGENT_QUERY_KEYS.run(id ?? ''),
    queryFn: () => agentsApi.getRun(id as string),
    enabled: !!id,
  })
}

export function useCreateAgentRun() {
  const queryClient = useQueryClient()
  const notify = useNotify()
  return useMutation({
    mutationFn: (payload: AgentRunCreate) => agentsApi.createRun(payload),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: AGENT_QUERY_KEYS.allRuns }),
    onError: (error) => notify.fail(error, 'agents.createFailed'),
  })
}

export function useDeleteAgentRun() {
  const queryClient = useQueryClient()
  const notify = useNotify()
  return useMutation({
    mutationFn: (id: string) => agentsApi.removeRun(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: AGENT_QUERY_KEYS.allRuns }),
    onError: (error) => notify.fail(error, 'agents.deleteFailed'),
  })
}

// --- Flows -------------------------------------------------------------------

export function useAgentFlows() {
  return useQuery({ queryKey: AGENT_QUERY_KEYS.flows, queryFn: agentsApi.flows })
}

export function useSaveAgentFlow() {
  const queryClient = useQueryClient()
  const notify = useNotify()
  return useMutation({
    mutationFn: ({ id, payload }: { id?: string; payload: AgentFlowInput }) =>
      id ? agentsApi.updateFlow(id, payload) : agentsApi.createFlow(payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: AGENT_QUERY_KEYS.flows })
      notify.ok('agents.flowSaved')
    },
    onError: (error) => notify.fail(error, 'agents.saveFailed'),
  })
}

export function useDeleteAgentFlow() {
  const queryClient = useQueryClient()
  const notify = useNotify()
  return useMutation({
    mutationFn: (id: string) => agentsApi.removeFlow(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: AGENT_QUERY_KEYS.flows }),
    onError: (error) => notify.fail(error, 'agents.deleteFailed'),
  })
}

export function useRunAgentFlow() {
  const notify = useNotify()
  return useMutation({
    mutationFn: ({ id, payload }: { id: string; payload: FlowRunRequest }) =>
      agentsApi.runFlow(id, payload),
    onError: (error) => notify.fail(error, 'agents.flowRunFailed'),
  })
}

// --- Research ----------------------------------------------------------------

export function useResearchRuns(notebookId: string) {
  return useQuery({
    queryKey: AGENT_QUERY_KEYS.research(notebookId),
    queryFn: () => researchApi.list(notebookId),
    enabled: !!notebookId,
    refetchInterval: (query) =>
      (query.state.data ?? []).some((run) => ACTIVE_RESEARCH_STATUSES.includes(run.status))
        ? 5_000
        : false,
  })
}

export function useResearchRun(id: string | null) {
  return useQuery({
    queryKey: AGENT_QUERY_KEYS.researchRun(id ?? ''),
    queryFn: () => researchApi.get(id as string),
    enabled: !!id,
    refetchInterval: (query) =>
      query.state.data && ACTIVE_RESEARCH_STATUSES.includes(query.state.data.status)
        ? 2_500
        : false,
  })
}

export function useStartResearch() {
  const queryClient = useQueryClient()
  const notify = useNotify()
  return useMutation({
    mutationFn: ({ notebookId, payload }: { notebookId: string; payload: ResearchStart }) =>
      researchApi.start(notebookId, payload),
    onSuccess: (run) => {
      queryClient.invalidateQueries({ queryKey: AGENT_QUERY_KEYS.research(run.notebook_id) })
      notify.ok('agents.researchStarted')
    },
    onError: (error) => notify.fail(error, 'agents.researchStartFailed'),
  })
}

export function useCancelResearch() {
  const queryClient = useQueryClient()
  const notify = useNotify()
  return useMutation({
    mutationFn: (id: string) => researchApi.cancel(id),
    onSuccess: (run) => {
      queryClient.setQueryData(AGENT_QUERY_KEYS.researchRun(run.id), run)
      queryClient.invalidateQueries({ queryKey: AGENT_QUERY_KEYS.research(run.notebook_id) })
    },
    onError: (error) => notify.fail(error, 'agents.actionFailed'),
  })
}

export function useDeleteResearch() {
  const queryClient = useQueryClient()
  const notify = useNotify()
  return useMutation({
    mutationFn: (id: string) => researchApi.remove(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['research', 'runs'] }),
    onError: (error) => notify.fail(error, 'agents.deleteFailed'),
  })
}

export function useAddResearchSources() {
  const queryClient = useQueryClient()
  const notify = useNotify()
  return useMutation({
    mutationFn: ({ id, urls }: { id: string; urls: string[] }) => researchApi.addSources(id, urls),
    onSuccess: (_data, { id }) => {
      queryClient.invalidateQueries({ queryKey: AGENT_QUERY_KEYS.researchRun(id) })
      queryClient.invalidateQueries({ queryKey: ['sources'] })
    },
    onError: (error) => notify.fail(error, 'agents.addSourcesFailed'),
  })
}

export function useResearchSchedules() {
  return useQuery({ queryKey: AGENT_QUERY_KEYS.schedules, queryFn: researchApi.schedules })
}

export function useSaveResearchSchedule() {
  const queryClient = useQueryClient()
  const notify = useNotify()
  return useMutation({
    mutationFn: ({ id, payload }: { id?: string; payload: ResearchScheduleInput }) =>
      id ? researchApi.updateSchedule(id, payload) : researchApi.createSchedule(payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: AGENT_QUERY_KEYS.schedules })
      notify.ok('agents.scheduleSaved')
    },
    onError: (error) => notify.fail(error, 'agents.saveFailed'),
  })
}

export function useDeleteResearchSchedule() {
  const queryClient = useQueryClient()
  const notify = useNotify()
  return useMutation({
    mutationFn: (id: string) => researchApi.removeSchedule(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: AGENT_QUERY_KEYS.schedules }),
    onError: (error) => notify.fail(error, 'agents.deleteFailed'),
  })
}

export function useRunResearchSchedule() {
  const queryClient = useQueryClient()
  const notify = useNotify()
  return useMutation({
    mutationFn: (id: string) => researchApi.runSchedule(id),
    onSuccess: () => {
      notify.ok('agents.scheduleQueued')
      setTimeout(
        () => queryClient.invalidateQueries({ queryKey: AGENT_QUERY_KEYS.schedules }),
        3_000
      )
    },
    onError: (error) => notify.fail(error, 'agents.actionFailed'),
  })
}

// --- MCP servers -------------------------------------------------------------

export function useMcpServers() {
  return useQuery({ queryKey: AGENT_QUERY_KEYS.mcpServers, queryFn: mcpApi.list })
}

export function useMcpPolicy() {
  return useQuery({ queryKey: AGENT_QUERY_KEYS.mcpPolicy, queryFn: mcpApi.policy })
}

function useMcpMutation<T>(fn: (input: T) => Promise<unknown>, okKey?: string) {
  const queryClient = useQueryClient()
  const notify = useNotify()
  return useMutation({
    mutationFn: fn,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: AGENT_QUERY_KEYS.mcpServers })
      queryClient.invalidateQueries({ queryKey: AGENT_QUERY_KEYS.tools })
      if (okKey) notify.ok(okKey)
    },
    onError: (error) => notify.fail(error, 'agents.actionFailed'),
  })
}

export const useCreateMcpServer = () =>
  useMcpMutation((payload: McpServerCreate) => mcpApi.create(payload), 'agents.mcpSaved')
export const useUpdateMcpServer = () =>
  useMcpMutation(({ id, payload }: { id: string; payload: McpServerUpdate }) =>
    mcpApi.update(id, payload)
  )
export const useDeleteMcpServer = () => useMcpMutation((id: string) => mcpApi.remove(id))
export const useRefreshMcpServer = () => useMcpMutation((id: string) => mcpApi.refresh(id))

// --- Integrations ------------------------------------------------------------

export function useIntegrationSettings() {
  return useQuery({ queryKey: AGENT_QUERY_KEYS.integrations, queryFn: integrationsApi.settings })
}

export function useUpdateIntegrationSettings() {
  const queryClient = useQueryClient()
  const notify = useNotify()
  return useMutation({
    mutationFn: (payload: IntegrationSettingsUpdate) => integrationsApi.updateSettings(payload),
    onSuccess: (data) => {
      queryClient.setQueryData(AGENT_QUERY_KEYS.integrations, data)
      notify.ok('agents.settingsSaved')
    },
    onError: (error) => notify.fail(error, 'agents.saveFailed'),
  })
}

export function useTestEmail() {
  const notify = useNotify()
  return useMutation({
    mutationFn: (to: string) => integrationsApi.testEmail(to),
    onSuccess: () => notify.ok('agents.testEmailSent'),
    onError: (error) => notify.fail(error, 'agents.testEmailFailed'),
  })
}

// --- Webhooks ----------------------------------------------------------------

export function useWebhooks() {
  return useQuery({ queryKey: AGENT_QUERY_KEYS.webhooks, queryFn: webhooksApi.list })
}

export function useWebhookEvents() {
  return useQuery({ queryKey: AGENT_QUERY_KEYS.webhookEvents, queryFn: webhooksApi.events })
}

export function useWebhookDeliveries(id: string | null) {
  return useQuery({
    queryKey: AGENT_QUERY_KEYS.webhookDeliveries(id ?? ''),
    queryFn: () => webhooksApi.deliveries(id as string),
    enabled: !!id,
  })
}

function useWebhookMutation<T, R>(fn: (input: T) => Promise<R>) {
  const queryClient = useQueryClient()
  const notify = useNotify()
  return useMutation({
    mutationFn: fn,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: AGENT_QUERY_KEYS.webhooks }),
    onError: (error) => notify.fail(error, 'agents.actionFailed'),
  })
}

export const useCreateWebhook = () =>
  useWebhookMutation((payload: WebhookCreate) => webhooksApi.create(payload))
export const useUpdateWebhook = () =>
  useWebhookMutation(({ id, payload }: { id: string; payload: WebhookUpdate }) =>
    webhooksApi.update(id, payload)
  )
export const useDeleteWebhook = () => useWebhookMutation((id: string) => webhooksApi.remove(id))
export const useRotateWebhookSecret = () =>
  useWebhookMutation((id: string) => webhooksApi.rotate(id))
export const useTestWebhook = () => useWebhookMutation((id: string) => webhooksApi.test(id))

// --- Web search --------------------------------------------------------------

export function useWebSearchProviders() {
  return useQuery({ queryKey: AGENT_QUERY_KEYS.webProviders, queryFn: webSearchApi.providers })
}

export function useWebSearchSettings() {
  return useQuery({ queryKey: AGENT_QUERY_KEYS.webSettings, queryFn: webSearchApi.settings })
}

export function useUpdateWebSearchSettings() {
  const queryClient = useQueryClient()
  const notify = useNotify()
  return useMutation({
    mutationFn: (payload: WebSearchSettingsUpdate) => webSearchApi.update(payload),
    onSuccess: (data) => {
      queryClient.setQueryData(AGENT_QUERY_KEYS.webSettings, data)
      queryClient.invalidateQueries({ queryKey: AGENT_QUERY_KEYS.webProviders })
      notify.ok('agents.settingsSaved')
    },
    onError: (error) => notify.fail(error, 'agents.saveFailed'),
  })
}
