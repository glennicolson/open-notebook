// Library chat: one conversation across several notebooks
// (see api/routers/library_chat.py)

import type { ChatTurnMeta, ChatTurnOptions } from './chat-turn'

export type LibraryScopeKind = 'library' | 'notebooks' | 'tag' | 'collection'

export interface LibraryScope {
  kind: LibraryScopeKind
  notebook_ids: string[]
  tag: string | null
  collection_id: string | null
}

export interface LibraryChatSession {
  id: string
  title: string
  scope: LibraryScope
  created: string
  updated: string
  model_override?: string | null
}

export interface LibraryChatMessage {
  id: string
  type: 'human' | 'ai'
  content: string
  timestamp?: string
  meta?: ChatTurnMeta | null
}

export interface LibraryChatSessionWithMessages extends LibraryChatSession {
  messages: LibraryChatMessage[]
  /** Notebooks the scope resolves to; null means the whole library. */
  notebook_ids: string[] | null
  /** An answer is still being generated in the background. */
  generating?: boolean
}

export interface CreateLibraryChatSessionRequest {
  title?: string
  scope: LibraryScope
  model_override?: string
}

export interface UpdateLibraryChatSessionRequest {
  title?: string
  scope?: LibraryScope
  model_override?: string | null
}

export interface SendLibraryChatMessageRequest {
  session_id: string
  message: string
  model_override?: string
  options?: ChatTurnOptions
  replace_last_turn?: boolean
}

export const WHOLE_LIBRARY_SCOPE: LibraryScope = {
  kind: 'library',
  notebook_ids: [],
  tag: null,
  collection_id: null,
}
