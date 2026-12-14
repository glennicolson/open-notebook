import { APIRequestContext, expect } from '@playwright/test'
import { API_URL, FAKE_URL } from './stack'

/**
 * Talks to the API directly: to set a journey up without clicking through
 * screens it is not about, and to assert on what the UI left in the database.
 */
export class Api {
  constructor(
    private readonly request: APIRequestContext,
    private readonly token?: string
  ) {}

  private headers(): Record<string, string> {
    return this.token ? { Authorization: `Bearer ${this.token}` } : {}
  }

  async get<T = any>(path: string): Promise<T> {
    const response = await this.request.get(`${API_URL}/api${path}`, { headers: this.headers() })
    expect(response.ok(), `GET ${path} -> ${response.status()} ${await response.text()}`).toBeTruthy()
    return response.json()
  }

  async send<T = any>(method: 'POST' | 'PUT' | 'DELETE', path: string, data?: unknown): Promise<T> {
    const response = await this.request.fetch(`${API_URL}/api${path}`, {
      method,
      data,
      headers: this.headers(),
    })
    expect(
      response.ok(),
      `${method} ${path} -> ${response.status()} ${await response.text()}`
    ).toBeTruthy()
    const text = await response.text()
    return text ? JSON.parse(text) : (undefined as T)
  }

  post<T = any>(path: string, data?: unknown): Promise<T> {
    return this.send<T>('POST', path, data)
  }

  put<T = any>(path: string, data?: unknown): Promise<T> {
    return this.send<T>('PUT', path, data)
  }

  /** The raw response, for calls that are expected to fail. */
  raw(method: string, path: string, data?: unknown) {
    return this.request.fetch(`${API_URL}/api${path}`, { method, data, headers: this.headers() })
  }

  async createNotebook(name: string, description = ''): Promise<{ id: string; name: string }> {
    return this.post('/notebooks', { name, description })
  }

  async notebookByName(name: string): Promise<{ id: string; name: string; source_count: number }> {
    const notebooks = await this.get<any[]>('/notebooks')
    const found = notebooks.find((n) => n.name === name)
    expect(found, `notebook "${name}" exists`).toBeTruthy()
    return found
  }

  /** Create a text source and wait until the worker has processed and embedded it. */
  async createTextSource(notebookId: string, title: string, content: string): Promise<string> {
    const source = await this.post('/sources/json', {
      type: 'text',
      title,
      content,
      notebooks: [notebookId],
      embed: true,
      async_processing: true,
    })
    await this.waitForSourceEmbedded(source.id)
    return source.id
  }

  async waitForSourceEmbedded(sourceId: string): Promise<void> {
    await expect
      .poll(
        async () => {
          const source = await this.get(`/sources/${encodeURIComponent(sourceId)}`)
          return Boolean(source.embedded) && (source.embedded_chunks ?? 0) > 0
        },
        { message: `source ${sourceId} is embedded`, timeout: 60_000 }
      )
      .toBe(true)
  }

  async sourcesOf(notebookId: string): Promise<any[]> {
    return this.get(`/sources?notebook_id=${encodeURIComponent(notebookId)}`)
  }

  async usageEvents(query = ''): Promise<any[]> {
    const body = await this.get(`/usage/events${query ? `?${query}` : ''}`)
    return Array.isArray(body) ? body : (body.events ?? body.items ?? [])
  }
}

/** What the fake provider has been asked since the last reset. */
export class FakeProvider {
  constructor(private readonly request: APIRequestContext) {}

  async reset(): Promise<void> {
    await this.request.post(`${FAKE_URL}/__reset`)
  }

  async requests(): Promise<Array<{ method: string; path: string; body: any }>> {
    const response = await this.request.get(`${FAKE_URL}/__requests`)
    return (await response.json()).requests
  }
}
