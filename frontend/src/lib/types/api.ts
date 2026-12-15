// Notebook and note types are derived from the API schema (see
// src/lib/api/schema.ts). The rest of this file is still written by hand.
import type { ApiRequest, ApiResponse } from '@/lib/api/schema'
import type { ChatTurnMeta, ChatTurnOptions } from './chat-turn'

export type NotebookResponse = ApiResponse<'NotebookResponse'>

export type NoteResponse = ApiResponse<'NoteResponse'>

export interface SourceListResponse {
  id: string
  title: string | null
  topics?: string[]                  // Make optional to match Python API
  asset: {
    file_path?: string
    url?: string
  } | null
  embedded: boolean
  embedded_chunks: number            // ADD: From Python API
  insights_count: number
  created: string
  updated: string
  file_available?: boolean
  // ADD: Async processing fields from Python API
  command_id?: string
  status?: string
  processing_info?: Record<string, unknown>
}

export interface SourceDetailResponse extends SourceListResponse {
  full_text: string
  notebooks?: string[]  // List of notebook IDs this source is linked to
}

export type SourceResponse = SourceDetailResponse

export interface SourceStatusResponse {
  status?: string
  message: string
  processing_info?: Record<string, unknown>
  command_id?: string
}

export interface SettingsResponse {
  default_content_processing_engine_doc?: string
  default_content_processing_engine_url?: string
  default_embedding_option?: string
  auto_delete_files?: string
  docling_ocr?: boolean
  docling_formulas?: boolean
  docling_vision?: boolean
  docling_vision_url?: string | null
  docling_vision_model?: string | null
  docling_vision_prompt?: string | null
  youtube_preferred_languages?: string[]
}

export interface Capabilities {
  docling_available: boolean
  crawl4ai_available: boolean
  crawl4ai_remote_configured: boolean
}

export type CreateNotebookRequest = ApiRequest<'NotebookCreate'>

export type UpdateNotebookRequest = ApiRequest<'NotebookUpdate'>

export type NotebookDeletePreview = ApiResponse<'NotebookDeletePreview'>

export type NotebookDeleteResponse = ApiResponse<'NotebookDeleteResponse'>

export type CreateNoteRequest = ApiRequest<'NoteCreate'>

export interface CreateSourceRequest {
  // Backward compatibility: support old single notebook_id
  notebook_id?: string
  // New multi-notebook support
  notebooks?: string[]
  // Required fields
  type: 'link' | 'upload' | 'text'
  url?: string
  file_path?: string
  content?: string
  title?: string
  transformations?: string[]
  embed?: boolean
  delete_source?: boolean
  // New async processing support
  async_processing?: boolean
}

export interface DuplicateSourceInfo {
  id: string
  title?: string | null
  filename?: string | null
  url?: string | null
  created?: string | null
  updated?: string | null
  excerpt?: string | null
  match_reason: string
}

export interface DuplicateCheckRequest {
  type: 'link' | 'upload' | 'text'
  url?: string
  title?: string
  content?: string
  filename?: string
 }
export type UpdateNoteRequest = ApiRequest<'NoteUpdate'>

export interface UpdateSourceRequest {
  title?: string
  type?: 'link' | 'upload' | 'text'
  url?: string
  content?: string
}

export interface APIError {
  detail: string
}

// Source Chat Types
// Base session interface with common fields
export interface BaseChatSession {
  id: string
  title: string
  created: string
  updated: string
  message_count?: number
  model_override?: string | null
}

export interface SourceChatSession extends BaseChatSession {
  source_id: string
  model_override?: string
}

export interface SourceChatMessage {
  id: string
  type: 'human' | 'ai'
  content: string
  timestamp?: string
  /** Answers: thinking and the answer settings used (ADR-031). */
  meta?: ChatTurnMeta | null
}

export interface SourceChatContextIndicator {
  sources: string[]
  insights: string[]
  notes: string[]
}

export interface SourceChatSessionWithMessages extends SourceChatSession {
  messages: SourceChatMessage[]
  context_indicators?: SourceChatContextIndicator
}

export interface CreateSourceChatSessionRequest {
  source_id: string
  title?: string
  model_override?: string
}

export interface UpdateSourceChatSessionRequest {
  title?: string
  model_override?: string
}

export interface SendMessageRequest {
  message: string
  model_override?: string
  /** Answer length, style and documents-only mode for this message. */
  options?: Pick<ChatTurnOptions, 'response_length' | 'response_style' | 'documents_only'>
}

export interface SourceChatStreamEvent {
  type: 'user_message' | 'ai_message' | 'context_indicators' | 'complete' | 'error'
  content?: string
  data?: unknown
  message?: string
  timestamp?: string
}

// Notebook Chat Types
export interface NotebookChatSession extends BaseChatSession {
  notebook_id: string
}

export interface NotebookChatMessage {
  id: string
  type: 'human' | 'ai'
  content: string
  timestamp?: string
  meta?: ChatTurnMeta | null
}

export interface NotebookChatSessionWithMessages extends NotebookChatSession {
  messages: NotebookChatMessage[]
  /** An answer is still being generated in the background. */
  generating?: boolean
}

export interface CreateNotebookChatSessionRequest {
  notebook_id: string
  title?: string
  model_override?: string
}

export interface UpdateNotebookChatSessionRequest {
  title?: string
  model_override?: string | null
}

export interface SendNotebookChatMessageRequest {
  session_id: string
  message: string
  context: {
    sources: Array<Record<string, unknown>>
    notes: Array<Record<string, unknown>>
  }
  model_override?: string
  options?: ChatTurnOptions
  replace_last_turn?: boolean
}

export interface BuildContextRequest {
  notebook_id: string
  context_config: {
    sources: Record<string, string>
    notes: Record<string, string>
  }
}

export interface BuildContextResponse {
  context: {
    sources: Array<Record<string, unknown>>
    notes: Array<Record<string, unknown>>
  }
  token_count: number
  char_count: number
}

export interface RecentlyViewedResponse {
  type: 'notebook' | 'source'
  id: string
  title: string
  last_viewed_at: string
}
