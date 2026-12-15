import apiClient from './client'
import { filenameFromContentDisposition, saveBlob } from '@/lib/utils/download'

export type ChatExportFormat = 'markdown' | 'json' | 'pdf'

export const CHAT_EXPORT_EXTENSIONS: Record<ChatExportFormat, string> = {
  markdown: 'md',
  json: 'json',
  pdf: 'pdf',
}

function blobText(blob: Blob): Promise<string> {
  if (typeof blob.text === 'function') return blob.text()
  // Older runtimes (and jsdom) have no Blob.text().
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result ?? ''))
    reader.onerror = () => reject(reader.error)
    reader.readAsText(blob)
  })
}

/**
 * The server's reason from a failed blob request (its JSON body arrives as a
 * Blob), or null when there is none.
 */
export async function readBlobErrorDetail(error: unknown): Promise<string | null> {
  const data = (error as { response?: { data?: unknown } })?.response?.data
  if (!(data instanceof Blob)) return null
  try {
    const parsed = JSON.parse(await blobText(data)) as { detail?: unknown }
    return typeof parsed.detail === 'string' && parsed.detail ? parsed.detail : null
  } catch {
    return null
  }
}

export const chatExportApi = {
  /** The chat session as a file, plus the file name the server suggests. */
  exportSession: async (sessionId: string, format: ChatExportFormat) => {
    const response = await apiClient.get<Blob>(
      `/chat/sessions/${encodeURIComponent(sessionId)}/export`,
      { params: { format }, responseType: 'blob', timeout: 0 }
    )
    return {
      blob: response.data,
      filename: filenameFromContentDisposition(response.headers?.['content-disposition']),
    }
  },

  /** Downloads the chat session in `format` through the browser. */
  downloadSession: async (sessionId: string, format: ChatExportFormat) => {
    const { blob, filename } = await chatExportApi.exportSession(sessionId, format)
    saveBlob(blob, filename ?? `chat.${CHAT_EXPORT_EXTENSIONS[format]}`)
  },
}

export default chatExportApi
