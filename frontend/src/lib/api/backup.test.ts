import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import type { InternalAxiosRequestConfig } from 'axios'
import { apiClient } from './client'
import { backupApi } from './backup'
import { portabilityApi } from './portability'

const originalAdapter = apiClient.defaults.adapter
const originalBaseURL = apiClient.defaults.baseURL
let requests: InternalAxiosRequestConfig[]
let responseHeaders: Record<string, string>

beforeEach(() => {
  requests = []
  responseHeaders = {}
  apiClient.defaults.baseURL = 'https://api.example.test/api'
  apiClient.defaults.adapter = async (config) => {
    requests.push(config)
    return { data: {}, status: 200, statusText: 'OK', headers: responseHeaders, config }
  }
})

afterEach(() => {
  apiClient.defaults.adapter = originalAdapter
  apiClient.defaults.baseURL = originalBaseURL
})

const fields = (config: InternalAxiosRequestConfig) =>
  Object.fromEntries((config.data as FormData).entries())

describe('backupApi.restore', () => {
  it('names a server-side backup and sends force as a form string', async () => {
    await backupApi.restore({ kind: 'server', name: 'backup-1.tar.gz' }, true)

    expect(requests[0].url).toBe('/restore')
    expect(requests[0].method).toBe('post')
    expect(fields(requests[0])).toEqual({ backup_name: 'backup-1.tar.gz', force: 'true' })
  })

  it('sends the current password when one is given', async () => {
    await backupApi.restore({ kind: 'server', name: 'backup-1.tar.gz' }, true, 'pw')

    expect(fields(requests[0])).toEqual({
      backup_name: 'backup-1.tar.gz',
      force: 'true',
      current_password: 'pw',
    })
  })

  it('uploads the archive when restoring from a file', async () => {
    const file = new File(['archive'], 'elsewhere.tar.gz')
    await backupApi.restore({ kind: 'file', file }, false)

    const sent = fields(requests[0])
    expect(sent.force).toBe('false')
    expect((sent.file as File).name).toBe('elsewhere.tar.gz')
    expect(sent).not.toHaveProperty('backup_name')
  })
})

describe('backupApi', () => {
  it('queues a backup with its label', async () => {
    await backupApi.create('nightly')
    expect(requests[0].url).toBe('/backup')
    expect(JSON.parse(requests[0].data)).toEqual({ label: 'nightly' })
  })

  it('downloads the archive as a blob', async () => {
    await backupApi.download('backup 1.tar.gz')
    expect(requests[0].url).toBe('/backup/backup%201.tar.gz/download')
    expect(requests[0].responseType).toBe('blob')
  })
})

describe('portabilityApi', () => {
  it('exports a notebook as a blob with the file name the server suggests', async () => {
    responseHeaders = { 'content-disposition': 'attachment; filename="Research.zip"' }
    const result = await portabilityApi.exportNotebook('notebook:1')

    expect(requests[0].url).toBe('/notebooks/notebook%3A1/export')
    expect(requests[0].responseType).toBe('blob')
    expect(result.filename).toBe('Research.zip')
  })

  it('imports a zip, with the name only when one was given', async () => {
    const file = new File(['zip'], 'bundle.zip')
    await portabilityApi.importNotebook(file)
    await portabilityApi.importNotebook(file, 'Renamed')

    expect(requests[0].url).toBe('/notebooks/import')
    expect(fields(requests[0])).not.toHaveProperty('name')
    expect(fields(requests[1]).name).toBe('Renamed')
  })
})
