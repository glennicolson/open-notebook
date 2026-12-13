import type { AxiosResponse } from 'axios'

import apiClient from './client'
import type {
  Artifact,
  ArtifactExportFormat,
  ArtifactFormats,
  ArtifactType,
  ArtifactTypeInput,
  GenerateArtifactRequest,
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
}
