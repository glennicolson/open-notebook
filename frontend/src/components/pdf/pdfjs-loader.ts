/**
 * Loads pdf.js on demand, in the browser only, with its worker bundled from
 * the package (see `pdf.worker.ts`). One worker is shared by every viewer.
 */
type PdfJs = typeof import('pdfjs-dist')

let pdfjsPromise: Promise<PdfJs> | null = null

export function loadPdfJs(): Promise<PdfJs> {
  if (!pdfjsPromise) {
    pdfjsPromise = import('pdfjs-dist')
      .then((pdfjs) => {
        if (!pdfjs.GlobalWorkerOptions.workerPort) {
          pdfjs.GlobalWorkerOptions.workerPort = new Worker(new URL('./pdf.worker.ts', import.meta.url), {
            type: 'module',
          })
        }
        return pdfjs
      })
      .catch((error) => {
        // Let a later viewer try again.
        pdfjsPromise = null
        throw error
      })
  }
  return pdfjsPromise
}
