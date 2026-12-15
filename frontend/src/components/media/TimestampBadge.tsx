'use client'

import { PlayCircle } from 'lucide-react'

import { useTranslation } from '@/lib/hooks/use-translation'
import { formatTimestamp } from '@/lib/utils/media-time'
import { cn } from '@/lib/utils'

export interface TimestampBadgeProps {
  /** Source the passage belongs to (kept for callers and data attributes). */
  sourceId: string
  /** Second the passage starts at in the recording. */
  seconds: number
  /**
   * Called on click with the source and second, e.g. to open the source
   * viewer at that point. Without it the chip is a plain label.
   */
  onOpen?: (sourceId: string, seconds: number) => void
  /** Who was speaking, when the transcript labels speakers. */
  speaker?: string | null
  className?: string
}

/** A small `12:34` chip shown next to a passage from audio or video. */
export function TimestampBadge({ sourceId, seconds, onOpen, speaker, className }: TimestampBadgeProps) {
  const { t } = useTranslation()
  // "12:34 · Speaker 2" when the transcript names the speaker.
  const time = speaker ? `${formatTimestamp(seconds)} · ${speaker}` : formatTimestamp(seconds)
  const classes = cn(
    'inline-flex items-center gap-1 rounded-full border border-border bg-teal-tint px-2 py-0.5',
    'font-mono text-[11px] leading-none text-teal tabular-nums',
    className
  )

  if (!onOpen) {
    return (
      <span className={classes} data-source-id={sourceId} title={t('chatFeatures.media.spokenAt', { time })}>
        {time}
      </span>
    )
  }

  return (
    <button
      type="button"
      className={cn(classes, 'hover:bg-teal hover:text-primary-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring')}
      data-source-id={sourceId}
      aria-label={t('chatFeatures.media.playFrom', { time })}
      title={t('chatFeatures.media.playFrom', { time })}
      onClick={(event) => {
        event.stopPropagation()
        onOpen(sourceId, seconds)
      }}
    >
      <PlayCircle className="h-3 w-3" aria-hidden="true" />
      {time}
    </button>
  )
}
