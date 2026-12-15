/**
 * What a chat answer rests on, stored with it and shown beside it (ADR-031).
 * Mirrors `additional_kwargs["on_meta"]` in open_notebook/graphs/chat.py.
 */

export type PassageOrigin = 'vector' | 'text' | 'hybrid' | 'graph' | 'web' | 'full'

export interface ChatPassage {
  ref_id: string
  chunk_id?: string | null
  title: string
  content: string
  /** Relevance 0..1; null when the item was sent whole (no ranking). */
  score: number | null
  origin: PassageOrigin
  chunk_order?: number | null
  start?: number | null
  end?: number | null
  /** Seconds into the recording, for audio/video sources. */
  timestamp?: number | null
  /** Who was speaking at `timestamp`, when the transcript labels speakers. */
  speaker?: string | null
  url?: string | null
  vector_score?: number | null
  text_score?: number | null
  rerank_score?: number | null
  fused_score?: number | null
}

export interface RetrievalStepInfo {
  kind: string
  detail: string
}

export interface ChatRetrievalMeta {
  mode: string
  steps: RetrievalStepInfo[]
  low_relevance: boolean
  threshold?: string
  top_k?: number
}

export interface ChatRouteMeta {
  model_id: string
  model_name?: string
  provider?: string
  tier: 'fast' | 'strong' | string
  reason?: string
  classifier?: string
}

export interface ChatWebResult {
  ref_id: string
  title: string
  url: string
  snippet?: string
}

export interface ChatTurnMeta {
  passages?: ChatPassage[]
  retrieval?: ChatRetrievalMeta
  thinking?: string
  route?: ChatRouteMeta
  web?: ChatWebResult[]
  memories?: string[]
  notices?: string[]
  response?: { length?: string; style?: string; documents_only?: boolean }
  /** Questions: images sent with the message. */
  images?: Array<{ data_url: string }> | number
}

export type ResponseLength = 'short' | 'normal' | 'long'
export type ResponseStyle = 'plain' | 'academic' | 'eli5' | 'bullets'

/** Per-message options from the composer. */
export interface ChatTurnOptions {
  response_length?: ResponseLength
  response_style?: ResponseStyle
  web_search?: boolean
  /** Answer only from the documents; unset follows the chat settings (source chat). */
  documents_only?: boolean
  /** Image data URLs (PNG, JPEG, WebP, GIF), at most 4. */
  images?: string[]
}

/** What `sendMessage` accepts besides the text. */
export interface SendTurnExtras {
  options?: ChatTurnOptions
  /** Regenerate, or edit and resend: replace the last question and its answer. */
  replaceLastTurn?: boolean
}
