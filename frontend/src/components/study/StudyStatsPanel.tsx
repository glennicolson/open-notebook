'use client'

import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { useStudyStats } from '@/lib/hooks/use-study'
import { useTranslation } from '@/lib/hooks/use-translation'

/** Reviews per day for the last 30 days, with retention over the same period. */
export function StudyStatsPanel({ notebookId }: { notebookId?: string }) {
  const { t } = useTranslation()
  const { data: stats } = useStudyStats(notebookId)
  if (!stats) return null
  const peak = Math.max(1, ...stats.daily.map(day => day.reviews))

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-base">{t('study.statsTitle')}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <dl className="flex flex-wrap gap-x-8 gap-y-2 text-sm">
          <div>
            <dt className="text-muted-foreground">{t('study.totalReviews')}</dt>
            <dd className="font-display text-xl font-semibold">{stats.total_reviews}</dd>
          </div>
          <div>
            <dt className="text-muted-foreground">{t('study.retention')}</dt>
            <dd className="font-display text-xl font-semibold" data-testid="retention">
              {stats.retention === null ? t('study.retentionNone') : `${Math.round(stats.retention * 100)}%`}
            </dd>
          </div>
        </dl>
        {stats.total_reviews === 0 ? (
          <p className="text-sm text-muted-foreground">{t('study.statsEmpty')}</p>
        ) : (
          <table className="w-full border-separate border-spacing-x-0.5" aria-label={t('study.dailyReviews')}>
            <tbody>
              <tr className="h-24 align-bottom">
                {stats.daily.map(day => (
                  <td key={day.day} className="p-0 align-bottom" title={`${day.day}: ${day.reviews}`}>
                    <span className="sr-only">{`${day.day}: ${day.reviews}`}</span>
                    <div
                      aria-hidden="true"
                      className={day.reviews ? 'rounded-t-sm bg-fern' : 'rounded-t-sm bg-border'}
                      style={{ height: day.reviews ? `${Math.max(6, (day.reviews / peak) * 96)}px` : '2px' }}
                    />
                  </td>
                ))}
              </tr>
            </tbody>
          </table>
        )}
      </CardContent>
    </Card>
  )
}
