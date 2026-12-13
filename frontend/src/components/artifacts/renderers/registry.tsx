'use client'

import type { ComponentType } from 'react'
import Link from 'next/link'
import { GraduationCap } from 'lucide-react'

import { PassageLink } from '@/components/artifacts/PassageLink'
import { Button } from '@/components/ui/button'
import { MarkdownRenderer } from '@/components/ui/markdown-renderer'
import { useTranslation } from '@/lib/hooks/use-translation'
import { QuizRenderer } from './QuizRenderer'
import { SlidesRenderer } from './SlidesRenderer'
import type { ArtifactRendererProps } from './types'
import { asArray, asString } from './types'

function MarkdownArtifact({ artifact }: ArtifactRendererProps) {
  return <MarkdownRenderer>{artifact.content ?? ''}</MarkdownRenderer>
}

// The markdown renderer already draws fenced mermaid blocks, with the same
// sandboxing and the show-code fallback when a diagram does not parse.
function MermaidArtifact({ artifact }: ArtifactRendererProps) {
  return <MarkdownRenderer>{`\`\`\`mermaid\n${artifact.content ?? ''}\n\`\`\``}</MarkdownRenderer>
}

function JsonArtifact({ artifact }: ArtifactRendererProps) {
  const text = artifact.data ? JSON.stringify(artifact.data, null, 2) : (artifact.content ?? '')
  return <MarkdownRenderer>{`\`\`\`json\n${text}\n\`\`\``}</MarkdownRenderer>
}

function TimelineArtifact({ artifact }: ArtifactRendererProps) {
  const events = asArray(artifact.data?.events)
  return (
    <ol className="relative ml-2 space-y-5 border-l border-border pl-6">
      {events.map((event, index) => (
        <li key={index} className="relative">
          <span className="absolute -left-[29px] top-1.5 size-2.5 rounded-full bg-teal" aria-hidden="true" />
          <p className="font-mono text-xs text-muted-foreground">{asString(event.date)}</p>
          <p className="text-sm font-semibold">{asString(event.title)}</p>
          {asString(event.description) && <p className="mt-1 text-sm text-muted-foreground">{asString(event.description)}</p>}
          <PassageLink passage={event} className="mt-1" />
        </li>
      ))}
    </ol>
  )
}

function TableArtifact({ artifact }: ArtifactRendererProps) {
  const columns = asArray<unknown>(artifact.data?.columns).map(column => asString(column))
  const rows = asArray<unknown>(artifact.data?.rows).map(row => asArray<unknown>(row).map(cell => asString(cell)))
  return (
    <div className="overflow-x-auto">
      <table className="min-w-full border-collapse border border-border text-sm">
        <thead className="bg-muted">
          <tr>
            {columns.map((column, index) => (
              <th key={index} scope="col" className="border border-border px-3 py-2 text-left font-semibold">
                {column}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={index} className="border-b border-border">
              {row.map((cell, position) =>
                position === 0 ? (
                  <th key={position} scope="row" className="border border-border px-3 py-2 text-left font-medium">
                    {cell}
                  </th>
                ) : (
                  <td key={position} className="border border-border px-3 py-2 align-top">
                    {cell}
                  </td>
                )
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function FlashcardsArtifact({ artifact }: ArtifactRendererProps) {
  const { t } = useTranslation()
  const cards = asArray(artifact.data?.cards)
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-muted px-4 py-3">
        <p className="text-sm text-muted-foreground">{t('study.cardsInDeckHint')}</p>
        <Button asChild size="sm">
          <Link href={`/study?notebook=${encodeURIComponent(artifact.notebook_id)}`}>
            <GraduationCap className="mr-2 size-4" />
            {t('study.studyNow')}
          </Link>
        </Button>
      </div>
      <ul className="grid gap-3 sm:grid-cols-2">
        {cards.map((card, index) => (
          <li key={index} className="rounded-lg border border-border px-4 py-3">
            <p className="text-sm font-medium">{asString(card.front)}</p>
            <p className="mt-2 border-t border-border pt-2 text-sm text-muted-foreground">{asString(card.back)}</p>
            <PassageLink passage={card} className="mt-2" />
          </li>
        ))}
      </ul>
    </div>
  )
}

/**
 * Renderer id -> component. An artifact type names its renderer by id; adding
 * a renderer is one entry here plus its id in `RENDERERS_BY_FORMAT` on the API
 * (see docs/7-DEVELOPMENT/change-playbooks.md).
 */
export const ARTIFACT_RENDERERS: Record<string, ComponentType<ArtifactRendererProps>> = {
  markdown: MarkdownArtifact,
  mermaid: MermaidArtifact,
  json: JsonArtifact,
  timeline: TimelineArtifact,
  slides: SlidesRenderer,
  table: TableArtifact,
  flashcards: FlashcardsArtifact,
  quiz: QuizRenderer,
}

/** Draws an artifact with its type's renderer; unknown ids fall back by output format. */
export function ArtifactView({ artifact }: ArtifactRendererProps) {
  const Renderer =
    ARTIFACT_RENDERERS[artifact.renderer] ?? ARTIFACT_RENDERERS[artifact.output_format] ?? JsonArtifact
  return <Renderer artifact={artifact} />
}
