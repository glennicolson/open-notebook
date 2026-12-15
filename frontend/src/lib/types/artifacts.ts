export type ArtifactOutputFormat = 'markdown' | 'mermaid' | 'json' | 'html'
export type ArtifactStatus = 'queued' | 'running' | 'completed' | 'failed'
export type ArtifactExportFormat =
  | 'markdown'
  | 'html'
  | 'csv'
  | 'json'
  | 'pptx'
  | 'docx'
  | 'pdf'
  | 'svg'
  | 'png'
  | 'mp4'
  | 'excalidraw'
  | 'original'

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
  /** Choices made when generating (image size, video format, input file...). */
  options?: ArtifactOptions & { input_file?: { name?: string } }
  /** Files the output produced: images, a video, an edited document. */
  files?: ArtifactFile[]
  /** Facts about the output (video duration, page passages, notes). */
  meta?: Record<string, unknown>
  /** While generating: the step and how far it got. */
  progress?: { step?: string; done?: number; total?: number } | null
  /** Number of the current version (0 before the first completed run). */
  version?: number
  created: string
  updated: string
}

/** A file an output produced, served by GET /artifacts/{id}/files/{name}. */
export interface ArtifactFile {
  name: string
  media_type: string
  size: number
  /** svg, page, pdf, panel, illustration, video, poster, scene, chart, output, input */
  role: string
}

export interface ArtifactOptions {
  image_model_id?: string
  image_size?: '1024x1024' | '1536x1024' | '1024x1536'
  image_quality?: 'auto' | 'low' | 'medium' | 'high'
  /** Infographics: add a generated illustration when an image model is set. */
  illustrate?: boolean
  /** Video overviews: explainer (3-6 min, landscape) or short (<1 min, vertical). */
  format?: 'explainer' | 'short'
  tts_model_id?: string
  voice?: string
  /** Data analysis and file edits: the source whose file to use. */
  input_source_id?: string
}

export interface ArtifactVersion {
  number: number
  title: string
  current: boolean
  instructions?: string | null
  revision_instruction?: string | null
  restored_from?: number | null
  model_id?: string | null
  /** Only when asked for (include_content or a single version). */
  content?: string | null
  files: ArtifactFile[]
  meta: Record<string, unknown>
  created: string
}

export interface OutputSettings {
  sandbox_enabled: boolean
  image_size: string
  image_quality: string
}

export interface OutputCapabilities {
  image_model: boolean
  tts_model: boolean
  sandbox_enabled: boolean
  video_renderer: boolean
}

export interface SandboxStatus {
  enabled: boolean
  docker_available: boolean
  image: string
  image_ready: boolean
  build_status?: 'queued' | 'running' | 'completed' | 'failed' | null
  build_message?: string | null
}

export interface GenerateFromUploadRequest {
  notebook_id: string
  type_id: string
  instructions: string
  file: File
  title?: string
  model_id?: string
}

export interface GenerateArtifactRequest {
  notebook_id: string
  type_id: string
  source_ids?: string[]
  title?: string
  instructions?: string
  model_id?: string
  options?: ArtifactOptions
}

/** A passage reference carried by generated items (cards, questions, events). */
export interface PassageRef {
  source_id?: string
  quote?: string
  char_start?: number
  char_end?: number
}
