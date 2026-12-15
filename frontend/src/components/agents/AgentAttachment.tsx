'use client'

import Link from 'next/link'
import { BarChart3, CalendarPlus, Copy, ExternalLink, FileText, Image as ImageIcon, Mail, Sparkles } from 'lucide-react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import type { AgentAttachment } from '@/lib/agents/stream'
import { useTranslation } from '@/lib/hooks/use-translation'
import { downloadBlob } from './shared'

/** Where a note the agent saved opens: its notebook, with the note editor. */
export function noteHref(id: string, notebookId?: string): string {
  const query = `?modal=note&id=${encodeURIComponent(id)}`
  return notebookId ? `/notebooks/${encodeURIComponent(notebookId)}${query}` : query
}

export function AgentAttachmentView({ attachment }: { attachment: AgentAttachment }) {
  const { t } = useTranslation()

  if (attachment.kind === 'ics') {
    return (
      <div className="flex items-center gap-3 rounded-md border p-3">
        <CalendarPlus className="h-4 w-4 text-teal" />
        <span className="flex-1 truncate text-sm">{attachment.filename}</span>
        <Button
          size="sm"
          variant="outline"
          onClick={() => downloadBlob(attachment.ics, attachment.filename, 'text/calendar')}
        >
          {t('common.download')}
        </Button>
      </div>
    )
  }

  if (attachment.kind === 'email_draft') {
    const text = `${t('agents.emailTo')}: ${attachment.to.join(', ')}\n${t('agents.emailSubject')}: ${attachment.subject}\n\n${attachment.body}`
    return (
      <div className="space-y-2 rounded-md border p-3 text-sm">
        <div className="flex items-center gap-2 font-medium">
          <Mail className="h-4 w-4 text-teal" />
          {t('agents.emailDraft')}
        </div>
        <div className="text-muted-foreground">
          {t('agents.emailTo')}: {attachment.to.join(', ') || '—'}
        </div>
        <div>
          <span className="text-muted-foreground">{t('agents.emailSubject')}:</span> {attachment.subject}
        </div>
        <pre className="max-h-64 overflow-auto whitespace-pre-wrap rounded-md bg-muted p-2 font-sans">
          {attachment.body}
        </pre>
        <Button
          size="sm"
          variant="outline"
          onClick={() =>
            navigator.clipboard.writeText(text).then(
              () => toast.success(t('agents.copied')),
              () => toast.error(t('agents.copyFailed'))
            )
          }
        >
          <Copy className="mr-2 h-4 w-4" />
          {t('common.copyToClipboard')}
        </Button>
      </div>
    )
  }

  if (attachment.kind === 'screenshot') {
    return (
      <figure className="space-y-1 rounded-md border p-2">
        <figcaption className="flex items-center gap-2 truncate text-xs text-muted-foreground">
          <ImageIcon className="h-3 w-3" />
          {attachment.url}
        </figcaption>
        {/* eslint-disable-next-line @next/next/no-img-element -- inline data URL */}
        <img
          src={`data:image/png;base64,${attachment.png_base64}`}
          alt={t('agents.screenshotAlt', { url: attachment.url })}
          className="max-h-96 w-full rounded object-contain"
        />
      </figure>
    )
  }

  if (attachment.kind === 'chart') {
    return (
      <figure className="space-y-1 rounded-md border p-2">
        <figcaption className="flex items-center gap-2 truncate text-xs text-muted-foreground">
          <BarChart3 className="h-3 w-3" />
          {attachment.title || attachment.name}
        </figcaption>
        {/* eslint-disable-next-line @next/next/no-img-element -- inline data URL */}
        <img
          src={`data:image/png;base64,${attachment.png_base64}`}
          alt={t('agents.chartAlt', { name: attachment.title || attachment.name })}
          className="max-h-[32rem] w-full rounded bg-white object-contain"
        />
      </figure>
    )
  }

  if (attachment.kind === 'artifact') {
    return (
      <div className="flex items-center gap-2 rounded-md border p-3 text-sm">
        <Sparkles className="h-4 w-4 text-teal" />
        <span className="text-muted-foreground">{t('agents.artifactStarted')}</span>
        <span className="flex-1 truncate">{attachment.title}</span>
        {attachment.notebook_id ? (
          <Link
            href={`/notebooks/${encodeURIComponent(attachment.notebook_id)}`}
            className="inline-flex items-center gap-1 text-teal hover:underline"
          >
            {t('agents.openNotebook')}
            <ExternalLink className="h-3 w-3" />
          </Link>
        ) : null}
      </div>
    )
  }

  return (
    <div className="flex items-center gap-2 rounded-md border p-3 text-sm">
      <FileText className="h-4 w-4 text-teal" />
      <span className="text-muted-foreground">{t('agents.noteSaved')}</span>
      <Link
        href={noteHref(attachment.id, attachment.notebook_id)}
        className="inline-flex min-w-0 flex-1 items-center gap-1 truncate text-teal hover:underline"
        title={t('agents.openNote')}
      >
        <span className="truncate">{attachment.title || t('agents.openNote')}</span>
        <ExternalLink className="h-3 w-3 shrink-0" />
      </Link>
    </div>
  )
}
