'use client'

import { Quote } from 'lucide-react'

import { useModalManager } from '@/lib/hooks/use-modal-manager'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { PassageRef } from '@/lib/types/artifacts'
import { cn } from '@/lib/utils'

type Passage = { [Key in keyof PassageRef]?: PassageRef[Key] | null }

/** Opens the source an item came from, at the quoted passage when it was located. */
export function PassageLink({ passage, className }: { passage: Passage; className?: string }) {
  const { t } = useTranslation()
  const { openModal } = useModalManager()
  const sourceId = passage.source_id
  if (!sourceId) return null
  const located =
    typeof passage.char_start === 'number' && typeof passage.char_end === 'number' && passage.char_end > passage.char_start
  return (
    <button
      type="button"
      title={passage.quote ?? undefined}
      onClick={() =>
        openModal(
          'source',
          sourceId,
          located ? { start: passage.char_start as number, end: passage.char_end as number } : undefined
        )
      }
      className={cn('inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline', className)}
    >
      <Quote className="size-3" aria-hidden="true" />
      {t('artifacts.sourcePassage')}
    </button>
  )
}
