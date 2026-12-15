'use client'

import { useState } from 'react'
import { ChevronRight, ExternalLink, Loader2, Play, Square, Trash2 } from 'lucide-react'

import { formatWhen } from '@/components/agents/shared'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { Label } from '@/components/ui/label'
import { MarkdownRenderer } from '@/components/ui/markdown-renderer'
import { Textarea } from '@/components/ui/textarea'
import { cn } from '@/lib/utils'
import type { ResearchRun } from '@/lib/api/agents'
import {
  ACTIVE_RESEARCH_STATUSES,
  useAddResearchSources,
  useCancelResearch,
  useDeleteResearch,
  useResearchRun,
  useResearchRuns,
  useStartResearch,
} from '@/lib/hooks/use-agents'
import { useTranslation } from '@/lib/hooks/use-translation'
import { cleanConfig, DEFAULT_RESEARCH_CONFIG, ResearchConfigFields } from './ResearchConfigFields'

export function ResearchStatusBadge({ status }: { status: string }) {
  const { t } = useTranslation()
  const labels: Record<string, string> = {
    queued: t('agents.statusQueued'),
    running: t('agents.statusRunning'),
    cancelling: t('agents.statusCancelling'),
    completed: t('agents.statusCompleted'),
    failed: t('agents.statusFailed'),
    cancelled: t('agents.statusCancelled'),
  }
  const active = ACTIVE_RESEARCH_STATUSES.includes(status)
  return (
    <Badge variant={status === 'failed' ? 'destructive' : status === 'completed' ? 'secondary' : 'outline'}>
      {active ? <Loader2 className="animate-spin" /> : null}
      {labels[status] ?? status}
    </Badge>
  )
}

function StartForm({ notebookId, onStarted }: { notebookId: string; onStarted: (id: string) => void }) {
  const { t } = useTranslation()
  const start = useStartResearch()
  const [question, setQuestion] = useState('')
  const [config, setConfig] = useState(DEFAULT_RESEARCH_CONFIG)

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t('agents.newResearch')}</CardTitle>
        <CardDescription>{t('agents.newResearchDesc')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="space-y-1">
          <Label htmlFor="research-question">{t('agents.researchQuestion')}</Label>
          <Textarea
            id="research-question"
            rows={3}
            value={question}
            placeholder={t('agents.researchQuestionPlaceholder')}
            onChange={(event) => setQuestion(event.target.value)}
          />
        </div>
        <Collapsible>
          <CollapsibleTrigger className="group flex items-center gap-1 text-sm text-muted-foreground">
            <ChevronRight className="h-4 w-4 transition-transform group-data-[state=open]:rotate-90" />
            {t('agents.researchOptions')}
          </CollapsibleTrigger>
          <CollapsibleContent className="pt-3">
            <ResearchConfigFields idPrefix="research-start" value={config} onChange={setConfig} />
          </CollapsibleContent>
        </Collapsible>
        <Button
          disabled={!question.trim() || start.isPending}
          onClick={() =>
            start.mutate(
              { notebookId, payload: { question: question.trim(), config: cleanConfig(config) } },
              {
                onSuccess: (run) => {
                  setQuestion('')
                  onStarted(run.id)
                },
              }
            )
          }
        >
          {start.isPending ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <Play className="mr-2 h-4 w-4" />}
          {t('agents.startResearch')}
        </Button>
      </CardContent>
    </Card>
  )
}

