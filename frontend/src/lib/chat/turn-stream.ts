/**
 * Reading a chat turn's server-sent events (notebook and Library Chat).
 *
 * Event contract: `user_message` → `retrieval`? → (`thinking` | `token`)… →
 * `complete` | `error`. `retrieval` carries what the answer will rest on,
 * `thinking` the model's reasoning as it streams, `complete` the stored
 * answer and its metadata (ADR-031).
 */

import { ChatStreamError } from '@/lib/api/chat'
import { getAuthToken } from '@/lib/auth-token'
import apiClient from '@/lib/api/client'
import type { ChatTurnMeta } from '@/lib/types/chat-turn'

export interface TurnStreamHandlers {
  onAccepted?: () => void
  onRetrieval?: (meta: ChatTurnMeta) => void
  onThinking?: (text: string) => void
  onToken?: (text: string) => void
  onComplete?: (content: string | undefined, meta: ChatTurnMeta | undefined) => void
}

interface TurnEvent {
  type: string
  content?: string
  message?: string
  code?: string
  suffix_code?: string
  meta?: ChatTurnMeta
}

/** Read a turn stream to its end; an `error` event throws `ChatStreamError`. */
export async function readTurnStream(
  body: ReadableStream<Uint8Array>,
  handlers: TurnStreamHandlers
): Promise<void> {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const lines = buffer.split('\n')
    // Keep the last incomplete line for the next read.
    buffer = lines.pop() || ''
    for (const line of lines) {
      if (!line.startsWith('data: ')) continue
      const json = line.slice(6).trim()
      if (!json) continue
      let event: TurnEvent
      try {
        event = JSON.parse(json)
      } catch {
        console.error('Error parsing SSE data:', line)
        continue
      }
      switch (event.type) {
        case 'user_message':
          handlers.onAccepted?.()
          break
        case 'retrieval':
          if (event.meta) handlers.onRetrieval?.(event.meta)
          break
        case 'thinking':
          handlers.onThinking?.(event.content || '')
          break
        case 'token':
          handlers.onToken?.(event.content || '')
          break
        case 'complete':
          handlers.onComplete?.(event.content, event.meta)
          break
        case 'error':
          throw new ChatStreamError(0, event.message, event.code, event.suffix_code)
      }
    }
  }
}

/**
 * Follow an answer that is still being generated in the background: the
 * frames so far, then the rest. Ends at once when nothing is running.
 */
export async function openResumeStream(
  sessionId: string,
  signal?: AbortSignal
): Promise<ReadableStream<Uint8Array> | null> {
  const token = getAuthToken()
  const response = await fetch(
    `/api/chat/sessions/${encodeURIComponent(sessionId)}/stream`,
    {
      method: 'GET',
      headers: { ...(token && { Authorization: `Bearer ${token}` }) },
      signal,
    }
  )
  if (!response.ok || !response.body) return null
  return response.body
}

/**
 * Stop the answer being generated for a session (leaving the page does not:
 * answers finish in the background). The partial answer is kept.
 */
export async function stopTurn(sessionId: string): Promise<boolean> {
  try {
    const response = await apiClient.post<{ stopped: boolean }>(
      `/chat/sessions/${encodeURIComponent(sessionId)}/stop`
    )
    return Boolean(response.data?.stopped)
  } catch {
    return false
  }
}

/** Images and text of a pasted or dropped file list, as data URLs. */
export async function filesToDataUrls(files: File[]): Promise<string[]> {
  const images = files.filter(file => file.type.startsWith('image/'))
  return Promise.all(
    images.map(
      file =>
        new Promise<string>((resolve, reject) => {
          const reader = new FileReader()
          reader.onload = () => resolve(String(reader.result))
          reader.onerror = () => reject(reader.error)
          reader.readAsDataURL(file)
        })
    )
  )
}
