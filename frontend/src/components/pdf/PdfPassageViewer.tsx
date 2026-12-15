'use client'

import './pdf-text-layer.css'

import { useEffect, useRef, useState } from 'react'
import type { PDFDocumentProxy } from 'pdfjs-dist'
import { ChevronLeft, ChevronRight, FileText } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { sourcesApi } from '@/lib/api/sources'
import { useTranslation } from '@/lib/hooks/use-translation'
import {
  buildPdfTextIndex,
  findPassageInPdf,
  itemsInRange,
  looksLikePdf,
  type PdfPassageMatch,
  type PdfTextIndex,
} from '@/lib/utils/pdf-passage'
import { cn } from '@/lib/utils'
import { loadPdfJs } from './pdfjs-loader'

export type PdfFallbackReason = 'not-pdf' | 'load-failed' | 'not-found'

export interface PdfPassageViewerProps {
  sourceId: string
  /** Text of the cited passage (from the source's extracted text). */
  passage: string
  /** The original can't be shown with the passage: go back to the text view. */
  onFallback: (reason: PdfFallbackReason) => void
  className?: string
}

interface LoadedPdf {
  doc: PDFDocumentProxy
  index: PdfTextIndex
  match: PdfPassageMatch
}

const HIGHLIGHT_CLASS = 'pdf-passage-highlight'

/**
 * The original PDF of a source, opened at the cited passage.
 *
 * Downloads the file through `apiClient`, extracts the text of every page,
 * finds the passage (see `findPassageInPdf`) and renders that page with a
 * text layer whose matching spans are highlighted and scrolled into view.
 * One page is shown at a time; the arrows move between pages.
 */
