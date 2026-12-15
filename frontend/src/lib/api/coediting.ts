// Co-editing of notes and notebook presence (ADR-043).
import apiClient from './client'
import { getAuthToken } from '@/lib/auth-token'

const enc = encodeURIComponent

export interface CollabPushBody {
  connection_id: string
  update?: string
  awareness?: string
}

export interface NoteEditorInfo {
  user_id: string | null
  name: string
}

export interface NotebookViewer {
  user_id: string | null
  name: string
  viewing: string[]
  tabs: number
  is_you: boolean
}

/** A failed request, with the HTTP status (0: no answer at all). */
export class CollabRequestError extends Error {
  constructor(public status: number, message?: string) {
    super(message ?? `Request failed (${status})`)
    this.name = 'CollabRequestError'
  }
}

function statusOf(error: unknown): number {
  const status = (error as { response?: { status?: number } })?.response?.status
  return typeof status === 'number' ? status : 0
}

export const coeditingApi = {
  /** The session's event stream (through the Next.js route handler). */
  openStream: async (noteId: string, signal: AbortSignal) => {
    const token = getAuthToken()
    let response: Response
    try {
      response = await fetch(`/api/notes/${enc(noteId)}/collab/stream`, {
        headers: {
          Accept: 'text/event-stream',
          ...(token && { Authorization: `Bearer ${token}` }),
        },
        cache: 'no-store',
        signal,
      })
    } catch (error) {
      throw new CollabRequestError(0, (error as Error)?.message)
    }
    if (!response.ok || !response.body) {
      throw new CollabRequestError(response.status)
    }
    return response.body
  },
  push: async (noteId: string, body: CollabPushBody) => {
    try {
      await apiClient.post(`/notes/${enc(noteId)}/collab/push`, body)
    } catch (error) {
      throw new CollabRequestError(statusOf(error))
    }
  },
  leave: async (noteId: string, connectionId: string) => {
    try {
      await apiClient.post(`/notes/${enc(noteId)}/collab/leave`, {
        connection_id: connectionId,
      })
    } catch {
      // Closing the stream ends the session on the server anyway.
    }
  },
  editors: async (noteId: string) =>
    (await apiClient.get<NoteEditorInfo[]>(`/notes/${enc(noteId)}/collab/editors`)).data,
  heartbeat: async (notebookId: string, clientId: string, viewing?: string | null) =>
    (
      await apiClient.post<NotebookViewer[]>(`/notebooks/${enc(notebookId)}/presence`, {
        client_id: clientId,
        ...(viewing ? { viewing } : {}),
      })
    ).data,
  leavePresence: async (notebookId: string, clientId: string) => {
    try {
      await apiClient.post(`/notebooks/${enc(notebookId)}/presence/leave`, {
        client_id: clientId,
      })
    } catch {
      // The server forgets a silent tab within a minute anyway.
    }
  },
}
