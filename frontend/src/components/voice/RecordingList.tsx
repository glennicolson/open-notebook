'use client'

import Link from 'next/link'
import { FileText, Loader2, RefreshCcw, StickyNote, Trash2 } from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import type { Recording } from '@/lib/api/voice'
import { useDeleteRecording, useRecordings, useRetryRecording } from '@/lib/hooks/use-voice'
import { useTranslation } from '@/lib/hooks/use-translation'
import { formatDuration } from './RecorderPanel'

const STATUS_KEYS: Record<string, string> = {
  recording: 'voice.recordings.status.recording',
  queued: 'voice.recordings.status.queued',
  processing: 'voice.recordings.status.processing',
  done: 'voice.recordings.status.done',
  failed: 'voice.recordings.status.failed',
}

function RecordingRow({ recording }: { recording: Recording }) {
  const { t } = useTranslation()
  const retry = useRetryRecording()
  const remove = useDeleteRecording()
  const working = recording.status === 'queued' || recording.status === 'processing'
  const progress = recording.progress as { done?: number; total?: number } | null

  return (
    <li className="space-y-1 rounded-md border bg-card p-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="min-w-0 flex-1 truncate text-sm font-medium">
          {recording.title || t('voice.recordings.untitled')}
        </span>
        <Badge variant={recording.status === 'failed' ? 'destructive' : 'secondary'}>
          {working && <Loader2 className="h-3 w-3 animate-spin" />}
          {t(STATUS_KEYS[recording.status] ?? 'voice.recordings.status.processing')}
          {recording.status === 'processing' && progress?.total
            ? ` ${progress.done ?? 0}/${progress.total}`
            : ''}
        </Badge>
      </div>
      <p className="text-xs text-muted-foreground">
        {recording.kind === 'meeting' ? t('voice.recordings.meeting') : t('voice.recordings.note')}
        {recording.duration_seconds ? ` · ${formatDuration(recording.duration_seconds)}` : ''}
      </p>
      {recording.error_message && (
        <p className={`text-xs ${recording.status === 'failed' ? 'text-destructive' : 'text-warn'}`}>
          {recording.error_message}
        </p>
      )}
      <div className="flex flex-wrap gap-2 pt-1">
        {recording.source_id && (
          <Button asChild size="sm" variant="outline" className="h-7">
            <Link href={`/sources/${encodeURIComponent(recording.source_id)}`}>
              <FileText className="h-3.5 w-3.5" />
              {t('voice.recordings.openTranscript')}
            </Link>
          </Button>
        )}
        {recording.note_id && recording.notebook_id && (
          <Button asChild size="sm" variant="outline" className="h-7">
            <Link href={`/notebooks/${encodeURIComponent(recording.notebook_id)}`}>
              <StickyNote className="h-3.5 w-3.5" />
              {t('voice.recordings.openNotes')}
            </Link>
          </Button>
        )}
        {recording.status === 'failed' && (
          <Button
            size="sm"
            variant="outline"
            className="h-7"
            onClick={() => retry.mutate(recording.id)}
            disabled={retry.isPending}
          >
            <RefreshCcw className="h-3.5 w-3.5" />
            {t('voice.recordings.retry')}
          </Button>
        )}
        {!working && (
          <Button
            size="sm"
            variant="ghost"
            className="h-7"
            onClick={() => {
              if (window.confirm(t('voice.recordings.deleteConfirm'))) remove.mutate(recording.id)
            }}
            disabled={remove.isPending}
            aria-label={t('voice.recordings.delete')}
          >
            <Trash2 className="h-3.5 w-3.5" />
          </Button>
        )}
      </div>
    </li>
  )
}

/** Recent recordings for a notebook, with their transcription progress. */
export function RecordingList({ notebookId }: { notebookId: string | null }) {
  const { t } = useTranslation()
  const { data, isLoading } = useRecordings(notebookId ?? undefined)
  if (!notebookId) return null
  if (isLoading) return <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />
  if (!data?.length) return <p className="text-sm text-muted-foreground">{t('voice.recordings.empty')}</p>
  return (
    <ul className="space-y-2">
      {data.map((recording) => (
        <RecordingRow key={recording.id} recording={recording} />
      ))}
    </ul>
  )
}
