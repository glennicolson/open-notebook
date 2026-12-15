'use client'

import { Loader2, RefreshCw } from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { useCheckSourceUpdates, useSourceSyncStatus } from '@/lib/hooks/use-sources-batch'
import { useTranslation } from '@/lib/hooks/use-translation'
import { formatDateTime } from '@/lib/utils/date-locale'
import { statusKey } from '@/lib/utils/sources-batch'

type Change = { created?: string; changed_ranges?: number; old_length?: number; new_length?: number }

/** Where a source came from, when it was last checked, and its recent changes. */
export function SourceSyncPanel({ sourceId }: { sourceId: string }) {
  const { t, language } = useTranslation()
  const { data: sync } = useSourceSyncStatus(sourceId)
  const check = useCheckSourceUpdates(sourceId)

  // Uploads and pasted text have no origin to check: nothing to show.
  if (!sync || (!sync.origin_kind && !sync.can_check)) return null

  const originKey = statusKey(sync.origin_kind)
  const checkKey = statusKey(sync.check_status)
  const changes = (sync.changes ?? []) as Change[]

  return (
    <section className="space-y-3 rounded-md border border-border p-4" data-testid="source-sync-panel">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold">{t('sourcesBatch.syncPanelTitle')}</h3>
        {sync.can_check && (
          <Button size="sm" variant="outline" onClick={() => check.mutate()} disabled={check.isPending}>
            {check.isPending ? (
              <Loader2 className="mr-2 h-4 w-4 animate-spin" />
            ) : (
              <RefreshCw className="mr-2 h-4 w-4" />
            )}
            {t('sourcesBatch.checkForUpdates')}
          </Button>
        )}
      </div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
        {sync.origin_kind && (
          <>
            <dt className="text-muted-foreground">{t('sourcesBatch.origin')}</dt>
            <dd>{originKey ? t(originKey) : sync.origin_kind}</dd>
          </>
        )}
        <dt className="text-muted-foreground">{t('sourcesBatch.lastChecked')}</dt>
        <dd>
          {sync.last_checked_at ? formatDateTime(sync.last_checked_at, language) : t('sourcesBatch.neverChecked')}
          {sync.check_status && (
            <Badge
              className="ml-2"
              variant={sync.check_status === 'error' ? 'destructive' : 'secondary'}
            >
              {checkKey ? t(checkKey) : sync.check_status}
            </Badge>
          )}
        </dd>
        {sync.content_changed_at && (
          <>
            <dt className="text-muted-foreground">{t('sourcesBatch.contentChanged')}</dt>
            <dd>{formatDateTime(sync.content_changed_at, language)}</dd>
          </>
        )}
      </dl>
      {changes.length > 0 && (
        <div className="space-y-1">
          <p className="text-xs font-medium text-muted-foreground">{t('sourcesBatch.recentChanges')}</p>
          <ul className="space-y-0.5 text-xs text-muted-foreground">
            {changes.map((change, index) => (
              <li key={`${change.created ?? ''}-${index}`}>
                {formatDateTime(change.created, language)}:{' '}
                {t('sourcesBatch.changeSummary', {
                  ranges: change.changed_ranges ?? 0,
                  from: change.old_length ?? 0,
                  to: change.new_length ?? 0,
                })}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  )
}
