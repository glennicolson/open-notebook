import { beforeEach, describe, expect, it, vi } from 'vitest'

import apiClient from './client'
import { artifactsApi, artifactTypesApi, outputsApi } from './artifacts'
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
const any = {} as never

const CALLS: [string, () => Promise<unknown>, Method, string][] = [
  ['types.list', () => artifactTypesApi.list(), 'get', '/artifact-types'],
  ['types.formats', () => artifactTypesApi.formats(), 'get', '/artifact-types/formats'],
  ['types.create', () => artifactTypesApi.create(any), 'post', '/artifact-types'],
  ['types.update', () => artifactTypesApi.update('t1', any), 'put', '/artifact-types/t1'],
  ['types.delete', () => artifactTypesApi.delete('t1'), 'delete', '/artifact-types/t1'],
  [
    'types.restoreDefaults',
    () => artifactTypesApi.restoreDefaults(),
    'post',
    '/artifact-types/restore-defaults',
  ],
  ['artifacts.list', () => artifactsApi.list('notebook:a'), 'get', '/artifacts'],
  ['artifacts.get', () => artifactsApi.get('a1'), 'get', '/artifacts/a1'],
  ['artifacts.generate', () => artifactsApi.generate(any), 'post', '/artifacts'],
  ['artifacts.regenerate', () => artifactsApi.regenerate('a1'), 'post', '/artifacts/a1/regenerate'],
  ['artifacts.delete', () => artifactsApi.delete('a1'), 'delete', '/artifacts/a1'],
  ['artifacts.export', () => artifactsApi.export('a1', 'md' as never), 'get', '/artifacts/a1/export'],
  ['artifacts.versions', () => artifactsApi.versions('a1'), 'get', '/artifacts/a1/versions'],
  ['artifacts.version', () => artifactsApi.version('a1', 2), 'get', '/artifacts/a1/versions/2'],
  ['artifacts.revise', () => artifactsApi.revise('a1', 'shorter'), 'post', '/artifacts/a1/revise'],
  [
    'artifacts.restore',
    () => artifactsApi.restore('a1', 2),
    'post',
    '/artifacts/a1/versions/2/restore',
  ],
  ['outputs.settings', () => outputsApi.settings(), 'get', '/outputs/settings'],
  ['outputs.updateSettings', () => outputsApi.updateSettings({}), 'put', '/outputs/settings'],
  ['outputs.capabilities', () => outputsApi.capabilities(), 'get', '/outputs/capabilities'],
  ['outputs.sandbox', () => outputsApi.sandbox(), 'get', '/outputs/sandbox'],
  ['outputs.buildSandbox', () => outputsApi.buildSandbox(), 'post', '/outputs/sandbox/build'],
]

function inSchema(method: Method, url: string): boolean {
  const paths = (openapi as { paths: Record<string, Record<string, unknown>> }).paths
  return Object.entries(paths).some(([path, ops]) => {
    const pattern = new RegExp(`^${path.replace(/\{[^}]+\}/g, '[^/]+')}$`)
    return pattern.test(`/api${url}`) && method in ops
  })
}

describe('artifacts API module', () => {
  beforeEach(() => vi.clearAllMocks())

  it.each(CALLS)('%s sends the request the API defines', async (_name, call, method, url) => {
    await call()
    expect(client[method].mock.calls[0][0]).toBe(url)
    expect(inSchema(method, url)).toBe(true)
  })

  it('asks for a produced file by its encoded name and version', async () => {
    await artifactsApi.file('a1', 'chart one.png', 3)
    expect(client.get).toHaveBeenCalledWith('/artifacts/a1/files/chart%20one.png', {
      params: { version: 3 },
      responseType: 'blob',
    })
  })

  it('sends an upload as a form with the file and the fields that are set', async () => {
    const file = new File(['a,b'], 'data.csv')
    await artifactsApi.generateFromUpload({
      file,
      notebook_id: 'notebook:a',
      instructions: '',
    } as never)
    const [url, form] = client.post.mock.calls[0] as [string, FormData]
    expect(url).toBe('/artifacts/upload')
    expect(form.get('notebook_id')).toBe('notebook:a')
    expect(form.has('instructions')).toBe(false)
    expect(form.get('file')).toBeInstanceOf(File)
  })
})
