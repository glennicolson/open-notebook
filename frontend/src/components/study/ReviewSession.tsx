'use client'

import { useCallback, useEffect, useState } from 'react'
import { CheckCircle2 } from 'lucide-react'

import { PassageLink } from '@/components/artifacts/PassageLink'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { RATINGS, formatInterval } from '@/components/study/study-labels'
import { Button } from '@/components/ui/button'
import { useReviewCard, useStudyQueue } from '@/lib/hooks/use-study'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { Rating } from '@/lib/types/study'
import { cn } from '@/lib/utils'

interface ReviewSessionProps {
  /** Study one notebook; every notebook when absent. */
  notebookId?: string
  onExit: () => void
}

/**
 * One review session: show the front, reveal the back, grade it.
 * Space or Enter reveals; 1 to 4 grade again, hard, good, easy.
 */
export function ReviewSession({ notebookId, onExit }: ReviewSessionProps) {
  const { t } = useTranslation()
  const queue = useStudyQueue(notebookId)
  const review = useReviewCard()
  const [position, setPosition] = useState(0)
  const [revealed, setRevealed] = useState(false)
  const [reviewed, setReviewed] = useState(0)

  const cards = queue.data ?? []
  const card = queue.isFetching ? undefined : cards[position]
  const { refetch } = queue
  const { mutate, isPending } = review

  const grade = useCallback(
    (rating: Rating) => {
      if (!card || isPending) return
      mutate(
        { id: card.id, rating },
        {
          onSuccess: () => {
            setRevealed(false)
            setReviewed(count => count + 1)
            if (position + 1 < cards.length) {
              setPosition(position + 1)
            } else {
              // End of this round: ask for whatever is due now.
              setPosition(0)
              void refetch()
            }
          },
        }
      )
    },
    [card, cards.length, isPending, mutate, position, refetch]
  )

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null
      if (target && (target.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName))) return
      if (event.metaKey || event.ctrlKey || event.altKey || !card) return
      if (!revealed && (event.key === ' ' || event.key === 'Enter')) {
        // A focused button handles its own Space and Enter.
        if (target?.tagName === 'BUTTON' || target?.tagName === 'A') return
        event.preventDefault()
        setRevealed(true)
      } else if (revealed && ['1', '2', '3', '4'].includes(event.key)) {
        event.preventDefault()
        grade(Number(event.key) as Rating)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [card, grade, revealed])

  if (queue.isFetching) {
    return (
      <div className="flex justify-center py-16" role="status">
        <LoadingSpinner size="lg" />
      </div>
    )
  }

  if (!card) {
    return (
      <div className="mx-auto max-w-xl rounded-lg border border-border bg-card px-6 py-12 text-center">
        <CheckCircle2 className="mx-auto mb-4 size-12 text-fern" aria-hidden="true" />
        <h2 className="font-display text-xl font-semibold">{t('study.sessionDone')}</h2>
        <p className="mt-2 text-sm text-muted-foreground">{t('study.sessionDoneDesc', { count: reviewed })}</p>
        <div className="mt-6 flex justify-center gap-2">
          <Button variant="outline" onClick={() => void refetch()}>
            {t('study.checkAgain')}
          </Button>
          <Button onClick={onExit}>{t('study.backToOverview')}</Button>
        </div>
      </div>
    )
  }

  return (
    <div className="mx-auto max-w-2xl space-y-4">
      <div className="flex items-center justify-between text-sm text-muted-foreground">
        <span data-testid="session-progress">
          {t('study.sessionProgress', { current: position + 1, total: cards.length })}
        </span>
        <Button variant="ghost" size="sm" onClick={onExit}>
          {t('study.endSession')}
        </Button>
      </div>

      <div className="rounded-lg border border-border bg-card px-6 py-8" aria-live="polite">
        <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">{t('study.front')}</p>
        <p className="mt-2 whitespace-pre-wrap text-lg" data-testid="card-front">
          {card.front}
        </p>
        {revealed && (
          <div className="mt-6 border-t border-border pt-6">
            <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">{t('study.back')}</p>
            <p className="mt-2 whitespace-pre-wrap text-lg" data-testid="card-back">
              {card.back}
            </p>
            <PassageLink passage={card} className="mt-4" />
          </div>
        )}
      </div>

      {revealed ? (
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          {RATINGS.map(option => (
            <Button
              key={option.rating}
              variant="outline"
              disabled={isPending}
              onClick={() => grade(option.rating)}
              className={cn('h-auto flex-col gap-0.5 py-2', option.className)}
            >
              <span className="font-semibold">
                {t(option.key)} <kbd className="ml-1 font-mono text-xs opacity-70">{option.rating}</kbd>
              </span>
              {card.intervals && (
                <span className="text-xs font-normal opacity-80">{formatInterval(card.intervals[option.interval], t)}</span>
              )}
            </Button>
          ))}
        </div>
      ) : (
        <Button className="w-full" size="lg" onClick={() => setRevealed(true)}>
          {t('study.showAnswer')} <kbd className="ml-2 font-mono text-xs opacity-70">Space</kbd>
        </Button>
      )}
    </div>
  )
}
