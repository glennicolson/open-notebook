'use client'

import { AlertTriangle, Check, CircleHelp, CircleSlash, X } from 'lucide-react'

import { useTranslation } from '@/lib/hooks/use-translation'
import type { CitationStatus } from '@/lib/types/citations'
import { cn } from '@/lib/utils'

// Literal keys: the unused-key test looks for each one in the source.
const LABEL_KEYS: Record<CitationStatus, string> = {
  supported: 'citations.statusSupported',
  partially_supported: 'citations.statusPartial',
  unsupported: 'citations.statusUnsupported',
  citation_not_found: 'citations.statusNotFound',
  not_checked: 'citations.statusNotChecked',
}

const ICONS = {
  supported: Check,
  partially_supported: AlertTriangle,
  unsupported: X,
  citation_not_found: CircleSlash,
  not_checked: CircleHelp,
} as const

// Shape and colour both carry the status, so it survives colour blindness.
const TONES: Record<CitationStatus, string> = {
  supported: 'bg-fern-tint text-fern-deep',
  partially_supported: 'bg-warn-tint text-warn',
  unsupported: 'bg-destructive-tint text-destructive',
  citation_not_found: 'bg-muted text-muted-foreground',
  not_checked: 'bg-muted text-muted-foreground',
}

export function citationStatusLabelKey(status: CitationStatus): string {
  return LABEL_KEYS[status] ?? LABEL_KEYS.not_checked
}

/** The small status mark drawn on a citation chip. */
export function CitationStatusMark({ status, className }: { status: CitationStatus; className?: string }) {
  const { t } = useTranslation()
  const Icon = ICONS[status] ?? CircleHelp
  const label = t(citationStatusLabelKey(status))
  return (
    <span
      role="img"
      aria-label={label}
      title={label}
      data-status={status}
      className={cn(
        'ml-0.5 inline-flex size-3.5 items-center justify-center rounded-full align-text-top',
        TONES[status] ?? TONES.not_checked,
        className
      )}
    >
      <Icon className="size-2.5" strokeWidth={3} aria-hidden="true" />
    </span>
  )
}
