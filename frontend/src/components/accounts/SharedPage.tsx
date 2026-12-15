'use client'

import type { ComponentProps } from 'react'
import { isAxiosError } from 'axios'
import { ExternalLink, FileText, Link2Off } from 'lucide-react'
import { ArtifactView } from '@/components/artifacts/renderers/registry'
import { asArray, asString } from '@/components/artifacts/renderers/types'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { MarkdownRenderer } from '@/components/ui/markdown-renderer'
import { useSharedView } from '@/lib/hooks/use-sharing'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { Artifact, ArtifactOutputFormat } from '@/lib/types/artifacts'
import type { SharedView } from '@/lib/types/shared'

const LINK_REL = 'noopener noreferrer nofollow'

/** Links someone else wrote: a new tab, no Referer, no ranking credit. */
function SafeLink({ href, children }: ComponentProps<'a'>) {
  return (
    <a href={href} target="_blank" rel={LINK_REL} className="underline underline-offset-2">
      {children}
    </a>
  )
}
const SAFE_COMPONENTS = { a: SafeLink }

// Citations name records of the app, e.g. `[source:abc, note:def]`. Readers of
// a shared page can't open them, so the ids are noise (and not theirs to see).
const CITATIONS = /\s*\[+(?:\s*\**(?:source_insight|source|note):[\w:-]+\**\s*,?)+\s*\]+/g
const withoutCitations = (text: string) => text.replace(CITATIONS, '')

function Markdown({ children }: { children: string }) {
  return <MarkdownRenderer components={SAFE_COMPONENTS}>{withoutCitations(children)}</MarkdownRenderer>
}

/** Artifact data for the public: no citations, and no links to passages. */
function publicData(value: unknown): unknown {
  if (typeof value === 'string') return withoutCitations(value)
  if (Array.isArray(value)) return value.map(publicData)
  if (value && typeof value === 'object') {
    return Object.fromEntries(
      Object.entries(value)
        .filter(([key]) => key !== 'source_id')
        .map(([key, entry]) => [key, publicData(entry)])
    )
  }
  return value
}

function parseData(content: unknown): Record<string, unknown> | null {
  let value = content
  if (typeof value === 'string') {
    try {
      value = JSON.parse(value)
    } catch {
      return null
    }
  }
  return value && typeof value === 'object' && !Array.isArray(value)
    ? (publicData(value) as Record<string, unknown>)
    : null
}

// Renderers that need nothing but the artifact's content. The others load its
// files or grade answers, which takes an account.
const PUBLIC_RENDERERS = new Set(['markdown', 'mermaid', 'timeline', 'slides', 'table', 'flashcards'])

/** One artifact, as far as it can be shown without an account. */
function SharedArtifact({ item, notebookName }: { item: SharedView['artifacts'][number]; notebookName: string }) {
  const { t } = useTranslation()
  const artifact = asArtifact(item, notebookName)
  if (artifact.renderer === 'quiz' && artifact.data) {
    const questions = asArray(artifact.data.questions)
    return (
      <ol className="list-decimal space-y-4 pl-5 text-sm">
        {questions.map((question, index) => (
          <li key={index}>
            <p className="font-medium">{asString(question.question)}</p>
            <ul className="mt-1 list-disc space-y-0.5 pl-5 text-muted-foreground">
              {asArray<unknown>(question.options).map((option, n) => (
                <li key={n}>{asString(option)}</li>
              ))}
            </ul>
          </li>
        ))}
      </ol>
    )
  }
  if (!PUBLIC_RENDERERS.has(artifact.renderer) || (artifact.output_format === 'json' && !artifact.data)) {
    return <p className="text-sm text-muted-foreground">{t('accounts.sharedNotShown')}</p>
  }
  return <ArtifactView artifact={artifact} />
}

/** A shared artifact drawn with the app's own (display-only) renderers. */
function asArtifact(item: SharedView['artifacts'][number], notebookName: string): Artifact {
  const format = (item.format ?? 'markdown') as ArtifactOutputFormat
  const data = format === 'json' ? parseData(item.content) : null
  return {
    id: item.id,
    notebook_id: '',
    type_name: item.type_name ?? '',
    type_title: item.type_name ?? '',
    title: item.title ?? notebookName,
    status: 'completed',
    output_format: format,
    renderer: item.renderer ?? format,
    content: !data && typeof item.content === 'string' ? withoutCitations(item.content) : null,
    data,
    source_ids: [],
    export_formats: [],
    created: item.created ?? '',
    updated: item.created ?? '',
  }
}

