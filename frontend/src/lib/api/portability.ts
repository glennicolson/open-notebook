import apiClient from './client'
import { NotebookImportResponse } from '@/lib/types/portability'
import { filenameFromContentDisposition } from '@/lib/utils/download'

export const portabilityApi = {
  /** The notebook as a zip bundle, plus the file name the server suggests. */
  exportNotebook: async (notebookId: string) => {
    const response = await apiClient.get<Blob>(
      `/notebooks/${encodeURIComponent(notebookId)}/export`,
      { responseType: 'blob', timeout: 0 }
    )
    return {
      blob: response.data,
      filename: filenameFromContentDisposition(response.headers?.['content-disposition']),
    }
  },

  /** Accepts an Open Notebook bundle or a plain zip of source files. */
  importNotebook: async (file: File, name?: string) => {
    const formData = new FormData()
    formData.append('file', file)
    if (name) formData.append('name', name)

    const response = await apiClient.post<NotebookImportResponse>('/notebooks/import', formData, {
      timeout: 0,
    })
    return response.data
  },
}

export default portabilityApi
