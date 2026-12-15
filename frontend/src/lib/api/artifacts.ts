import type { AxiosResponse } from 'axios'

import apiClient from './client'
import type {
  Artifact,
  ArtifactExportFormat,
  ArtifactFormats,
  ArtifactType,
  ArtifactTypeInput,
  ArtifactVersion,
  GenerateArtifactRequest,
  GenerateFromUploadRequest,
  OutputCapabilities,
  OutputSettings,
  SandboxStatus,
} from '@/lib/types/artifacts'

export const artifactTypesApi = {
  list: async () => (await apiClient.get<ArtifactType[]>('/artifact-types')).data,
  formats: async () => (await apiClient.get<ArtifactFormats>('/artifact-types/formats')).data,
  create: async (data: ArtifactTypeInput) => (await apiClient.post<ArtifactType>('/artifact-types', data)).data,
  update: async (id: string, data: Partial<Omit<ArtifactTypeInput, 'name'>>) =>
    (await apiClient.put<ArtifactType>(`/artifact-types/${id}`, data)).data,
  delete: async (id: string) => {
    await apiClient.delete(`/artifact-types/${id}`)
  },
  restoreDefaults: async () => (await apiClient.post<ArtifactType[]>('/artifact-types/restore-defaults')).data,
}

export const artifactsApi = {
  list: async (notebookId: string) =>
    (await apiClient.get<Artifact[]>('/artifacts', { params: { notebook_id: notebookId } })).data,
  get: async (id: string) => (await apiClient.get<Artifact>(`/artifacts/${id}`)).data,
  generate: async (data: GenerateArtifactRequest) => (await apiClient.post<Artifact>('/artifacts', data)).data,
  regenerate: async (id: string) => (await apiClient.post<Artifact>(`/artifacts/${id}/regenerate`)).data,
  delete: async (id: string) => {
    await apiClient.delete(`/artifacts/${id}`)
  },
  export: async (id: string, format: ArtifactExportFormat): Promise<AxiosResponse<Blob>> =>
    apiClient.get(`/artifacts/${id}/export`, { params: { format }, responseType: 'blob' }),
  /** Data analysis or a file edit on a file uploaded now (multipart). */
  generateFromUpload: async ({ file, ...fields }: GenerateFromUploadRequest) => {
    const form = new FormData()
    for (const [key, value] of Object.entries(fields)) {
      if (value) form.append(key, value)
    }
    form.append('file', file)
    return (await apiClient.post<Artifact>('/artifacts/upload', form)).data
  },
  /** A produced file as a blob (the API needs the auth header, so no plain <img src>). */
  file: async (id: string, name: string, version?: number): Promise<Blob> =>
    (
      await apiClient.get(`/artifacts/${id}/files/${encodeURIComponent(name)}`, {
        params: version === undefined ? {} : { version },
        responseType: 'blob',
      })
    ).data,
  versions: async (id: string) => (await apiClient.get<ArtifactVersion[]>(`/artifacts/${id}/versions`)).data,
  version: async (id: string, number: number) =>
    (await apiClient.get<ArtifactVersion>(`/artifacts/${id}/versions/${number}`)).data,
  revise: async (id: string, instruction: string) =>
    (await apiClient.post<Artifact>(`/artifacts/${id}/revise`, { instruction })).data,
  restore: async (id: string, number: number) =>
    (await apiClient.post<Artifact>(`/artifacts/${id}/versions/${number}/restore`)).data,
}

export const outputsApi = {
  settings: async () => (await apiClient.get<OutputSettings>('/outputs/settings')).data,
  updateSettings: async (data: Partial<OutputSettings>) =>
    (await apiClient.put<OutputSettings>('/outputs/settings', data)).data,
  capabilities: async () => (await apiClient.get<OutputCapabilities>('/outputs/capabilities')).data,
  sandbox: async () => (await apiClient.get<SandboxStatus>('/outputs/sandbox')).data,
  buildSandbox: async () => (await apiClient.post<SandboxStatus>('/outputs/sandbox/build')).data,
}
