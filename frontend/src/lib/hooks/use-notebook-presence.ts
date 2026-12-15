'use client'

// Who has a notebook open right now (ADR-043): a heartbeat every
// HEARTBEAT_MS while the page is open; the answer lists everyone viewing.
import { useEffect, useState } from 'react'
import { coeditingApi, type NotebookViewer } from '@/lib/api/coediting'

export const HEARTBEAT_MS = 15_000

let tabId: string | null = null

/** One id per browser tab, for as long as the page lives. */
export function presenceTabId(): string {
  if (!tabId) {
    tabId =
      typeof crypto !== 'undefined' && 'randomUUID' in crypto
        ? crypto.randomUUID()
        : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`
  }
  return tabId
}

export function useNotebookPresence(
  notebookId: string | null | undefined,
  viewing?: string | null
): NotebookViewer[] {
  const [viewers, setViewers] = useState<NotebookViewer[]>([])

  useEffect(() => {
    if (!notebookId) return
    let stopped = false
    const clientId = presenceTabId()
    const beat = async () => {
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return
      try {
        const list = await coeditingApi.heartbeat(notebookId, clientId, viewing)
        if (!stopped) setViewers(list)
      } catch {
        // Presence is a nicety: a failed beat is retried on the next tick.
      }
    }
    void beat()
    const timer = setInterval(beat, HEARTBEAT_MS)
    const onVisible = () => {
      if (document.visibilityState === 'visible') void beat()
    }
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      stopped = true
      clearInterval(timer)
      document.removeEventListener('visibilitychange', onVisible)
      void coeditingApi.leavePresence(notebookId, clientId)
    }
  }, [notebookId, viewing])

  return viewers
}
