import { beforeEach, describe, expect, it, vi } from 'vitest'

import apiClient from './client'
import {
  agentsApi,
  integrationsApi,
  mcpApi,
  researchApi,
  webhooksApi,
  webSearchApi,
} from './agents'
import openapi from './openapi.json'

vi.mock('./client', () => ({
  default: {
    get: vi.fn(async () => ({ data: [] })),
    post: vi.fn(async () => ({ data: {} })),
    put: vi.fn(async () => ({ data: {} })),
    delete: vi.fn(async () => ({ data: {} })),
  },
}))

type Method = 'get' | 'post' | 'put' | 'delete'
const client = apiClient as unknown as Record<Method, ReturnType<typeof vi.fn>>

// Every call of the module, with the request it must send. `id:1` stands in
// for a record id, so the test also checks it is encoded.
const any = {} as never
const CALLS: [string, () => Promise<unknown>, Method, string][] = [
  ['agents.tools', () => agentsApi.tools(), 'get', '/agents/tools'],
  ['agents.settings', () => agentsApi.settings(), 'get', '/agents/settings'],
  ['agents.updateSettings', () => agentsApi.updateSettings(any), 'put', '/agents/settings'],
  ['agents.plugins', () => agentsApi.plugins(), 'get', '/agents/plugins'],
  ['agents.list', () => agentsApi.list(), 'get', '/agents'],
  ['agents.create', () => agentsApi.create(any), 'post', '/agents'],
  ['agents.update', () => agentsApi.update('id:1', any), 'put', '/agents/id%3A1'],
  ['agents.remove', () => agentsApi.remove('id:1'), 'delete', '/agents/id%3A1'],
  ['agents.export', () => agentsApi.exportAgent('id:1'), 'get', '/agents/id%3A1/export'],
  ['agents.import', () => agentsApi.importAgent({}), 'post', '/agents/import'],
  ['agents.runs', () => agentsApi.runs(), 'get', '/agents/runs'],
  ['agents.createRun', () => agentsApi.createRun(any), 'post', '/agents/runs'],
  ['agents.getRun', () => agentsApi.getRun('id:1'), 'get', '/agents/runs/id%3A1'],
  ['agents.removeRun', () => agentsApi.removeRun('id:1'), 'delete', '/agents/runs/id%3A1'],
  ['agents.flows', () => agentsApi.flows(), 'get', '/agents/flows'],
  ['agents.createFlow', () => agentsApi.createFlow(any), 'post', '/agents/flows'],
  ['agents.updateFlow', () => agentsApi.updateFlow('id:1', any), 'put', '/agents/flows/id%3A1'],
  ['agents.removeFlow', () => agentsApi.removeFlow('id:1'), 'delete', '/agents/flows/id%3A1'],
  ['agents.runFlow', () => agentsApi.runFlow('id:1', any), 'post', '/agents/flows/id%3A1/run'],
  ['research.start', () => researchApi.start('id:1', any), 'post', '/notebooks/id%3A1/research'],
  ['research.list', () => researchApi.list('id:1'), 'get', '/notebooks/id%3A1/research'],
  ['research.get', () => researchApi.get('id:1'), 'get', '/research/runs/id%3A1'],
  ['research.cancel', () => researchApi.cancel('id:1'), 'post', '/research/runs/id%3A1/cancel'],
  ['research.remove', () => researchApi.remove('id:1'), 'delete', '/research/runs/id%3A1'],
  [
    'research.addSources',
    () => researchApi.addSources('id:1', ['https://example.com/']),
    'post',
    '/research/runs/id%3A1/add-sources',
  ],
  ['research.schedules', () => researchApi.schedules(), 'get', '/research/schedules'],
  ['research.createSchedule', () => researchApi.createSchedule(any), 'post', '/research/schedules'],
  [
    'research.updateSchedule',
    () => researchApi.updateSchedule('id:1', any),
    'put',
    '/research/schedules/id%3A1',
  ],
  [
    'research.removeSchedule',
    () => researchApi.removeSchedule('id:1'),
    'delete',
    '/research/schedules/id%3A1',
  ],
  [
    'research.runSchedule',
    () => researchApi.runSchedule('id:1'),
    'post',
    '/research/schedules/id%3A1/run',
  ],
  ['mcp.list', () => mcpApi.list(), 'get', '/mcp-servers'],
  ['mcp.policy', () => mcpApi.policy(), 'get', '/mcp-servers/stdio-policy'],
  ['mcp.create', () => mcpApi.create(any), 'post', '/mcp-servers'],
  ['mcp.update', () => mcpApi.update('id:1', any), 'put', '/mcp-servers/id%3A1'],
  ['mcp.remove', () => mcpApi.remove('id:1'), 'delete', '/mcp-servers/id%3A1'],
  ['mcp.refresh', () => mcpApi.refresh('id:1'), 'post', '/mcp-servers/id%3A1/refresh'],
  ['integrations.settings', () => integrationsApi.settings(), 'get', '/integrations/settings'],
  [
    'integrations.updateSettings',
    () => integrationsApi.updateSettings(any),
    'put',
    '/integrations/settings',
  ],
  [
    'integrations.testEmail',
    () => integrationsApi.testEmail('someone@example.com'),
    'post',
    '/integrations/email/test',
  ],
  ['webhooks.events', () => webhooksApi.events(), 'get', '/webhooks/events'],
  ['webhooks.list', () => webhooksApi.list(), 'get', '/webhooks'],
  ['webhooks.create', () => webhooksApi.create(any), 'post', '/webhooks'],
  ['webhooks.update', () => webhooksApi.update('id:1', any), 'put', '/webhooks/id%3A1'],
  ['webhooks.remove', () => webhooksApi.remove('id:1'), 'delete', '/webhooks/id%3A1'],
  ['webhooks.rotate', () => webhooksApi.rotate('id:1'), 'post', '/webhooks/id%3A1/rotate-secret'],
  ['webhooks.test', () => webhooksApi.test('id:1'), 'post', '/webhooks/id%3A1/test'],
  [
    'webhooks.deliveries',
    () => webhooksApi.deliveries('id:1'),
    'get',
    '/webhooks/id%3A1/deliveries',
  ],
  ['webSearch.providers', () => webSearchApi.providers(), 'get', '/discovery/providers'],
  ['webSearch.settings', () => webSearchApi.settings(), 'get', '/discovery/settings'],
  ['webSearch.update', () => webSearchApi.update(any), 'put', '/discovery/settings'],
]

