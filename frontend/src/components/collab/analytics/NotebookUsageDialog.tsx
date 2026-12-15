'use client'

import { useState } from 'react'
import { BarChart3 } from 'lucide-react'

import { DAY_CHOICES, DayBars, StatTile } from '@/components/collab/analytics/DayBars'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { useAccountRole } from '@/lib/hooks/use-accounts'
import { useNotebookShares } from '@/lib/hooks/use-sharing'
import { useNotebookUsage } from '@/lib/hooks/use-shared-library'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { SharedItemUsage } from '@/lib/types/shared-library'
import { getApiErrorMessage } from '@/lib/utils/error-handler'

const KIND_KEYS: Record<string, string> = {
  share_link: 'collab.analytics.kindShareLink',
  widget: 'collab.analytics.kindWidget',
  gallery: 'collab.analytics.kindGallery',
}

function itemName(item: SharedItemUsage, t: (key: string) => string): string {
  return item.label || (item.detail ? `…${item.detail}` : t(KIND_KEYS[item.kind] ?? 'collab.analytics.kindShareLink'))
}

export function NotebookUsageDialog({
  notebookId,
  open,
  onOpenChange,
}: {
  notebookId: string
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const { t } = useTranslation()
  const [days, setDays] = useState<number>(30)
  const { data, isLoading, error } = useNotebookUsage(notebookId, days, open)

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{t('collab.analytics.notebookTitle')}</DialogTitle>
          <DialogDescription>{t('collab.analytics.privacyNote')}</DialogDescription>
        </DialogHeader>
        <div className="flex justify-end">
          <Select value={String(days)} onValueChange={(v) => setDays(Number(v))}>
            <SelectTrigger className="w-44" aria-label={t('collab.analytics.period')}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {DAY_CHOICES.map((n) => (
                <SelectItem key={n} value={String(n)}>
                  {t('collab.analytics.lastDays', { count: n })}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        {isLoading ? (
          <div className="flex justify-center py-8">
            <LoadingSpinner />
          </div>
        ) : error ? (
          <p className="text-sm text-destructive">{getApiErrorMessage(error, (key) => t(key))}</p>
        ) : data ? (
          <div className="space-y-6">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <StatTile label={t('collab.analytics.views')} value={data.total_views} />
              <StatTile label={t('collab.analytics.visitors')} value={data.visitors.length} />
              <StatTile label={t('collab.analytics.comments')} value={data.total_comments} />
              <StatTile label={t('collab.analytics.commenters')} value={data.commenters} />
            </div>

            <section className="space-y-2">
              <h3 className="text-sm font-semibold">{t('collab.analytics.viewsByDay')}</h3>
              <DayBars days={data.views_by_day} label={t('collab.analytics.viewsByDay')} />
              {data.items.length === 0 ? (
                <p className="text-sm text-muted-foreground">{t('collab.analytics.noViews')}</p>
              ) : (
                <ul className="divide-y rounded-md border">
                  {data.items.map((item) => (
                    <li key={`${item.kind}:${item.target}`} className="flex items-center gap-3 p-2 text-sm">
                      <span className="w-28 shrink-0 text-xs text-muted-foreground">
                        {t(KIND_KEYS[item.kind] ?? 'collab.analytics.kindShareLink')}
                      </span>
                      <span className="min-w-0 flex-1 truncate">{itemName(item, t)}</span>
                      <DayBars days={item.by_day} label={itemName(item, t)} className="h-8 w-32 p-0.5" />
                      <span className="w-12 text-right tabular-nums">{item.total}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="space-y-2">
              <h3 className="text-sm font-semibold">{t('collab.analytics.visitorsTitle')}</h3>
              {data.visitors.length === 0 ? (
                <p className="text-sm text-muted-foreground">{t('collab.analytics.noVisitors')}</p>
              ) : (
                <ul className="divide-y rounded-md border">
                  {data.visitors.map((v) => (
                    <li key={v.user_id} className="flex items-center justify-between gap-3 p-2 text-sm">
                      <span className="truncate">{v.user_name}</span>
                      <span className="text-xs text-muted-foreground">
                        {t('collab.analytics.visitCount', { count: v.visits })}
                        {v.last_at ? ` · ${t('collab.analytics.lastSeen', { date: v.last_at.slice(0, 10) })}` : ''}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="space-y-2">
              <h3 className="text-sm font-semibold">{t('collab.analytics.commentsByDay')}</h3>
              <DayBars days={data.comments_by_day} label={t('collab.analytics.commentsByDay')} />
              <p className="text-xs text-muted-foreground">
                {t('collab.analytics.threadCount', { count: data.threads })}
              </p>
            </section>
          </div>
        ) : null}
      </DialogContent>
    </Dialog>
  )
}

/** The notebook header's Usage button, shown to the notebook's owner. */
export function NotebookUsageButton({ notebookId }: { notebookId: string }) {
  const { t } = useTranslation()
  const { multiUser } = useAccountRole()
  const { data: shares } = useNotebookShares(notebookId, multiUser)
  const [open, setOpen] = useState(false)
  if (multiUser && shares?.your_role !== 'owner') return null
  return (
    <>
      <Button variant="outline" size="sm" onClick={() => setOpen(true)}>
        <BarChart3 className="mr-1 h-4 w-4" />
        {t('collab.analytics.usageButton')}
      </Button>
      <NotebookUsageDialog notebookId={notebookId} open={open} onOpenChange={setOpen} />
    </>
  )
}
