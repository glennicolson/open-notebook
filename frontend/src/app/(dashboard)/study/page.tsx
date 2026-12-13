'use client'

import { Suspense, useState } from 'react'
import { useSearchParams } from 'next/navigation'
import { ArrowLeft, Download, Flame, GraduationCap, Layers } from 'lucide-react'

import { EmptyState } from '@/components/common/EmptyState'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { AppShell } from '@/components/layout/AppShell'
import { CardManager } from '@/components/study/CardManager'
import { ReviewSession } from '@/components/study/ReviewSession'
import { StudyStatsPanel } from '@/components/study/StudyStatsPanel'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { useExportCards, useStudySummary } from '@/lib/hooks/use-study'
import { useTranslation } from '@/lib/hooks/use-translation'

type View =
  | { mode: 'overview' }
  | { mode: 'review'; notebookId?: string }
  | { mode: 'cards'; notebookId: string; name: string }

function StudyContent() {
  const { t } = useTranslation()
  const searchParams = useSearchParams()
  const linked = searchParams?.get('notebook') || undefined
  // A link from a flashcard deck opens that notebook's session directly.
  const [view, setView] = useState<View>(linked ? { mode: 'review', notebookId: linked } : { mode: 'overview' })
  const { data: summary, isLoading } = useStudySummary()
  const exportCards = useExportCards()
  const overview = () => setView({ mode: 'overview' })

  if (view.mode === 'review') {
    return <ReviewSession key={view.notebookId ?? 'all'} notebookId={view.notebookId} onExit={overview} />
  }

  if (view.mode === 'cards') {
    return (
      <div className="max-w-4xl space-y-4">
        <Button variant="ghost" size="sm" onClick={overview}>
          <ArrowLeft className="mr-2 size-4" />
          {t('study.backToOverview')}
        </Button>
        <h2 className="font-display text-xl font-semibold">{view.name}</h2>
        <CardManager notebookId={view.notebookId} />
      </div>
    )
  }

  if (isLoading || !summary) {
    return (
      <div className="flex justify-center py-12">
        <LoadingSpinner size="lg" />
      </div>
    )
  }

  if (summary.total === 0) {
    return <EmptyState icon={GraduationCap} title={t('study.emptyTitle')} description={t('study.emptyDesc')} />
  }

  // New cards are rationed per day; everything due counts in full.
  const available = (due: number, fresh: number) => due + Math.min(fresh, summary.new_left_today)
  const tiles = [
    { label: t('study.dueNow'), value: summary.due, icon: Layers },
    { label: t('study.newCards'), value: summary.new, icon: GraduationCap },
    { label: t('study.reviewedToday'), value: summary.reviewed_today, icon: Layers },
    { label: t('study.streak'), value: t('study.streakDays', { count: summary.streak }), icon: Flame },
  ]

  return (
    <div className="max-w-5xl space-y-6">
      <dl className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {tiles.map(tile => (
          <div key={tile.label} className="rounded-lg border border-border bg-card px-4 py-3">
            <dt className="flex items-center gap-2 text-xs text-muted-foreground">
              <tile.icon className="size-3.5" aria-hidden="true" />
              {tile.label}
            </dt>
            <dd className="mt-1 font-display text-2xl font-semibold">{tile.value}</dd>
          </div>
        ))}
      </dl>

      <Button size="lg" disabled={available(summary.due, summary.new) === 0} onClick={() => setView({ mode: 'review' })}>
        <GraduationCap className="mr-2 size-5" />
        {t('study.studyAll')}
      </Button>

      <div className="overflow-x-auto rounded-lg border border-border">
        <table className="w-full text-sm">
          <thead className="bg-muted text-left text-xs uppercase tracking-wide text-muted-foreground">
            <tr>
              <th scope="col" className="px-4 py-2 font-semibold">{t('common.notebook')}</th>
              <th scope="col" className="px-4 py-2 text-right font-semibold">{t('study.dueNow')}</th>
              <th scope="col" className="px-4 py-2 text-right font-semibold">{t('study.newCards')}</th>
              <th scope="col" className="px-4 py-2 text-right font-semibold">{t('study.totalCards')}</th>
              <th scope="col" className="px-4 py-2"><span className="sr-only">{t('common.actions')}</span></th>
            </tr>
          </thead>
          <tbody>
            {summary.notebooks.map(notebook => (
              <tr key={notebook.notebook_id} className="border-t border-border">
                <th scope="row" className="px-4 py-2 text-left font-medium">{notebook.name}</th>
                <td className="px-4 py-2 text-right font-mono">{notebook.due}</td>
                <td className="px-4 py-2 text-right font-mono">{notebook.new}</td>
                <td className="px-4 py-2 text-right font-mono">{notebook.total}</td>
                <td className="px-4 py-2">
                  <div className="flex justify-end gap-2">
                    <Button
                      size="sm"
                      disabled={available(notebook.due, notebook.new) === 0}
                      onClick={() => setView({ mode: 'review', notebookId: notebook.notebook_id })}
                    >
                      {t('study.studyNow')}
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => setView({ mode: 'cards', notebookId: notebook.notebook_id, name: notebook.name })}
                    >
                      {t('study.manageCards')}
                    </Button>
                    <DropdownMenu>
                      <DropdownMenuTrigger asChild>
                        <Button size="sm" variant="outline" disabled={exportCards.isPending} aria-label={t('study.exportDeck')}>
                          <Download className="size-4" />
                        </Button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="end">
                        <DropdownMenuItem onClick={() => exportCards.mutate({ notebookId: notebook.notebook_id, format: 'apkg' })}>
                          {t('study.exportAnki')}
                        </DropdownMenuItem>
                        <DropdownMenuItem onClick={() => exportCards.mutate({ notebookId: notebook.notebook_id, format: 'csv' })}>
                          {t('study.exportCsv')}
                        </DropdownMenuItem>
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <StudyStatsPanel />
    </div>
  )
}

export default function StudyPage() {
  const { t } = useTranslation()
  return (
    <AppShell>
      <div className="flex-1 overflow-y-auto">
        <div className="space-y-6 p-6">
          <div>
            <h1 className="font-display text-2xl font-bold tracking-tight">{t('study.title')}</h1>
            <p className="mt-1 max-w-3xl text-muted-foreground">{t('study.desc')}</p>
          </div>
          {/* useSearchParams needs a Suspense boundary in a prerendered route. */}
          <Suspense fallback={<LoadingSpinner size="lg" />}>
            <StudyContent />
          </Suspense>
        </div>
      </div>
    </AppShell>
  )
}
