'use client'

import { PassageLink } from '@/components/artifacts/PassageLink'
import { fileByRole, useArtifactFileUrl } from '@/lib/hooks/use-artifact-file'
import { useTranslation } from '@/lib/hooks/use-translation'
import { cn } from '@/lib/utils'
import { Disclosure, FileStatus, SectionHeading } from './shared'
import type { ArtifactRendererProps } from './types'
import { asArray, asNumber, asString } from './types'

/** Seconds as m:ss (or h:mm:ss). */
export function formatDuration(seconds: number): string {
  const total = Math.max(0, Math.round(seconds))
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const rest = String(total % 60).padStart(2, '0')
  return hours > 0 ? `${hours}:${String(minutes).padStart(2, '0')}:${rest}` : `${minutes}:${rest}`
}

/** A narrated video overview: the player, then the slides with their narration. */
export function VideoRenderer({ artifact }: ArtifactRendererProps) {
  const { t } = useTranslation()
  const data = artifact.data ?? {}
  const meta = artifact.meta ?? {}
  const title = asString(data.title) || artifact.title
  const short = meta.format === 'short' || artifact.options?.format === 'short'
  const duration = asNumber(meta.duration)
  const videoFile = fileByRole(artifact, 'video')
  const video = useArtifactFileUrl(artifact.id, videoFile)
  const poster = useArtifactFileUrl(artifact.id, fileByRole(artifact, 'poster'))
  const slides = asArray(data.slides)
  const frame = short ? 'mx-auto aspect-[9/16] max-h-[70vh] w-auto' : 'aspect-video w-full'

  return (
    <div className="space-y-5">
      {videoFile &&
        (video.url ? (
          <video
            controls
            preload="metadata"
            src={video.url}
            poster={poster.url ?? undefined}
            aria-label={title}
            data-testid="artifact-video"
            className={cn('rounded-lg border border-border bg-muted', frame)}
          >
            {t('outputs.renderers.videoUnsupported')}
          </video>
        ) : (
          <FileStatus isError={video.isError} className={frame} />
        ))}
      {(duration !== undefined || asString(data.subtitle)) && (
        <p className="text-sm text-muted-foreground">
          {[asString(data.subtitle), duration !== undefined ? t('outputs.renderers.videoLength', { duration: formatDuration(duration) }) : '']
            .filter(Boolean)
            .join(' · ')}
        </p>
      )}

      {slides.length > 0 && (
        <div className="space-y-2">
          <SectionHeading>{t('outputs.renderers.videoSlides')}</SectionHeading>
          <ol className="space-y-3">
            {slides.map((slide, index) => {
              const bullets = asArray<unknown>(slide.bullets).map(bullet => asString(bullet)).filter(Boolean)
              const narration = asString(slide.narration)
              return (
                <li key={index} className="rounded-lg border border-border px-4 py-3">
                  <p className="text-sm font-semibold">
                    <span className="mr-2 font-mono text-xs text-muted-foreground">{index + 1}</span>
                    {asString(slide.title)}
                  </p>
                  {bullets.length > 0 && (
                    <ul className="mt-1 list-disc space-y-0.5 pl-5 text-sm text-muted-foreground">
                      {bullets.map((bullet, position) => (
                        <li key={position}>{bullet}</li>
                      ))}
                    </ul>
                  )}
                  {narration && (
                    <Disclosure summary={t('outputs.renderers.narration')} className="mt-2">
                      <p className="whitespace-pre-line text-sm">{narration}</p>
                    </Disclosure>
                  )}
                  <PassageLink passage={slide} className="mt-1" />
                </li>
              )
            })}
          </ol>
        </div>
      )}
    </div>
  )
}
