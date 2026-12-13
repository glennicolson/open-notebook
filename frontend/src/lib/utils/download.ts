/**
 * Helpers for downloads that have to go through `apiClient` (so the auth
 * header is sent) instead of a plain link.
 */

/** File name from a Content-Disposition header, if it carries one. */
export function filenameFromContentDisposition(header: unknown): string | null {
  if (typeof header !== 'string' || !header) return null

  // RFC 5987 form first: filename*=UTF-8''encoded%20name.zip
  const extended = /filename\*\s*=\s*([^']*)'[^']*'([^;]+)/i.exec(header)
  if (extended) {
    try {
      return decodeURIComponent(extended[2].trim())
    } catch {
      // Fall through to the plain form.
    }
  }

  const quoted = /filename\s*=\s*"([^"]*)"/i.exec(header)
  if (quoted && quoted[1]) return quoted[1]

  const bare = /filename\s*=\s*([^;]+)/i.exec(header)
  if (bare && bare[1].trim()) return bare[1].trim()

  return null
}

/** Characters no file system accepts, replaced so the fallback name is usable. */
export function safeFilename(name: string, fallback = 'download'): string {
  const cleaned = name.replace(/[\\/:*?"<>|\u0000-\u001f]+/g, '_').trim()
  return cleaned || fallback
}

/** Hands a blob to the browser as a file download. */
export function saveBlob(blob: Blob, filename: string): void {
  const url = window.URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.URL.revokeObjectURL(url)
}

/** Human-readable size, e.g. 1536 -> "1.5 KB". */
export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  const index = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1)
  const value = bytes / Math.pow(1024, index)
  return `${index === 0 ? value : value.toFixed(1)} ${units[index]}`
}

/** Alias kept for callers that use the shorter name. */
export const filenameFromDisposition = (header: string | undefined): string | null => {
  const name = filenameFromContentDisposition(header)
  if (name !== null || !header) return name
  // A malformed percent-encoded name is still better than no name at all.
  const raw = /filename\*=UTF-8''([^;]+)/i.exec(header)
  return raw ? raw[1] : null
}

/** Save a blob response as a file, named by the server or by `fallbackName`. */
export function saveBlobResponse(
  response: { data: Blob; headers?: Record<string, unknown> },
  fallbackName: string
): void {
  const filename =
    filenameFromContentDisposition(response.headers?.['content-disposition']) || fallbackName
  saveBlob(response.data, filename)
}