export function PdfPassageViewer({ sourceId, passage, onFallback, className }: PdfPassageViewerProps) {
  const { t } = useTranslation()
  const [loaded, setLoaded] = useState<LoadedPdf | null>(null)
  const [page, setPage] = useState(0)
  const [rendering, setRendering] = useState(false)
  const containerRef = useRef<HTMLDivElement>(null)
  const pageRef = useRef<HTMLDivElement>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const textLayerRef = useRef<HTMLDivElement>(null)
  const fallbackRef = useRef(onFallback)
  useEffect(() => {
    fallbackRef.current = onFallback
  }, [onFallback])

  // Load the document and find the passage.
  useEffect(() => {
    let cancelled = false
    let loadingTask: { destroy: () => Promise<void> } | null = null
    const fail = (reason: PdfFallbackReason) => {
      if (!cancelled) fallbackRef.current(reason)
    }

    async function load() {
      let bytes: Uint8Array
      try {
        const response = await sourcesApi.downloadFile(sourceId)
        bytes = new Uint8Array(await response.data.arrayBuffer())
      } catch (error) {
        console.error('Unable to download the source PDF', error)
        return fail('load-failed')
      }
      if (cancelled) return
      if (!looksLikePdf(bytes)) return fail('not-pdf')

      try {
        const pdfjs = await loadPdfJs()
        if (cancelled) return
        const task = pdfjs.getDocument({ data: bytes, enableXfa: false })
        loadingTask = task
        const doc = await task.promise
        const pages: string[][] = []
        for (let n = 1; n <= doc.numPages; n++) {
          const pdfPage = await doc.getPage(n)
          const content = await pdfPage.getTextContent()
          pages.push(content.items.map((item) => ('str' in item ? item.str : '')))
          if (cancelled) return
        }
        const index = buildPdfTextIndex(pages)
        const match = findPassageInPdf(index, passage)
        if (!match) return fail('not-found')
        setLoaded({ doc, index, match })
        setPage(match.page)
      } catch (error) {
        console.error('Unable to open the source PDF', error)
        fail('load-failed')
      }
    }

    void load()
    return () => {
      cancelled = true
      void loadingTask?.destroy()
    }
  }, [sourceId, passage])

  // Render the current page with its text layer and highlight.
  useEffect(() => {
    if (!loaded) return
    let cancelled = false
    let renderTask: { cancel: () => void } | null = null
    let textLayer: { cancel: () => void } | null = null

    async function renderPage(current: LoadedPdf) {
      const canvas = canvasRef.current
      const layer = textLayerRef.current
      const pageElement = pageRef.current
      if (!canvas || !layer || !pageElement) return
      setRendering(true)
      try {
        const pdfjs = await loadPdfJs()
        const pdfPage = await current.doc.getPage(page + 1)
        if (cancelled) return
        const base = pdfPage.getViewport({ scale: 1 })
        const width = containerRef.current?.clientWidth || 800
        const scale = Math.max(0.5, Math.min(3, (width - 2) / base.width))
        const viewport = pdfPage.getViewport({ scale })
        const ratio = typeof window !== 'undefined' ? window.devicePixelRatio || 1 : 1
        const renderViewport = pdfPage.getViewport({ scale: scale * ratio })

        pageElement.style.setProperty('--scale-factor', String(scale))
        pageElement.style.setProperty('--user-unit', '1')
        pageElement.style.setProperty('--total-scale-factor', 'calc(var(--scale-factor) * var(--user-unit))')
        pageElement.style.width = `${Math.floor(viewport.width)}px`
        pageElement.style.height = `${Math.floor(viewport.height)}px`
        canvas.width = Math.floor(renderViewport.width)
        canvas.height = Math.floor(renderViewport.height)
        canvas.style.width = `${Math.floor(viewport.width)}px`
        canvas.style.height = `${Math.floor(viewport.height)}px`

        const task = pdfPage.render({ canvas, viewport: renderViewport })
        renderTask = task
        await task.promise
        if (cancelled) return

        layer.replaceChildren()
        const text = new pdfjs.TextLayer({
          textContentSource: await pdfPage.getTextContent(),
          container: layer,
          viewport,
        })
        textLayer = text
        await text.render()
        if (cancelled) return

        const hits = itemsInRange(
          text.textContentItemsStr,
          current.index.pageStarts[page] ?? 0,
          current.match
        )
        let first: HTMLElement | null = null
        for (const i of hits) {
          const div = text.textDivs[i]
          if (!div) continue
          div.classList.add(HIGHLIGHT_CLASS)
          first ??= div
        }
        if (first && typeof first.scrollIntoView === 'function') {
          first.scrollIntoView({ block: 'center' })
        }
      } catch (error) {
        if ((error as { name?: string })?.name !== 'RenderingCancelledException') {
          console.error('Unable to render the PDF page', error)
        }
      } finally {
        if (!cancelled) setRendering(false)
      }
    }

    void renderPage(loaded)
    return () => {
      cancelled = true
      renderTask?.cancel()
      textLayer?.cancel()
    }
  }, [loaded, page])

  const total = loaded?.doc.numPages ?? 0

  return (
    <div ref={containerRef} className={cn('w-full', className)} data-testid="pdf-passage-viewer">
      {!loaded ? (
        <p className="flex items-center gap-2 py-6 text-sm text-muted-foreground">
          <LoadingSpinner className="h-4 w-4" />
          {t('chatFeatures.media.loadingPdf')}
        </p>
      ) : (
        <div className="mb-3 flex items-center justify-between gap-2 text-xs text-muted-foreground">
          <span className="flex items-center gap-1.5">
            <FileText className="h-3.5 w-3.5" />
            {page === loaded.match.page
              ? t('chatFeatures.media.passageOnPage', { page: page + 1 })
              : t('chatFeatures.media.pdfPage', { page: page + 1, total })}
          </span>
          <span className="flex items-center gap-1">
            {rendering && <LoadingSpinner className="h-3.5 w-3.5" />}
            <Button
              variant="ghost"
              size="icon"
              className="h-7 w-7"
              aria-label={t('chatFeatures.media.previousPage')}
              disabled={page <= 0}
              onClick={() => setPage((p) => Math.max(0, p - 1))}
            >
              <ChevronLeft className="h-4 w-4" />
            </Button>
            <span className="font-mono tabular-nums">
              {page + 1}/{total}
            </span>
            <Button
              variant="ghost"
              size="icon"
              className="h-7 w-7"
              aria-label={t('chatFeatures.media.nextPage')}
              disabled={page >= total - 1}
              onClick={() => setPage((p) => Math.min(total - 1, p + 1))}
            >
              <ChevronRight className="h-4 w-4" />
            </Button>
          </span>
        </div>
      )}
      <div className={cn('overflow-x-auto', !loaded && 'hidden')}>
        <div ref={pageRef} className="pdf-passage-page relative mx-auto border border-border bg-card shadow-sm">
          <canvas ref={canvasRef} className="block" />
          <div ref={textLayerRef} className="textLayer" />
        </div>
      </div>
    </div>
  )
}
