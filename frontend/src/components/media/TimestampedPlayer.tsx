'use client'

import { useCallback, useEffect, useImperativeHandle, useRef, useState, type Ref } from 'react'
import { AlertCircle, PlayCircle } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { sourceMediaApi } from '@/lib/api/source-media'
import { useTranslation } from '@/lib/hooks/use-translation'
import { formatTimestamp } from '@/lib/utils/media-time'
import { cn } from '@/lib/utils'

export interface TimestampedPlayerHandle {
  /** Jump to a second and play; loads the media first when needed. */
  seekTo: (seconds: number) => void
}

export interface TimestampedPlayerProps {
  sourceId: string
  kind: 'audio' | 'video'
  /** Second to start at once loaded (the cited passage). */
  initialTime?: number | null
  /** Load the file right away instead of waiting for a click. */
  autoLoad?: boolean
  className?: string
  ref?: Ref<TimestampedPlayerHandle>
}

type LoadState = 'idle' | 'loading' | 'ready' | 'error'

/**
 * Plays a source's uploaded audio or video file.
 *
 * The media endpoint needs the auth header, which an `<audio src>` request
 * cannot send, so the file is fetched through `apiClient` as a blob and
 * played from an object URL (the same approach as podcast episodes).
 */
export function TimestampedPlayer({
  sourceId,
  kind,
  initialTime,
  autoLoad = false,
  className,
  ref,
}: TimestampedPlayerProps) {
  const { t } = useTranslation()
  const [state, setState] = useState<LoadState>('idle')
  const [src, setSrc] = useState<string | null>(null)
  const mediaRef = useRef<HTMLMediaElement | null>(null)
  const pendingSeek = useRef<number | null>(initialTime ?? null)
  const abortRef = useRef<AbortController | null>(null)
  // Play once loaded only when the user asked (a click or seekTo), not on autoLoad.
  const playOnReady = useRef(false)

  const load = useCallback((play: boolean) => {
    if (play) playOnReady.current = true
    if (abortRef.current) return
    const controller = new AbortController()
    abortRef.current = controller
    setState('loading')
    sourceMediaApi
      .getMediaBlob(sourceId, controller.signal)
      .then((blob) => {
        if (controller.signal.aborted) return
        setSrc(URL.createObjectURL(blob))
        setState('ready')
      })
      .catch((error) => {
        if (controller.signal.aborted) return
        console.error('Unable to load source media', error)
        setState('error')
        abortRef.current = null
      })
  }, [sourceId])

  useEffect(() => {
    if (autoLoad) load(false)
  }, [autoLoad, load])

  // Abort the download and release the object URL when leaving.
  useEffect(() => () => abortRef.current?.abort(), [])
  useEffect(() => () => {
    if (src) URL.revokeObjectURL(src)
  }, [src])

  const applySeek = useCallback((play: boolean) => {
    const media = mediaRef.current
    const target = pendingSeek.current
    if (!media || target === null) return
    try {
      media.currentTime = target
      pendingSeek.current = null
      if (play) void media.play()?.catch(() => undefined)
    } catch {
      // Not seekable yet: retried on loadedmetadata.
    }
  }, [])

  // The cited second may arrive after mount (the timing query resolves later).
  const lastInitial = useRef(initialTime ?? null)
  useEffect(() => {
    if (typeof initialTime !== 'number' || initialTime === lastInitial.current) return
    lastInitial.current = initialTime
    pendingSeek.current = initialTime
    applySeek(false)
  }, [initialTime, applySeek])

  useImperativeHandle(
    ref,
    () => ({
      seekTo: (seconds: number) => {
        pendingSeek.current = Math.max(0, seconds)
        if (state === 'ready' && mediaRef.current && mediaRef.current.readyState >= 1) {
          applySeek(true)
        } else {
          load(true)
        }
      },
    }),
    [state, applySeek, load]
  )

  const startLabel =
    typeof initialTime === 'number' ? t('chatFeatures.media.playFrom', { time: formatTimestamp(initialTime) }) : t('chatFeatures.media.loadPlayer')

  return (
    <div className={cn('rounded-md border border-border p-3', className)} data-testid="timestamped-player">
      {state === 'idle' && (
        <Button variant="outline" size="sm" onClick={() => load(true)}>
          <PlayCircle className="mr-2 h-4 w-4" />
          {startLabel}
        </Button>
      )}
      {state === 'loading' && (
        <p className="flex items-center gap-2 text-sm text-muted-foreground">
          <LoadingSpinner className="h-4 w-4" />
          {t('chatFeatures.media.loadingMedia')}
        </p>
      )}
      {state === 'error' && (
        <p className="flex items-center gap-2 text-sm text-destructive" role="alert">
          <AlertCircle className="h-4 w-4" />
          {t('chatFeatures.media.mediaUnavailable')}
        </p>
      )}
      {state === 'ready' && src && (
        kind === 'video' ? (
          <video
            ref={(node) => { mediaRef.current = node }}
            controls
            src={src}
            className="w-full rounded-sm bg-black"
            onLoadedMetadata={() => applySeek(playOnReady.current)}
          />
        ) : (
          <audio
            ref={(node) => { mediaRef.current = node }}
            controls
            src={src}
            className="w-full"
            onLoadedMetadata={() => applySeek(playOnReady.current)}
          />
        )
      )}
    </div>
  )
}
