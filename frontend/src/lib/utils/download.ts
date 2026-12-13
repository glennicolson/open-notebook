import type { AxiosResponse } from 'axios'

/** File name from a Content-Disposition header, if it carries one. */
export function filenameFromDisposition(header: string | undefined): string | null {
  if (!header) return null
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(header)
  if (encoded) {
    try {
      return decodeURIComponent(encoded[1])
    } catch {
      return encoded[1]
    }
  }
  const plain = /filename="?([^";]+)"?/i.exec(header)
  return plain ? plain[1] : null
}

/** Save a blob response as a file, named by the server or by `fallbackName`. */
export function saveBlobResponse(response: AxiosResponse<Blob>, fallbackName: string): void {
  const filename =
    filenameFromDisposition(response.headers?.['content-disposition'] as string | undefined) || fallbackName
  const url = window.URL.createObjectURL(response.data)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  document.body.removeChild(link)
  window.URL.revokeObjectURL(url)
}