function RunDetail({ runId }: { runId: string }) {
  const { t } = useTranslation()
  const { data: run } = useResearchRun(runId)
  const cancel = useCancelResearch()
  const addSources = useAddResearchSources()
  const [picked, setPicked] = useState<string[]>([])
  const [addResult, setAddResult] = useState('')

  if (!run) return <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />

  const active = ACTIVE_RESEARCH_STATUSES.includes(run.status)
  const webPages = (run.pages ?? []).filter((page) => page.kind === 'web')
  const libraryPages = (run.pages ?? []).filter((page) => page.kind !== 'web')

  return (
    <Card>
      <CardHeader className="flex flex-row items-start justify-between gap-4 space-y-0">
        <div className="min-w-0 space-y-1.5">
          <CardTitle className="break-words">{run.question}</CardTitle>
          <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            <ResearchStatusBadge status={run.status} />
            <span>{formatWhen(run.started_at || run.created)}</span>
            <span>{t('agents.pagesRead', { count: run.page_count })}</span>
          </div>
        </div>
        {active ? (
          <Button
            variant="outline"
            size="sm"
            disabled={run.status === 'cancelling' || cancel.isPending}
            onClick={() => cancel.mutate(run.id)}
          >
            <Square className="mr-2 h-4 w-4" />
            {t('common.cancel')}
          </Button>
        ) : null}
      </CardHeader>
      <CardContent className="space-y-4">
        {run.error ? <p className="rounded-md bg-destructive-tint p-2 text-sm text-destructive">{run.error}</p> : null}

        {run.plan.length ? (
          <div className="space-y-1">
            <p className="text-sm font-medium">{t('agents.plan')}</p>
            <ol className="list-decimal space-y-0.5 pl-5 text-sm">
              {run.plan.map((item, index) => (
                <li key={index}>{item}</li>
              ))}
            </ol>
          </div>
        ) : null}

        <Collapsible defaultOpen={active}>
          <CollapsibleTrigger className="group flex items-center gap-1 text-sm font-medium">
            <ChevronRight className="h-4 w-4 transition-transform group-data-[state=open]:rotate-90" />
            {t('agents.progress', { count: (run.steps ?? []).length })}
          </CollapsibleTrigger>
          <CollapsibleContent>
            <ul className="mt-2 max-h-64 space-y-1 overflow-y-auto text-xs">
              {(run.steps ?? []).map((step, index) => (
                <li key={index} className="flex gap-2">
                  <span className="w-20 flex-shrink-0 text-muted-foreground">{step.stage}</span>
                  <span className="break-words">{step.message}</span>
                </li>
              ))}
            </ul>
          </CollapsibleContent>
        </Collapsible>

        {run.report ? (
          <div className="space-y-1 border-t pt-3">
            <p className="text-sm font-medium">
              {t('agents.report')}
              {run.report_note_id ? (
                <span className="ml-2 text-xs font-normal text-muted-foreground">{t('agents.reportSaved')}</span>
              ) : null}
            </p>
            <div className="text-sm">
              <MarkdownRenderer>{run.report}</MarkdownRenderer>
            </div>
          </div>
        ) : null}

        {webPages.length ? (
          <div className="space-y-2 border-t pt-3">
            <div className="flex flex-wrap items-center gap-2">
              <p className="flex-1 text-sm font-medium">{t('agents.webPages')}</p>
              <Button
                size="sm"
                disabled={!picked.length || addSources.isPending}
                onClick={() =>
                  addSources.mutate(
                    { id: run.id, urls: picked },
                    {
                      onSuccess: (result) => {
                        setPicked([])
                        setAddResult(t('agents.addSourcesResult', { added: result.added.length, skipped: result.skipped.length }))
                      },
                    }
                  )
                }
              >
                {t('agents.addAsSources', { count: picked.length })}
              </Button>
            </div>
            {addResult ? <p className="text-xs text-muted-foreground">{addResult}</p> : null}
            <ul className="space-y-2">
              {webPages.map((page) => (
                <li key={page.id} className="flex items-start gap-2 text-sm">
                  <Checkbox
                    className="mt-0.5"
                    aria-label={t('agents.pickPage', { title: page.title })}
                    disabled={!!page.added_source_id}
                    checked={!!page.added_source_id || picked.includes(page.url)}
                    onCheckedChange={(checked) =>
                      setPicked(checked === true ? [...picked, page.url] : picked.filter((url) => url !== page.url))
                    }
                  />
                  <div className="min-w-0 flex-1">
                    <a href={page.url} target="_blank" rel="noreferrer noopener" className="inline-flex items-center gap-1 font-medium hover:underline">
                      <span className="truncate">{page.title || page.url}</span>
                      <ExternalLink className="h-3 w-3 flex-shrink-0" />
                    </a>
                    {page.added_source_id ? (
                      <Badge variant="secondary" className="ml-2">{t('agents.alreadyAdded')}</Badge>
                    ) : null}
                    {page.notes || page.snippet ? (
                      <p className="line-clamp-2 text-xs text-muted-foreground">{page.notes || page.snippet}</p>
                    ) : null}
                  </div>
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        {libraryPages.length ? (
          <div className="space-y-1 border-t pt-3">
            <p className="text-sm font-medium">{t('agents.libraryPages')}</p>
            <ul className="space-y-1 text-sm">
              {libraryPages.map((page) => (
                <li key={page.id} className="truncate">{page.title}</li>
              ))}
            </ul>
          </div>
        ) : null}
      </CardContent>
    </Card>
  )
}

export function ResearchRuns({ notebookId }: { notebookId: string }) {
  const { t } = useTranslation()
  const { data: runs = [], isLoading } = useResearchRuns(notebookId)
  const remove = useDeleteResearch()
  const [selected, setSelected] = useState<string | null>(null)
  const [deleting, setDeleting] = useState<ResearchRun | null>(null)

  return (
    <div className="grid gap-4 lg:grid-cols-[20rem_1fr]">
      <div className="space-y-2">
        {!isLoading && runs.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t('agents.noResearch')}</p>
        ) : null}
        {runs.map((run) => (
          <div
            key={run.id}
            className={cn('group flex items-center gap-2 rounded-md border px-3 py-2 hover:bg-accent', selected === run.id && 'bg-accent')}
          >
            <button type="button" className="min-w-0 flex-1 text-left" onClick={() => setSelected(run.id)}>
              <div className="truncate text-sm font-medium">{run.question}</div>
              <div className="mt-1 flex items-center gap-2 text-xs text-muted-foreground">
                <ResearchStatusBadge status={run.status} />
                <span className="truncate">{formatWhen(run.created)}</span>
              </div>
            </button>
            <Button variant="ghost" size="icon" className="h-7 w-7" aria-label={t('common.delete')} onClick={() => setDeleting(run)}>
              <Trash2 className="h-4 w-4 text-destructive" />
            </Button>
          </div>
        ))}
      </div>
      <div className="min-w-0 space-y-4">
        <StartForm notebookId={notebookId} onStarted={setSelected} />
        {selected ? <RunDetail key={selected} runId={selected} /> : null}
      </div>
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(open) => !open && setDeleting(null)}
        title={t('agents.deleteResearchTitle')}
        description={t('agents.deleteResearchDesc')}
        confirmText={t('common.delete')}
        confirmVariant="destructive"
        isLoading={remove.isPending}
        onConfirm={() =>
          deleting &&
          remove.mutate(deleting.id, {
            onSettled: () => {
              if (selected === deleting.id) setSelected(null)
              setDeleting(null)
            },
          })
        }
      />
    </div>
  )
}
