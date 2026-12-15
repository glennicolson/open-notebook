'use client'

// Avatars of the other people who have this notebook open (ADR-043).
import { Eye } from 'lucide-react'
import { useNotebookPresence } from '@/lib/hooks/use-notebook-presence'
import { useTranslation } from '@/lib/hooks/use-translation'
import { initials, personColor } from '@/lib/coediting/colors'

const SHOWN = 5

export function NotebookPresence({ notebookId }: { notebookId: string }) {
  const { t } = useTranslation()
  const viewers = useNotebookPresence(notebookId)
  const others = viewers.filter((v) => !v.is_you)
  if (others.length === 0) return null
  const names = others.map((v) => v.name).join(', ')
  return (
    <div
      className="flex items-center gap-1.5"
      role="status"
      aria-label={t('collab.coediting.viewingNow', { names })}
      title={t('collab.coediting.viewingNow', { names })}
      data-testid="notebook-presence"
    >
      <Eye className="h-4 w-4 text-muted-foreground" aria-hidden />
      <div className="flex -space-x-1.5">
        {others.slice(0, SHOWN).map((viewer) => (
          <span
            key={viewer.user_id ?? viewer.name}
            className="inline-flex h-7 w-7 items-center justify-center rounded-full border-2 border-background text-[10px] font-semibold text-primary-foreground"
            style={{ backgroundColor: personColor(viewer.user_id ?? viewer.name).color }}
          >
            {initials(viewer.name)}
          </span>
        ))}
      </div>
      {others.length > SHOWN && (
        <span className="text-xs text-muted-foreground">
          {t('collab.coediting.andMore', { count: others.length - SHOWN })}
        </span>
      )}
    </div>
  )
}
