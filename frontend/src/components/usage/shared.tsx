'use client'

import type { TFunction } from 'i18next'
import { ChevronLeft, ChevronRight } from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { useTranslation } from '@/lib/hooks/use-translation'
import { UsageEvent } from '@/lib/types/usage'

/** Human label for an event kind; unknown kinds show their raw name. */
export function kindLabel(kind: string, t: TFunction): string {
  switch (kind) {
    case 'llm':
      return t('usage.kindLlm')
    case 'embedding':
      return t('usage.kindEmbedding')
    case 'tts':
      return t('usage.kindTts')
    case 'stt':
      return t('usage.kindStt')
    case 'fetch':
      return t('usage.kindFetch')
    case 'extraction':
      return t('usage.kindExtraction')
    case 'image':
      return t('outputs.models.image')
    case 'reranker':
      return t('chatFeatures.reranker.modelLabel')
    default:
      return kind
  }
}

export function EventStatusBadge({ event }: { event: Pick<UsageEvent, 'success' | 'blocked' | 'error_class'> }) {
  const { t } = useTranslation()
  if (event.blocked) {
    return (
      <Badge variant="outline" className="border-warn/40 bg-warn-tint text-warn">
        {t('usage.statusBlocked')}
      </Badge>
    )
  }
  if (!event.success) {
    return (
      <Badge variant="destructive" title={event.error_class ?? undefined}>
        {t('usage.statusError')}
      </Badge>
    )
  }
  return <Badge variant="secondary">{t('usage.statusOk')}</Badge>
}

export function LocalityBadge({ isLocal }: { isLocal: boolean }) {
  const { t } = useTranslation()
  return isLocal ? (
    <Badge>{t('privacy.local')}</Badge>
  ) : (
    <Badge variant="outline" className="border-warn/40 bg-warn-tint text-warn">
      {t('privacy.external')}
    </Badge>
  )
}

interface SegmentedOption<T extends string | number> {
  value: T
  label: string
}

/** A small row of mutually exclusive buttons (period, destination). */
export function Segmented<T extends string | number>({
  options,
  value,
  onChange,
  label,
}: {
  options: SegmentedOption<T>[]
  value: T
  onChange: (value: T) => void
  label: string
}) {
  return (
    <div role="group" aria-label={label} className="inline-flex rounded-md border bg-card p-0.5">
      {options.map((option) => (
        <Button
          key={String(option.value)}
          type="button"
          size="sm"
          variant="ghost"
          aria-pressed={option.value === value}
          onClick={() => onChange(option.value)}
          className={cn(
            'h-7 px-3 text-xs font-medium text-muted-foreground',
            option.value === value && 'bg-fern-tint text-foreground hover:bg-fern-tint',
          )}
        >
          {option.label}
        </Button>
      ))}
    </div>
  )
}

export function Pager({
  total,
  limit,
  offset,
  onChange,
}: {
  total: number
  limit: number
  offset: number
  onChange: (offset: number) => void
}) {
  const { t } = useTranslation()
  if (total <= limit && offset === 0) return null
  const from = total === 0 ? 0 : offset + 1
  const to = Math.min(offset + limit, total)
  return (
    <div className="flex items-center justify-between gap-3 pt-3 text-sm text-muted-foreground">
      <span>{t('usage.pageOf', { from, to, total })}</span>
      <div className="flex gap-2">
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={offset === 0}
          onClick={() => onChange(Math.max(0, offset - limit))}
        >
          <ChevronLeft className="h-4 w-4" />
          {t('usage.previous')}
        </Button>
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={to >= total}
          onClick={() => onChange(offset + limit)}
        >
          {t('usage.next')}
          <ChevronRight className="h-4 w-4" />
        </Button>
      </div>
    </div>
  )
}

export const TH = 'h-10 px-3 text-left align-middle text-xs font-medium text-muted-foreground'
export const TH_NUM = cn(TH, 'text-right')
export const TD = 'px-3 py-2 align-middle text-sm'
export const TD_NUM = cn(TD, 'text-right tabular-nums')
