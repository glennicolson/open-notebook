import type { ArtifactExportFormat, ArtifactStatus } from '@/lib/types/artifacts'

// Literal keys: the unused-key test looks for each one in the source.
export const ARTIFACT_STATUS_KEYS: Record<ArtifactStatus, string> = {
  queued: 'artifacts.statusQueued',
  running: 'artifacts.statusRunning',
  completed: 'artifacts.statusCompleted',
  failed: 'artifacts.statusFailed',
}

export const ARTIFACT_EXPORT_KEYS: Record<ArtifactExportFormat, string> = {
  markdown: 'artifacts.exportMarkdown',
  html: 'artifacts.exportHtml',
  csv: 'artifacts.exportCsv',
  json: 'artifacts.exportJson',
  pptx: 'artifacts.exportPptx',
}

export const ARTIFACT_FORMAT_KEYS: Record<string, string> = {
  markdown: 'artifacts.formatMarkdown',
  mermaid: 'artifacts.formatMermaid',
  json: 'artifacts.formatJson',
}

export const ARTIFACT_RENDERER_KEYS: Record<string, string> = {
  markdown: 'artifacts.rendererMarkdown',
  mermaid: 'artifacts.rendererMermaid',
  json: 'artifacts.rendererJson',
  timeline: 'artifacts.rendererTimeline',
  slides: 'artifacts.rendererSlides',
  table: 'artifacts.rendererTable',
  flashcards: 'artifacts.rendererFlashcards',
  quiz: 'artifacts.rendererQuiz',
}
