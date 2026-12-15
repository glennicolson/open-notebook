'use client'

import { useState } from 'react'
import { Circle, Loader2, Pause, Play, Square, Trash2 } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import type { RecordingKind } from '@/lib/api/voice'
import { microphoneErrorMessage } from '@/lib/hooks/use-voice'
import { useTranslation } from '@/lib/hooks/use-translation'
import { useLongRecorder } from './use-recorder'

export function formatDuration(totalSeconds: number): string {
  const seconds = Math.max(0, Math.floor(totalSeconds))
  const h = Math.floor(seconds / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  const s = seconds % 60
  const mm = String(m).padStart(h ? 2 : 1, '0')
  return `${h ? `${h}:` : ''}${mm}:${String(s).padStart(2, '0')}`
}

interface RecorderPanelProps {
  notebookId: string | null
  kind: RecordingKind
  /** Shown before recording, e.g. "Voice note". */
  defaultTitle?: string
}

/**
 * Record a meeting, lecture or voice note straight into a notebook. Parts
 * are uploaded while recording; stopping sends it for transcription.
 */
export function RecorderPanel({ notebookId, kind, defaultTitle = '' }: RecorderPanelProps) {
  const { t } = useTranslation()
  const recorder = useLongRecorder()
  const [title, setTitle] = useState(defaultTitle)
  const busy = recorder.state === 'recording' || recorder.state === 'paused'
  const titleId = `recording-title-${kind}`

  return (
    <div className="space-y-3">
      <div className="space-y-1.5">
        <Label htmlFor={titleId}>{t('voice.recorder.title')}</Label>
        <Input
          id={titleId}
          value={title}
          maxLength={200}
          onChange={(e) => setTitle(e.target.value)}
          placeholder={kind === 'meeting' ? t('voice.recorder.meetingPlaceholder') : t('voice.recorder.notePlaceholder')}
          disabled={busy || recorder.state === 'finishing' || recorder.state === 'starting'}
        />
      </div>

      <div className="flex flex-col items-center gap-3 rounded-md border bg-card p-4">
        <p className="font-mono text-3xl tabular-nums" aria-live="off">
          {formatDuration(recorder.elapsed)}
        </p>
        <p className="text-sm text-muted-foreground" role="status" aria-live="polite">
          {recorder.state === 'recording' && t('voice.recorder.recording')}
          {recorder.state === 'paused' && t('voice.recorder.paused')}
          {recorder.state === 'starting' && t('voice.recorder.starting')}
          {recorder.state === 'finishing' && t('voice.recorder.finishing')}
          {recorder.state === 'sent' && t('voice.recorder.sent')}
          {recorder.state === 'idle' && t('voice.recorder.ready')}
          {recorder.state === 'error' &&
            ((recorder.error as Error)?.message === 'unsupported'
              ? t('voice.errors.unsupported')
              : microphoneErrorMessage(recorder.error, t))}
        </p>
        {(busy || recorder.state === 'finishing') && (
          <p className="text-xs text-muted-foreground">
            {t('voice.recorder.uploads', {
              uploaded: recorder.uploads.uploaded,
              pending: recorder.uploads.pending,
            })}
            {recorder.uploads.failed > 0 && (
              <span className="text-destructive"> · {t('voice.recorder.uploadsFailed', { count: recorder.uploads.failed })}</span>
            )}
          </p>
        )}

        <div className="flex flex-wrap justify-center gap-2">
          {(recorder.state === 'idle' || recorder.state === 'sent' || recorder.state === 'error') && (
            <Button
              type="button"
              size="lg"
              onClick={() => {
                if (recorder.state === 'sent') setTitle(defaultTitle)
                void recorder.start(notebookId!, title.trim(), kind)
              }}
              disabled={!notebookId}
            >
              <Circle className="h-4 w-4 fill-current" />
              {recorder.state === 'sent' ? t('voice.recorder.recordAnother') : t('voice.recorder.start')}
            </Button>
          )}
          {recorder.state === 'starting' && (
            <Button type="button" size="lg" disabled>
              <Loader2 className="h-4 w-4 animate-spin" />
              {t('voice.recorder.starting')}
            </Button>
          )}
          {recorder.state === 'recording' && (
            <Button type="button" size="lg" variant="outline" onClick={() => void recorder.pause()}>
              <Pause className="h-4 w-4" />
              {t('voice.recorder.pause')}
            </Button>
          )}
          {recorder.state === 'paused' && (
            <Button type="button" size="lg" variant="outline" onClick={recorder.resume}>
              <Play className="h-4 w-4" />
              {t('voice.recorder.resume')}
            </Button>
          )}
          {busy && (
            <>
              <Button type="button" size="lg" onClick={() => void recorder.finish()}>
                <Square className="h-4 w-4 fill-current" />
                {t('voice.recorder.stopAndSave')}
              </Button>
              <Button
                type="button"
                size="lg"
                variant="ghost"
                onClick={() => {
                  if (window.confirm(t('voice.recorder.discardConfirm'))) void recorder.discard()
                }}
              >
                <Trash2 className="h-4 w-4" />
                {t('voice.recorder.discard')}
              </Button>
            </>
          )}
          {recorder.state === 'finishing' && (
            <Button type="button" size="lg" disabled>
              <Loader2 className="h-4 w-4 animate-spin" />
              {t('voice.recorder.finishing')}
            </Button>
          )}
        </div>
        {busy && <p className="text-center text-xs text-muted-foreground">{t('voice.recorder.keepOpen')}</p>}
      </div>
    </div>
  )
}
