import apiClient from './client'
import type {
  InstanceActivity,
  LibraryCopyResponse,
  LibraryKind,
  LibrarySharing,
  LibraryVisibility,
  NotebookUsage,
} from '@/lib/types/shared-library'

const enc = encodeURIComponent

export const sharedLibraryApi = {
  sharing: async (kind: LibraryKind, id: string) =>
    (await apiClient.get<LibrarySharing>(`/shared-items/${kind}/${enc(id)}`)).data,

  setVisibility: async (kind: LibraryKind, id: string, visibility: LibraryVisibility) =>
    (
      await apiClient.put<LibrarySharing>(`/shared-items/${kind}/${enc(id)}/visibility`, {
        visibility,
      })
    ).data,

  copy: async (kind: LibraryKind, id: string) =>
    (await apiClient.post<LibraryCopyResponse>(`/shared-items/${kind}/${enc(id)}/copy`)).data,
}

export const usageAnalyticsApi = {
  notebook: async (notebookId: string, days: number) =>
    (
      await apiClient.get<NotebookUsage>(`/notebooks/${enc(notebookId)}/usage-analytics`, {
        params: { days },
      })
    ).data,

  instance: async (days: number) =>
    (await apiClient.get<InstanceActivity>('/admin/activity', { params: { days } })).data,
}
