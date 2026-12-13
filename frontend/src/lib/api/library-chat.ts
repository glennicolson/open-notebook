import apiClient from './client'
import { getAuthToken } from '@/lib/auth-token'
import { ChatStreamError } from './chat'
import {
  CreateLibraryChatSessionRequest,
  LibraryChatSession,
  LibraryChatSessionWithMessages,
  SendLibraryChatMessageRequest,
  UpdateLibraryChatSessionRequest,
} from '@/lib/types/library-chat'

export const libraryChatApi = {
  listSessions: async () => {
    const response = await apiClient.get<LibraryChatSession[]>('/library-chat/sessions')
    return response.data
  },

  createSession: async (data: CreateLibraryChatSessionRequest) => {
    const response = await apiClient.post<LibraryChatSession>('/library-chat/sessions', data)
    return response.data
  },

  getSession: async (sessionId: string) => {
    const response = await apiClient.get<LibraryChatSessionWithMessages>(
      `/library-chat/sessions/${encodeURIComponent(sessionId)}`
    )
    return response.data
  },

  updateSession: async (sessionId: string, data: UpdateLibraryChatSessionRequest) => {
    const response = await apiClient.put<LibraryChatSession>(
      `/library-chat/sessions/${encodeURIComponent(sessionId)}`,
      data
    )
    return response.data
  },

  deleteSession: async (sessionId: string) => {
    await apiClient.delete(`/library-chat/sessions/${encodeURIComponent(sessionId)}`)
  },

  /**
   * Streams one turn. Same frames as the notebook chat stream, through the
   * dedicated route handler (the rewrite proxy would gzip the response to
   * completion). Unlike notebook chat no context is sent: the server retrieves
   * it from the session's scope for every message.
   */
  sendMessageStream: async (data: SendLibraryChatMessageRequest, signal?: AbortSignal) => {
    const token = getAuthToken()

    const response = await fetch('/api/library-chat/execute/stream', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(token && { Authorization: `Bearer ${token}` }),
      },
      body: JSON.stringify(data),
      signal,
    })

    if (!response.ok) {
      // Prefer the backend's reason over a status code. A 422 `detail` is a
      // list of objects, so only strings are used.
      let detail: string | undefined
      try {
        const body = await response.json()
        if (typeof body?.detail === 'string') detail = body.detail
        else if (typeof body?.message === 'string') detail = body.message
      } catch {
        detail = response.statusText || undefined
      }
      throw new ChatStreamError(response.status, detail)
    }

    if (!response.body) {
      throw new ChatStreamError(response.status)
    }

    return response.body
  },
}

export default libraryChatApi
