'use client'

import { useCallback, useMemo } from 'react'
import { useRouter, useSearchParams, usePathname } from 'next/navigation'

export type ModalType = 'source' | 'note' | 'insight'

/** A character range of the opened record's text to highlight and scroll to. */
export interface ModalHighlight {
  start: number
  end: number
}

const HIGHLIGHT_PARAM = 'hl'

function parseHighlight(value: string | null | undefined): ModalHighlight | null {
  const match = value ? /^(\d+)-(\d+)$/.exec(value) : null
  if (!match) return null
  const start = Number(match[1])
  const end = Number(match[2])
  return end > start ? { start, end } : null
}

export function useModalManager() {
  const router = useRouter()
  const searchParams = useSearchParams()
  const pathname = usePathname()

  // Read current modal state from URL params
  const modalType = searchParams?.get('modal') as ModalType | null
  const modalId = searchParams?.get('id')
  const highlightParam = searchParams?.get(HIGHLIGHT_PARAM)
  // Parsed from the string so the object is stable while the URL is.
  const modalHighlight = useMemo(() => parseHighlight(highlightParam), [highlightParam])

  /**
   * Open a modal by updating URL params without navigation
   * @param type - Type of modal to open (source, note, insight)
   * @param id - ID of the content to display
   * @param highlight - Optional passage to highlight (code-point offsets into
   *   the record's text), used by verified citations
   */
  // Memoized so consumers can safely use it as a dependency (e.g. useCallback /
  // React.memo props) without re-creating handlers on every render.
  const openModal = useCallback((type: ModalType, id: string, highlight?: ModalHighlight) => {
    const params = new URLSearchParams(searchParams?.toString() || '')
    params.set('modal', type)
    params.set('id', id)
    if (highlight && highlight.end > highlight.start) {
      params.set(HIGHLIGHT_PARAM, `${highlight.start}-${highlight.end}`)
    } else {
      params.delete(HIGHLIGHT_PARAM)
    }
    // Use scroll: false to prevent page from scrolling when modal state changes
    router.push(`${pathname}?${params.toString()}`, { scroll: false })
  }, [router, searchParams, pathname])

  /**
   * Close the currently open modal by removing modal params from URL
   */
  const closeModal = useCallback(() => {
    const params = new URLSearchParams(searchParams?.toString() || '')
    params.delete('modal')
    params.delete('id')
    params.delete(HIGHLIGHT_PARAM)
    router.push(`${pathname}?${params.toString()}`, { scroll: false })
  }, [router, searchParams, pathname])

  return {
    modalType,
    modalId,
    modalHighlight,
    openModal,
    closeModal,
    isOpen: !!modalType && !!modalId
  }
}
