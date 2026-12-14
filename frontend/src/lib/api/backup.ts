import apiClient from './client'
import { BackupInfo, BackupJobResponse, RestoreResult, RestoreSource } from '@/lib/types/backup'

export const backupApi = {
  list: async () => {
    const response = await apiClient.get<BackupInfo[]>('/backup')
    return response.data
  },

  /** Queues a backup; the archive is written by a background worker. */
  create: async (label?: string) => {
    const response = await apiClient.post<BackupJobResponse>('/backup', label ? { label } : {})
    return response.data
  },

  /** The archive itself, fetched through the client so auth headers are sent. */
  download: async (name: string) => {
    const response = await apiClient.get<Blob>(`/backup/${encodeURIComponent(name)}/download`, {
      responseType: 'blob',
      // Archives can be large; the default request budget is sized for LLM calls.
      timeout: 0,
    })
    return response.data
  },

  delete: async (name: string) => {
    const response = await apiClient.delete<{ success: boolean; name: string }>(
      `/backup/${encodeURIComponent(name)}`
    )
    return response.data
  },

  /**
   * Replaces all current data with the backup's. `force` must be true when the
   * database is not empty (the server answers 409 otherwise). While a login is
   * set the server also wants its current password (400 without it).
   */
  restore: async (source: RestoreSource, force: boolean, currentPassword?: string) => {
    const formData = new FormData()
    if (source.kind === 'server') {
      formData.append('backup_name', source.name)
    } else {
      formData.append('file', source.file)
    }
    formData.append('force', force ? 'true' : 'false')
    if (currentPassword) formData.append('current_password', currentPassword)

    const response = await apiClient.post<RestoreResult>('/restore', formData, { timeout: 0 })
    return response.data
  },
}

export default backupApi
