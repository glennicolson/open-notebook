'use client'

import { useState } from 'react'
import { ChevronLeft, ChevronRight } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { ArtifactRendererProps } from './types'
import { asArray, asString } from './types'

interface Slide {
  title: string
  bullets: string[]
  notes: string
}

/** In-app slide viewer. Arrow keys, Page Up/Down, Home and End move between slides. */
export function SlidesRenderer({ artifact }: ArtifactRendererProps) {
  const { t } = useTranslation()
  const [index, setIndex] = useState(0)
  const data = artifact.data ?? {}
  const slides: Slide[] = [
    { title: asString(data.title) || artifact.title, bullets: [], notes: asString(data.subtitle) },
    ...asArray(data.slides).map(slide => ({
      title: asString(slide.title),
      bullets: asArray<unknown>(slide.bullets).map(bullet => asString(bullet)),
      notes: asString(slide.notes),
    })),
  ]
  const last = slides.length - 1
  const current = Math.min(index, last)
  const slide = slides[current]
  const go = (next: number) => setIndex(Math.max(0, Math.min(last, next)))

  const onKeyDown = (event: React.KeyboardEvent) => {
    const moves: Record<string, number> = {
      ArrowRight: current + 1, PageDown: current + 1, ' ': current + 1,
      ArrowLeft: current - 1, PageUp: current - 1, Home: 0, End: last,
    }
    if (event.key in moves) {
      event.preventDefault()
      go(moves[event.key])
    }
  }

  return (
    <div
      tabIndex={0}
      role="group"
      aria-roledescription="carousel"
      aria-label={t('artifacts.slidesLabel')}
      onKeyDown={onKeyDown}
      className="rounded-lg outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      <div
        aria-live="polite"
        className="flex aspect-video flex-col justify-center rounded-lg border border-border bg-muted px-10 py-8"
      >
        {current === 0 ? (
          <>
            <h2 className="font-display text-3xl font-bold tracking-tight">{slide.title}</h2>
            {slide.notes && <p className="mt-3 text-lg text-muted-foreground">{slide.notes}</p>}
          </>
        ) : (
          <>
            <h3 className="font-display text-2xl font-semibold tracking-tight">{slide.title}</h3>
            <ul className="mt-5 list-disc space-y-2 pl-6 text-base">
              {slide.bullets.map((bullet, position) => (
                <li key={position}>{bullet}</li>
              ))}
            </ul>
          </>
        )}
      </div>
      {current > 0 && slide.notes && (
        <p className="mt-3 rounded-md border border-border bg-card px-3 py-2 text-sm text-muted-foreground">
          <span className="font-medium text-foreground">{t('artifacts.speakerNotes')}: </span>
          {slide.notes}
        </p>
      )}
      <div className="mt-3 flex items-center justify-between">
        <Button variant="outline" size="sm" onClick={() => go(current - 1)} disabled={current === 0} aria-label={t('artifacts.previousSlide')}>
          <ChevronLeft className="size-4" />
        </Button>
        <span className="font-mono text-xs text-muted-foreground" data-testid="slide-position">
          {current + 1} / {slides.length}
        </span>
        <Button variant="outline" size="sm" onClick={() => go(current + 1)} disabled={current === last} aria-label={t('artifacts.nextSlide')}>
          <ChevronRight className="size-4" />
        </Button>
      </div>
    </div>
  )
}
