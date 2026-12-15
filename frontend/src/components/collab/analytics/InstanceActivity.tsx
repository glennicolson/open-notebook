'use client'

import Link from 'next/link'
import { useState } from 'react'

import { DAY_CHOICES, DayBars, StatTile } from '@/components/collab/analytics/DayBars'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { useInstanceActivity } from '@/lib/hooks/use-shared-library'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { DayCount } from '@/lib/types/shared-library'
import { getApiErrorMessage } from '@/lib/utils/error-handler'

function Trend({ title, days }: { title: string; days: DayCount[] }) {
  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="text-sm font-semibold">{title}</CardTitle>
      </CardHeader>
      <CardContent>
        <DayBars days={days} label={title} />
      </CardContent>
    </Card>
  )
}

/** Instance-wide activity for admins: counts by day, never per visitor. */
export function InstanceActivity() {
  const { t } = useTranslation()
  const [days, setDays] = useState<number>(30)
  const { data, isLoading, error } = useInstanceActivity(days)

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-3xl text-sm text-muted-foreground">{t('collab.analytics.adminIntro')}</p>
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
        <LoadingSpinner />
      ) : error ? (
        <p className="text-sm text-destructive">{getApiErrorMessage(error, (key) => t(key))}</p>
      ) : data ? (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <StatTile label={t('collab.analytics.views')} value={data.totals.views} />
            <StatTile label={t('collab.analytics.activeUsers')} value={data.totals.active_users} />
            <StatTile label={t('collab.analytics.comments')} value={data.totals.comments} />
            <StatTile label={t('collab.analytics.newNotebooks')} value={data.totals.new_notebooks} />
            <StatTile label={t('collab.analytics.kindShareLink')} value={data.totals.share_link_views} />
            <StatTile label={t('collab.analytics.kindWidget')} value={data.totals.widget_views} />
            <StatTile label={t('collab.analytics.kindGallery')} value={data.totals.gallery_views} />
            <StatTile label={t('collab.analytics.visitors')} value={data.totals.visitors} />
          </div>

          <div className="grid gap-4 md:grid-cols-2">
            <Trend title={t('collab.analytics.viewsByDay')} days={data.views_by_day} />
            <Trend title={t('collab.analytics.activeUsersByDay')} days={data.active_users_by_day} />
            <Trend title={t('collab.analytics.commentsByDay')} days={data.comments_by_day} />
            <Trend title={t('collab.analytics.newNotebooksByDay')} days={data.new_notebooks_by_day} />
          </div>

          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="text-sm font-semibold">{t('collab.analytics.topNotebooks')}</CardTitle>
            </CardHeader>
            <CardContent>
              {data.top_notebooks.length === 0 ? (
                <p className="text-sm text-muted-foreground">{t('collab.analytics.noActivity')}</p>
              ) : (
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-left text-xs text-muted-foreground">
                      <th className="py-1 font-normal">{t('collab.analytics.notebook')}</th>
                      <th className="py-1 text-right font-normal">{t('collab.analytics.views')}</th>
                      <th className="py-1 text-right font-normal">{t('collab.analytics.comments')}</th>
                      <th className="py-1 text-right font-normal">{t('collab.analytics.visitors')}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y">
                    {data.top_notebooks.map((nb) => (
                      <tr key={nb.notebook_id}>
                        <td className="max-w-0 truncate py-1.5">
                          <Link href={`/notebooks/${encodeURIComponent(nb.notebook_id)}`} className="hover:underline">
                            {nb.name || nb.notebook_id}
                          </Link>
                        </td>
                        <td className="py-1.5 text-right tabular-nums">{nb.views}</td>
                        <td className="py-1.5 text-right tabular-nums">{nb.comments}</td>
                        <td className="py-1.5 text-right tabular-nums">{nb.visitors}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </CardContent>
          </Card>
        </>
      ) : null}
    </div>
  )
}