function NotFound({ tooMany }: { tooMany: boolean }) {
  const { t } = useTranslation()
  return (
    <div className="flex min-h-screen items-center justify-center bg-background p-4">
      <Card className="w-full max-w-md text-center">
        <CardHeader>
          <Link2Off className="mx-auto h-8 w-8 text-muted-foreground" />
          <CardTitle>{tooMany ? t('accounts.sharedBusyTitle') : t('accounts.sharedMissingTitle')}</CardTitle>
          <CardDescription>{tooMany ? t('accounts.sharedBusyDesc') : t('accounts.sharedMissingDesc')}</CardDescription>
        </CardHeader>
      </Card>
    </div>
  )
}

/** The public, read-only page behind a share link. Needs no account. */
export function SharedPage({ token }: { token: string }) {
  const { t, language } = useTranslation()
  const { data, isLoading, error } = useSharedView(token)

  if (isLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background">
        <LoadingSpinner />
      </div>
    )
  }
  if (error || !data) {
    return <NotFound tooMany={isAxiosError(error) && error.response?.status === 429} />
  }

  return (
    <div className="min-h-screen bg-background">
      <main className="mx-auto max-w-3xl space-y-6 p-6">
        <header className="space-y-2 border-b pb-4">
          <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            <Badge variant="secondary">{t('accounts.sharedReadOnly')}</Badge>
            {data.expires_at && (
              <span>{t('accounts.sharedExpires', { date: new Date(data.expires_at).toLocaleDateString(language) })}</span>
            )}
          </div>
          <h1 className="font-display text-2xl font-bold tracking-tight">{data.label || data.notebook_name}</h1>
          {data.label && <p className="text-sm text-muted-foreground">{data.notebook_name}</p>}
          {data.notebook_description && <p className="text-sm text-muted-foreground">{data.notebook_description}</p>}
        </header>

        {data.kind === 'chat' && (
          <section className="space-y-3" aria-label={t('accounts.linkChat')}>
            {data.chat_title && <h2 className="text-lg font-semibold">{data.chat_title}</h2>}
            {data.messages.map((message, index) => (
              <div
                key={index}
                className={
                  message.role === 'human'
                    ? 'ml-auto max-w-[85%] rounded-lg bg-muted px-4 py-2 text-sm'
                    : 'max-w-[95%] rounded-lg border px-4 py-2 text-sm'
                }
              >
                <div className="mb-1 text-xs text-muted-foreground">
                  {message.role === 'human' ? t('accounts.sharedQuestion') : t('accounts.sharedAnswer')}
                </div>
                <Markdown>{message.content}</Markdown>
              </div>
            ))}
          </section>
        )}

        {data.artifacts.map((item) => (
          <Card key={item.id}>
            <CardHeader>
              <CardTitle>{item.title}</CardTitle>
              {item.type_name && <CardDescription>{item.type_name}</CardDescription>}
            </CardHeader>
            <CardContent>
              <SharedArtifact item={item} notebookName={data.notebook_name} />
            </CardContent>
          </Card>
        ))}

        {data.notes.length > 0 && (
          <section className="space-y-3">
            <h2 className="text-lg font-semibold">{t('accounts.sharedNotes')}</h2>
            {data.notes.map((note) => (
              <Card key={note.id}>
                <CardHeader>
                  <CardTitle className="text-base">{note.title || t('accounts.untitled')}</CardTitle>
                </CardHeader>
                <CardContent className="prose-sm max-w-none">
                  <Markdown>{note.content ?? ''}</Markdown>
                </CardContent>
              </Card>
            ))}
          </section>
        )}

        {data.sources.length > 0 && (
          <section className="space-y-2">
            <h2 className="text-lg font-semibold">{t('accounts.sharedSources')}</h2>
            <ul className="space-y-1 text-sm">
              {data.sources.map((source) => (
                <li key={source.id} className="flex items-center gap-2">
                  <FileText className="h-4 w-4 shrink-0 text-muted-foreground" />
                  {source.url && /^https?:\/\//i.test(source.url) ? (
                    <a href={source.url} target="_blank" rel={LINK_REL} className="truncate underline underline-offset-2">
                      {source.title || source.url}
                      <ExternalLink className="ml-1 inline h-3 w-3" />
                    </a>
                  ) : (
                    <span className="truncate">{source.title || t('accounts.untitled')}</span>
                  )}
                </li>
              ))}
            </ul>
          </section>
        )}

        <footer className="border-t pt-4 text-center text-xs text-muted-foreground">{t('accounts.sharedFooter')}</footer>
      </main>
    </div>
  )
}
