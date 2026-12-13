// Portable notebooks (see api/routers/portability.py)

export interface NotebookImportResponse {
  notebook_id: string
  notebook_name: string
  kind: 'bundle' | 'files'
  sources: number
  notes: number
  insights: number
  chat_sessions: number
  files: number
  queued_for_embedding: number
  queued_for_processing: number
  skipped: string[]
  warnings: string[]
}
