'use client'

import { useMemo, useState } from 'react'
import { AlertTriangle, CheckCircle2, ExternalLink, Loader2, Search, Sparkles } from 'lucide-react'

import { Alert, AlertDescription } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import {
  useAddDiscoveryCandidates,
  useDiscoveryProviders,
  useDiscoveryRun,
  useDiscoveryRuns,
  useStartDiscovery,
} from '@/lib/hooks/use-living'
import { useTranslation } from '@/lib/hooks/use-translation'
import { ACTIVE_DISCOVERY_STATUSES, ACTIVE_REPORT_STATUSES } from '@/lib/types/living'

interface DiscoverSourcesDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  notebookId: string
}

export function DiscoverSourcesDialog({ open, onOpenChange, notebookId }: DiscoverSourcesDialogProps) {
  const { t } = useTranslation()
  const [question, setQuestion] = useState('')
  const [chosenProviders, setChosenProviders] = useState<string[] | null>(null)
  const [suggestQueries, setSuggestQueries] = useState(false)
  const [runId, setRunId] = useState<string | null>(null)
  const [selected, setSelected] = useState<string[]>([])
  const [writeReport, setWriteReport] = useState(false)

  const { data: providers = [] } = useDiscoveryProviders(open)
  const { data: runs = [] } = useDiscoveryRuns(notebookId, open)
  const { data: run } = useDiscoveryRun(open ? runId : null)
  const startDiscovery = useStartDiscovery(notebookId)
  const addCandidates = useAddDiscoveryCandidates(notebookId)

  // Until the user changes the selection, use the providers enabled in
  // Settings that are ready to use.
  const activeProviders = useMemo(
    () =>
      chosenProviders ??
      providers.filter((provider) => provider.enabled && provider.configured).map((provider) => provider.name),
    [chosenProviders, providers]
  )
  const providerLabels = useMemo(
    () => Object.fromEntries(providers.map((provider) => [provider.name, provider.label])),
    [providers]
  )

  // A different run means a different result list: start with nothing ticked.
  const showRun = (id: string) => {
    setRunId(id)
    setSelected([])
  }

  const searching = !!run && ACTIVE_DISCOVERY_STATUSES.includes(run.status)
  const reporting = !!run && ACTIVE_REPORT_STATUSES.includes(run.report_status ?? '')
  const candidates = run?.candidates ?? []
  const selectable = candidates.filter((candidate) => !candidate.added_source_id)

  const toggleProvider = (name: string, checked: boolean) => {
    const next = checked ? [...activeProviders, name] : activeProviders.filter((item) => item !== name)
    setChosenProviders(Array.from(new Set(next)))
  }

  const toggleCandidate = (url: string, checked: boolean) => {
    setSelected((current) => (checked ? [...current, url] : current.filter((item) => item !== url)))
  }

  const handleSearch = () => {
    startDiscovery.mutate(
      { question: question.trim(), providers: activeProviders, suggest_queries: suggestQueries },
      { onSuccess: (created) => showRun(created.id) }
    )
  }

  const handleAdd = () => {
    if (!runId || selected.length === 0) return
    addCandidates.mutate(
      { runId, urls: selected, writeReport },
      { onSuccess: () => setSelected([]) }
    )
  }

  const progressText = () => {
    if (!run) return ''
    const { stage, done, total } = run.progress ?? {}
    if (stage === 'queries') return t('discovery.progressQueries')
    if (stage === 'searching' && total) return t('discovery.progressSearching', { done: done ?? 0, total })
    if (stage === 'ranking') return t('discovery.progressRanking')
    return t('discovery.progressQueued')
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-3xl max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Search className="h-5 w-5" />
            {t('discovery.title')}
          </DialogTitle>
          <DialogDescription>{t('discovery.description')}</DialogDescription>
        </DialogHeader>

        <div className="space-y-4">
          <div className="space-y-1">
            <Label htmlFor="discovery-question">{t('discovery.questionLabel')}</Label>
            <Textarea
              id="discovery-question"
              rows={2}
              maxLength={1000}
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              placeholder={t('discovery.questionPlaceholder')}
            />
          </div>

          <fieldset className="space-y-2">
            <legend className="text-sm font-medium">{t('discovery.providersLabel')}</legend>
            <div className="grid gap-2 sm:grid-cols-2">
              {providers.map((provider) => (
                <div key={provider.name} className="flex items-start gap-2">
                  <Checkbox
                    id={`discovery-provider-${provider.name}`}
                    checked={activeProviders.includes(provider.name)}
                    disabled={!provider.configured}
                    onCheckedChange={(checked) => toggleProvider(provider.name, checked === true)}
                  />
                  <div className="space-y-0.5">
                    <Label htmlFor={`discovery-provider-${provider.name}`}>{provider.label}</Label>
                    <p className="text-xs text-muted-foreground">
                      {provider.configured ? provider.description : t('discovery.providerNeedsSetup')}
                    </p>
                  </div>
                </div>
              ))}
            </div>
            <p className="text-xs text-muted-foreground">{t('discovery.privacyNote')}</p>
          </fieldset>

          <div className="flex items-start gap-2">
            <Checkbox
              id="discovery-suggest"
              checked={suggestQueries}
              onCheckedChange={(checked) => setSuggestQueries(checked === true)}
            />
            <div className="space-y-0.5">
              <Label htmlFor="discovery-suggest" className="flex items-center gap-1">
                <Sparkles className="h-3.5 w-3.5 text-teal" />
                {t('discovery.suggestQueries')}
              </Label>
              <p className="text-xs text-muted-foreground">{t('discovery.suggestQueriesHint')}</p>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2">
            {runs.length > 0 ? (
              <Select value={runId ?? ''} onValueChange={showRun}>
                <SelectTrigger className="w-64" aria-label={t('discovery.previousSearches')}>
                  <SelectValue placeholder={t('discovery.previousSearches')} />
                </SelectTrigger>
                <SelectContent>
                  {runs.map((item) => (
                    <SelectItem key={item.id} value={item.id}>
                      {item.question.length > 48 ? `${item.question.slice(0, 48)}…` : item.question}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            ) : (
              <span />
            )}
            <Button
              onClick={handleSearch}
              disabled={
                !question.trim() || activeProviders.length === 0 || startDiscovery.isPending || searching
              }
            >
              {startDiscovery.isPending || searching ? (
                <Loader2 className="h-4 w-4 mr-2 animate-spin" />
              ) : (
                <Search className="h-4 w-4 mr-2" />
              )}
              {t('discovery.search')}
            </Button>
          </div>

          {searching ? (
            <p className="flex items-center gap-2 text-sm text-muted-foreground" role="status">
              <Loader2 className="h-4 w-4 animate-spin" />
              {progressText()}
            </p>
          ) : null}

          {run?.status === 'failed' ? (
            <Alert variant="destructive">
              <AlertTriangle className="h-4 w-4" />
              <AlertDescription>{run.error || t('discovery.failed')}</AlertDescription>
            </Alert>
          ) : null}

          {run && run.warnings.length > 0 ? (
            <Alert className="bg-warn-tint text-warn border-warn/30">
              <AlertTriangle className="h-4 w-4" />
              <AlertDescription>
                <ul className="list-disc pl-4">
                  {run.warnings.map((warning) => (
                    <li key={warning}>{warning}</li>
                  ))}
                </ul>
              </AlertDescription>
            </Alert>
          ) : null}

          {run?.status === 'completed' ? (
            <div className="space-y-3">
              {run.queries.length > 0 && run.suggest_queries ? (
                <p className="text-xs text-muted-foreground">
                  {t('discovery.queriesUsed')}: {run.queries.join(' · ')}
                </p>
              ) : null}
              <div className="flex items-center justify-between gap-2">
                <p className="text-sm font-medium">
                  {t('discovery.resultsCount', { n: candidates.length })}
                  {run.progress?.already_in_notebook
                    ? ` · ${t('discovery.alreadyInNotebook', { n: run.progress.already_in_notebook })}`
                    : ''}
                </p>
                {selectable.length > 0 ? (
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() =>
                      setSelected(
                        selected.length === selectable.length ? [] : selectable.map((candidate) => candidate.url)
                      )
                    }
                  >
                    {selected.length === selectable.length ? t('discovery.selectNone') : t('discovery.selectAll')}
                  </Button>
                ) : null}
              </div>

              {candidates.length === 0 ? (
                <p className="text-sm text-muted-foreground">{t('discovery.noResults')}</p>
              ) : (
                <ul className="space-y-2">
                  {candidates.map((candidate) => {
                    const added = !!candidate.added_source_id
                    return (
                      <li key={candidate.url} className="flex gap-3 rounded-md border p-3" data-testid="discovery-candidate">
                        <Checkbox
                          className="mt-1"
                          aria-label={candidate.title}
                          checked={added || selected.includes(candidate.url)}
                          disabled={added}
                          onCheckedChange={(checked) => toggleCandidate(candidate.url, checked === true)}
                        />
                        <div className="min-w-0 space-y-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-medium">{candidate.title}</span>
                            <Badge variant="outline">{providerLabels[candidate.provider] ?? candidate.provider}</Badge>
                            {candidate.date ? (
                              <span className="text-xs text-muted-foreground">{candidate.date}</span>
                            ) : null}
                            {added ? (
                              <Badge variant="secondary">
                                <CheckCircle2 className="h-3 w-3 mr-1" />
                                {t('discovery.added')}
                              </Badge>
                            ) : null}
                          </div>
                          {candidate.authors ? (
                            <p className="text-xs text-muted-foreground">{candidate.authors}</p>
                          ) : null}
                          {candidate.snippet ? (
                            <p className="text-sm text-muted-foreground line-clamp-3">{candidate.snippet}</p>
                          ) : null}
                          <a
                            href={candidate.url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-center gap-1 text-xs text-primary hover:underline break-all"
                          >
                            <ExternalLink className="h-3 w-3 shrink-0" />
                            {candidate.url}
                          </a>
                        </div>
                      </li>
                    )
                  })}
                </ul>
              )}
            </div>
          ) : null}

          {run?.report_status ? (
            <p
              className={
                run.report_status === 'failed' ? 'text-sm text-destructive' : 'text-sm text-muted-foreground'
              }
              role="status"
            >
              {reporting ? <Loader2 className="inline h-4 w-4 mr-2 animate-spin" /> : null}
              {run.report_status === 'completed'
                ? t('discovery.reportReady')
                : run.report_status === 'failed'
                  ? `${t('discovery.reportFailed')} ${run.report_error ?? ''}`
                  : run.report_status === 'writing'
                    ? t('discovery.reportWriting')
                    : t('discovery.reportWaiting')}
            </p>
          ) : null}
        </div>

        {run?.status === 'completed' && selectable.length > 0 ? (
          <DialogFooter className="flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex items-start gap-2">
              <Checkbox
                id="discovery-report"
                checked={writeReport}
                onCheckedChange={(checked) => setWriteReport(checked === true)}
              />
              <div className="space-y-0.5">
                <Label htmlFor="discovery-report">{t('discovery.writeReport')}</Label>
                <p className="text-xs text-muted-foreground">{t('discovery.writeReportHint')}</p>
              </div>
            </div>
            <Button onClick={handleAdd} disabled={selected.length === 0 || addCandidates.isPending}>
              {addCandidates.isPending ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : null}
              {t('discovery.addSelected', { n: selected.length })}
            </Button>
          </DialogFooter>
        ) : null}
      </DialogContent>
    </Dialog>
  )
}
