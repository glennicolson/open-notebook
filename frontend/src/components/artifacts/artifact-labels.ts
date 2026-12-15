import type { ArtifactExportFormat, ArtifactOutputFormat, ArtifactStatus } from '@/lib/types/artifacts'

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
  docx: 'outputs.renderers.exportDocx',
  pdf: 'outputs.renderers.exportPdf',
  svg: 'outputs.renderers.exportSvg',
  png: 'outputs.renderers.exportPng',
  mp4: 'outputs.renderers.exportMp4',
  excalidraw: 'outputs.renderers.exportExcalidraw',
  original: 'outputs.renderers.exportOriginal',
}

export const ARTIFACT_FORMAT_KEYS: Record<ArtifactOutputFormat, string> = {
  markdown: 'artifacts.formatMarkdown',
  mermaid: 'artifacts.formatMermaid',
  json: 'artifacts.formatJson',
  html: 'outputs.renderers.formatHtml',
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
  infographic: 'outputs.renderers.rendererInfographic',
  comic: 'outputs.renderers.rendererComic',
  video: 'outputs.renderers.rendererVideo',
  site: 'outputs.renderers.rendererSite',
  diagram: 'outputs.renderers.rendererDiagram',
  analysis: 'outputs.renderers.rendererAnalysis',
  file_edit: 'outputs.renderers.rendererFileEdit',
}
