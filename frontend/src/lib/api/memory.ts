import apiClient from './client'

// Shapes of `api/routers/memory.py`. Hand-written until the generated API
// types are regenerated; then these can become ApiResponse<'MemoryResponse'> etc.

export interface MemorySettings {
  enabled: boolean
  auto_capture: boolean
  max_in_prompt: number
}

export type MemorySettingsUpdate = Partial<MemorySettings>

export interface Memory {
  id: string
  content: string
  enabled: boolean
  origin: string | null
  created_by: string | null
  created: string | null
  updated: string | null
  has_embedding: boolean
}

export interface MemoryCreateResult extends Memory {
  duplicate: boolean
}

export interface MemoryUpdate {
  content?: string
  enabled?: boolean
}

export const MEMORY_MAX_CHARS = 1000

export const memoryApi = {
  getSettings: async () => (await apiClient.get<MemorySettings>('/memory/settings')).data,

  updateSettings: async (data: MemorySettingsUpdate) =>
    (await apiClient.put<MemorySettings>('/memory/settings', data)).data,

  list: async (q?: string) =>
    (await apiClient.get<Memory[]>('/memory', { params: q ? { q } : undefined })).data,

  create: async (content: string) =>
    (await apiClient.post<MemoryCreateResult>('/memory', { content })).data,

  update: async (id: string, data: MemoryUpdate) =>
    (await apiClient.put<Memory>(`/memory/${encodeURIComponent(id)}`, data)).data,

  remove: async (id: string) => {
    await apiClient.delete(`/memory/${encodeURIComponent(id)}`)
  },

  removeAll: async () =>
    (await apiClient.delete<{ deleted: number }>('/memory', { params: { confirm: true } })).data,
}
