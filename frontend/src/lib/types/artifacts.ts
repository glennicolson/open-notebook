export type ArtifactOutputFormat = 'markdown' | 'mermaid' | 'json'
export type ArtifactStatus = 'queued' | 'running' | 'completed' | 'failed'
export type ArtifactExportFormat = 'markdown' | 'html' | 'csv' | 'json' | 'pptx'

/** A declarative, user-editable definition of a kind of output. */
export interface ArtifactType {
  id: string
  name: string
  title: string
  description: string
  prompt: string
  output_format: ArtifactOutputFormat
  /** Id of the frontend renderer that draws this type's output. */
  renderer: string
  json_schema?: Record<string, unknown> | null
  builtin: boolean
  model_id?: string | null
  created: string
  updated: string
}

export interface ArtifactTypeInput {
  name: string
  title: string
  description: string
  prompt: string
  output_format: ArtifactOutputFormat
  renderer: string
  json_schema?: Record<string, unknown> | null
  model_id?: string | null
}

export interface ArtifactFormats {
  output_formats: ArtifactOutputFormat[]
  renderers: Record<ArtifactOutputFormat, string[]>
}

/** One generated output of a type, attached to a notebook. */
export interface Artifact {
  id: string
  notebook_id: string
  type_id?: string | null
  type_name: string
  type_title: string
  title: string
  status: ArtifactStatus
  output_format: ArtifactOutputFormat
  renderer: string
  /** Markdown or Mermaid text, or the JSON document as text. Absent in lists. */
  content?: string | null
  /** The parsed JSON document, for JSON artifacts. Absent in lists. */
  data?: Record<string, unknown> | null
  source_ids: string[]
  instructions?: string | null
  model_id?: string | null
  error_message?: string | null
  command_id?: string | null
  export_formats: ArtifactExportFormat[]
  created: string
  updated: string
}

export interface GenerateArtifactRequest {
  notebook_id: string
  type_id: string
  source_ids?: string[]
  title?: string
  instructions?: string
  model_id?: string
}

/** A passage reference carried by generated items (cards, questions, events). */
export interface PassageRef {
  source_id?: string
  quote?: string
  char_start?: number
  char_end?: number
}
