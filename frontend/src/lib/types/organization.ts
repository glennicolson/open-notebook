// Tags, collections and notebook merge (see api/routers/organization.py)

export interface Tag {
  id: string
  name: string
  color: string | null
  notebook_count: number
  source_count: number
  note_count: number
}

export type TaggableType = 'notebook' | 'source' | 'note'

/** Item id -> tag names. */
export type TagAssignments = Record<string, string[]>

export interface Collection {
  id: string
  name: string
  description: string | null
  notebook_ids: string[]
}

export interface CollectionInput {
  name?: string
  description?: string
  notebook_ids?: string[]
}

export interface MergeNotebookRequest {
  source_notebook_id: string
  delete_source_notebook: boolean
}

export interface MergeNotebookResponse {
  notebook_id: string
  merged_notebook_id: string
  sources_moved: number
  sources_already_present: number
  notes_moved: number
  chat_sessions_moved: number
  merged_notebook_deleted: boolean
}
