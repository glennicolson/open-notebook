'use client'

import { ShieldCheck } from 'lucide-react'

import { Checkbox } from '@/components/ui/checkbox'
import { useTranslation } from '@/lib/hooks/use-translation'
import { useCitationPrefsStore } from '@/lib/stores/citation-prefs-store'
import type { VerificationResult } from '@/lib/types/citations'
import { cn } from '@/lib/utils'
import { countStaleCitations } from '@/lib/utils/citation-verification'

/**
 * Answer-level summary of a verification result: how many cited statements
 * were verified, what was flagged, and the switch that underlines the flagged
 * statements in the answer above.
 */
export function CitationSummary({ result, className }: { result: VerificationResult; className?: string }) {
  const { t } = useTranslation()
  const underline = useCitationPrefsStore(state => state.underlineFlagged)
  const setUnderline = useCitationPrefsStore(state => state.setUnderlineFlagged)
  const { summary } = result
  const flagged = summary.unsupported + summary.citation_not_found + summary.uncited

  if (summary.cited_sentences === 0 && summary.uncited === 0) return null

  const details: Array<{ key: string; label: string; tone: string }> = []
  if (summary.partially_supported > 0) {
    details.push({
      key: 'partial',
      label: t('citations.countPartial', { count: summary.partially_supported }),
      tone: 'text-warn',
    })
  }
  if (summary.unsupported > 0) {
    details.push({
      key: 'unsupported',
      label: t('citations.countUnsupported', { count: summary.unsupported }),
      tone: 'text-destructive',
    })
  }
  if (summary.citation_not_found > 0) {
    details.push({
      key: 'missing',
      label: t('citations.countNotFound', { count: summary.citation_not_found }),
      tone: 'text-muted-foreground',
    })
  }
  if (summary.quotes_not_found > 0) {
    details.push({
      key: 'quotes',
      label: t('citations.countQuotesNotFound', { count: summary.quotes_not_found }),
      tone: 'text-destructive',
    })
  }
  const stale = countStaleCitations(result)
  if (stale > 0) {
    details.push({
      key: 'stale',
      label: t('citations.countStale', { count: stale }),
      tone: 'text-warn',
    })
  }
  if (summary.uncited > 0) {
    details.push({
      key: 'uncited',
      label: t('citations.countUncited', { count: summary.uncited }),
      tone: 'text-muted-foreground',
    })
  }

  return (
    <div
      data-testid="citation-summary"
      className={cn('mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-border pt-2 text-xs', className)}
    >
      {summary.cited_sentences > 0 && (
        <span className="inline-flex items-center gap-1 font-medium" title={t('citations.summaryHint')}>
          <ShieldCheck
            className={cn('size-3.5', summary.supported === summary.cited_sentences ? 'text-fern' : 'text-muted-foreground')}
            aria-hidden="true"
          />
          {t('citations.summary', { supported: summary.supported, total: summary.cited_sentences })}
        </span>
      )}
      {details.map(detail => (
        <span key={detail.key} className={detail.tone}>
          {detail.label}
        </span>
      ))}
      {flagged > 0 && (
        <label className="ml-auto inline-flex cursor-pointer items-center gap-1.5 text-muted-foreground">
          <Checkbox
            checked={underline}
            onCheckedChange={checked => setUnderline(checked === true)}
            className="size-3.5"
          />
          {t('citations.underlineFlagged')}
        </label>
      )}
    </div>
  )
}