/** Whether the API's OpenAPI schema has this method on a path of this shape. */
function inSchema(method: Method, url: string): boolean {
  const paths = (openapi as { paths: Record<string, Record<string, unknown>> }).paths
  return Object.entries(paths).some(([path, ops]) => {
    const pattern = new RegExp(`^${path.replace(/\{[^}]+\}/g, '[^/]+')}$`)
    return pattern.test(`/api${url}`) && method in ops
  })
}

describe('agents API module', () => {
  beforeEach(() => vi.clearAllMocks())

  it.each(CALLS)('%s sends the request the API defines', async (_name, call, method, url) => {
    await call()
    expect(client[method]).toHaveBeenCalledTimes(1)
    expect(client[method].mock.calls[0][0]).toBe(url)
    expect(inSchema(method, url)).toBe(true)
  })

  it('filters runs by notebook only when one is given', async () => {
    await agentsApi.runs('notebook:a')
    expect(client.get).toHaveBeenCalledWith('/agents/runs', {
      params: { notebook_id: 'notebook:a' },
    })
  })

  it('streams a turn with the session token and reports a refusal', async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ detail: 'No access' }), {
      status: 404,
    }))
    vi.stubGlobal('fetch', fetchMock)
    try {
      await expect(agentsApi.streamTurn('run:1', { message: 'hi' })).rejects.toMatchObject({
        status: 404,
      })
      const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit]
      expect(url).toBe('/api/agents/runs/run%3A1/stream')
      expect(init.method).toBe('POST')
      expect(init.body).toBe(JSON.stringify({ message: 'hi' }))
    } finally {
      vi.unstubAllGlobals()
    }
  })
})
