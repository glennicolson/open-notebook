'use client'

import { useMemo, useState } from 'react'
import {
  AlertTriangle,
  FolderOpen,
  Library,
  Loader2,
  Pause,
  Play,
  Plus,
  RefreshCw,
  Rss,
  Trash2,
} from 'lucide-react'

import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import {
  useBriefing,
  useBriefingMutations,
  useWatcherMutations,
  useWatcherOptions,
  useWatchers,
} from '@/lib/hooks/use-living'
import { useTranslation } from '@/lib/hooks/use-translation'
import { BriefingInput, Watcher, WatcherInput, WatcherKind } from '@/lib/types/living'

interface FeedsBriefingsDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  notebookId: string
}

const INTERVALS = [15, 60, 360, 1440] as const
const KIND_ICONS = { rss: Rss, folder: FolderOpen, zotero: Library }

const EMPTY_FORM = {
  kind: 'rss' as WatcherKind,
  name: '',
  url: '',
  path: '',
  libraryType: 'user' as 'user' | 'group',
  libraryId: '',
  collectionKey: '',
  apiKey: '',
  interval: 60,
  maxItems: 10,
}

export function watcherTarget(watcher: Watcher): string {
  if (watcher.kind === 'rss') return watcher.config.url ?? ''
  if (watcher.kind === 'folder') return watcher.config.path ?? ''
  const library = `${watcher.config.library_type ?? 'user'} ${watcher.config.library_id ?? ''}`
  return watcher.config.collection_key ? `${library} / ${watcher.config.collection_key}` : library
}

export function FeedsBriefingsDialog({ open, onOpenChange, notebookId }: FeedsBriefingsDialogProps) {
  const { t, language } = useTranslation()
  const [tab, setTab] = useState<'feeds' | 'briefing'>('feeds')
  const [form, setForm] = useState(EMPTY_FORM)
  const [adding, setAdding] = useState(false)
  const [toDelete, setToDelete] = useState<Watcher | null>(null)

  const { data: options } = useWatcherOptions(open)
  const { data: watchers = [], isLoading } = useWatchers(notebookId, open)
  const { create, setPaused, run, remove } = useWatcherMutations(notebookId)

  const when = (value?: string | null) =>
    value ? new Date(value).toLocaleString(language) : t('livingNotebook.never')

  const intervalLabel = (minutes: number) => {
    if (minutes === 15) return t('livingNotebook.every15m')
    if (minutes === 60) return t('livingNotebook.everyHour')
    if (minutes === 360) return t('livingNotebook.every6h')
    if (minutes === 1440) return t('livingNotebook.everyDay')
    return t('livingNotebook.everyNMinutes', { n: minutes })
  }

  const canSubmit =
    form.name.trim().length > 0 &&
    ((form.kind === 'rss' && form.url.trim().length > 0) ||
      (form.kind === 'folder' && form.path.trim().length > 0) ||
      (form.kind === 'zotero' && form.libraryId.trim().length > 0 && form.apiKey.trim().length > 0))

  const submit = () => {
    const payload: WatcherInput = {
      kind: form.kind,
      name: form.name.trim(),
      interval_minutes: form.interval,
      max_items: form.maxItems,
    }
    if (form.kind === 'rss') payload.url = form.url.trim()
    if (form.kind === 'folder') payload.path = form.path.trim()
    if (form.kind === 'zotero') {
      payload.library_type = form.libraryType
      payload.library_id = form.libraryId.trim()
      if (form.collectionKey.trim()) payload.collection_key = form.collectionKey.trim()
      payload.api_key = form.apiKey.trim()
    }
    create.mutate(payload, {
      onSuccess: () => {
        setForm(EMPTY_FORM)
        setAdding(false)
      },
    })
  }

  const statusBadge = (watcher: Watcher) => {
    if (watcher.paused) return <Badge variant="outline">{t('livingNotebook.statusPaused')}</Badge>
    if (watcher.last_status === 'error')
      return <Badge variant="destructive">{t('livingNotebook.statusError')}</Badge>
    if (watcher.last_status === 'refused')
      return <Badge variant="destructive">{t('collab.jobs.statusRefused')}</Badge>
    if (watcher.last_status === 'partial')
      return <Badge className="bg-warn-tint text-warn border-warn/30">{t('livingNotebook.statusPartial')}</Badge>
    if (watcher.last_status === 'ok') return <Badge variant="secondary">{t('livingNotebook.statusOk')}</Badge>
    return <Badge variant="outline">{t('livingNotebook.statusNever')}</Badge>
  }

  return (
    <>
      <Dialog open={open} onOpenChange={onOpenChange}>
        <DialogContent className="sm:max-w-2xl max-h-[85vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>{t('livingNotebook.title')}</DialogTitle>
            <DialogDescription>{t('livingNotebook.description')}</DialogDescription>
          </DialogHeader>

          {options?.scheduler === 'off' ? (
            <Alert className="bg-warn-tint text-warn border-warn/30">
              <AlertTriangle className="h-4 w-4" />
              <AlertDescription>{t('livingNotebook.schedulerOff')}</AlertDescription>
            </Alert>
          ) : null}

          <Tabs value={tab} onValueChange={(value) => setTab(value as 'feeds' | 'briefing')}>
            <TabsList className="w-full">
              <TabsTrigger value="feeds">{t('livingNotebook.feedsTab')}</TabsTrigger>
              <TabsTrigger value="briefing">{t('livingNotebook.briefingTab')}</TabsTrigger>
            </TabsList>

            <TabsContent value="feeds" className="space-y-4">
              {isLoading ? (
                <div className="flex items-center gap-2 text-sm text-muted-foreground">
                  <Loader2 className="h-4 w-4 animate-spin" />
                  {t('common.loading')}
                </div>
              ) : watchers.length === 0 ? (
                <p className="text-sm text-muted-foreground">{t('livingNotebook.noFeeds')}</p>
              ) : (
                <ul className="space-y-3">
                  {watchers.map((watcher) => {
                    const Icon = KIND_ICONS[watcher.kind] ?? Rss
                    return (
                      <li key={watcher.id} className="rounded-md border p-3 space-y-2" data-testid="watcher-row">
                        <div className="flex items-start justify-between gap-3">
                          <div className="min-w-0 space-y-1">
                            <div className="flex items-center gap-2">
                              <Icon className="h-4 w-4 shrink-0 text-muted-foreground" />
                              <span className="font-medium truncate">{watcher.name}</span>
                              {statusBadge(watcher)}
                            </div>
                            <p className="text-xs text-muted-foreground break-all">{watcherTarget(watcher)}</p>
                          </div>
                          <div className="flex shrink-0 gap-1">
                            <Button
                              size="sm"
                              variant="outline"
                              onClick={() => run.mutate(watcher.id)}
                              disabled={run.isPending}
                              aria-label={t('livingNotebook.runNow')}
                              title={t('livingNotebook.runNow')}
                            >
                              <RefreshCw className="h-4 w-4" />
                            </Button>
                            <Button
                              size="sm"
                              variant="outline"
                              onClick={() => setPaused.mutate({ id: watcher.id, paused: !watcher.paused })}
                              disabled={setPaused.isPending}
                              aria-label={watcher.paused ? t('livingNotebook.resume') : t('livingNotebook.pause')}
                              title={watcher.paused ? t('livingNotebook.resume') : t('livingNotebook.pause')}
                            >
                              {watcher.paused ? <Play className="h-4 w-4" /> : <Pause className="h-4 w-4" />}
                            </Button>
                            <Button
                              size="sm"
                              variant="outline"
                              className="text-destructive"
                              onClick={() => setToDelete(watcher)}
                              aria-label={t('common.delete')}
                              title={t('common.delete')}
                            >
                              <Trash2 className="h-4 w-4" />
                            </Button>
                          </div>
                        </div>
                        <p className="text-xs text-muted-foreground">
                          {intervalLabel(watcher.interval_minutes)} · {t('livingNotebook.lastRun', { when: when(watcher.last_run_at) })}
                          {' · '}
                          {t('livingNotebook.addedTotal', { n: watcher.total_added })}
                          {!watcher.paused && watcher.next_run_at
                            ? ` · ${t('livingNotebook.nextRun', { when: when(watcher.next_run_at) })}`
                            : ''}
                        </p>
                        {watcher.last_error ? (
                          <p
                            role="alert"
                            className={
                              watcher.last_status === 'ok'
                                ? 'text-xs text-muted-foreground'
                                : 'text-xs text-destructive'
                            }
                          >
                            {watcher.last_error}
                          </p>
                        ) : null}
                      </li>
                    )
                  })}
                </ul>
              )}

              {adding ? (
                <div className="rounded-md border p-3 space-y-3">
                  <div className="grid gap-3 sm:grid-cols-2">
                    <div className="space-y-1">
                      <Label htmlFor="watcher-kind">{t('livingNotebook.kindLabel')}</Label>
                      <Select
                        value={form.kind}
                        onValueChange={(value) => setForm({ ...form, kind: value as WatcherKind })}
                      >
                        <SelectTrigger id="watcher-kind" className="w-full">
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value="rss">{t('livingNotebook.kindRss')}</SelectItem>
                          <SelectItem value="folder">{t('livingNotebook.kindFolder')}</SelectItem>
                          <SelectItem value="zotero">{t('livingNotebook.kindZotero')}</SelectItem>
                        </SelectContent>
                      </Select>
                    </div>
                    <div className="space-y-1">
                      <Label htmlFor="watcher-name">{t('livingNotebook.nameLabel')}</Label>
                      <Input
                        id="watcher-name"
                        value={form.name}
                        onChange={(event) => setForm({ ...form, name: event.target.value })}
                        maxLength={120}
                      />
                    </div>
                  </div>

                  {form.kind === 'rss' ? (
                    <div className="space-y-1">
                      <Label htmlFor="watcher-url">{t('livingNotebook.urlLabel')}</Label>
                      <Input
                        id="watcher-url"
                        type="url"
                        placeholder="https://example.com/feed.xml"
                        value={form.url}
                        onChange={(event) => setForm({ ...form, url: event.target.value })}
                      />
                    </div>
                  ) : null}

                  {form.kind === 'folder' ? (
                    <div className="space-y-1">
                      <Label htmlFor="watcher-path">{t('livingNotebook.pathLabel')}</Label>
                      <Input
                        id="watcher-path"
                        value={form.path}
                        onChange={(event) => setForm({ ...form, path: event.target.value })}
                        disabled={options ? !options.folder_watching_enabled : false}
                      />
                      <p className="text-xs text-muted-foreground">
                        {options && !options.folder_watching_enabled
                          ? t('livingNotebook.folderDisabled')
                          : t('livingNotebook.pathHint', { dirs: (options?.watch_dirs ?? []).join(', ') })}
                      </p>
                    </div>
                  ) : null}

                  {form.kind === 'zotero' ? (
                    <div className="grid gap-3 sm:grid-cols-2">
                      <div className="space-y-1">
                        <Label htmlFor="watcher-library-type">{t('livingNotebook.libraryTypeLabel')}</Label>
                        <Select
                          value={form.libraryType}
                          onValueChange={(value) => setForm({ ...form, libraryType: value as 'user' | 'group' })}
                        >
                          <SelectTrigger id="watcher-library-type" className="w-full">
                            <SelectValue />
                          </SelectTrigger>
                          <SelectContent>
                            <SelectItem value="user">{t('livingNotebook.libraryUser')}</SelectItem>
                            <SelectItem value="group">{t('livingNotebook.libraryGroup')}</SelectItem>
                          </SelectContent>
                        </Select>
                      </div>
                      <div className="space-y-1">
                        <Label htmlFor="watcher-library-id">{t('livingNotebook.libraryIdLabel')}</Label>
                        <Input
                          id="watcher-library-id"
                          inputMode="numeric"
                          value={form.libraryId}
                          onChange={(event) => setForm({ ...form, libraryId: event.target.value })}
                        />
                      </div>
                      <div className="space-y-1">
                        <Label htmlFor="watcher-collection">{t('livingNotebook.collectionLabel')}</Label>
                        <Input
                          id="watcher-collection"
                          value={form.collectionKey}
                          onChange={(event) => setForm({ ...form, collectionKey: event.target.value })}
                        />
                      </div>
                      <div className="space-y-1">
                        <Label htmlFor="watcher-api-key">{t('livingNotebook.apiKeyLabel')}</Label>
                        <Input
                          id="watcher-api-key"
                          type="password"
                          autoComplete="off"
                          value={form.apiKey}
                          onChange={(event) => setForm({ ...form, apiKey: event.target.value })}
                        />
                      </div>
                      <p className="text-xs text-muted-foreground sm:col-span-2">{t('livingNotebook.zoteroHint')}</p>
                    </div>
                  ) : null}

                  <div className="grid gap-3 sm:grid-cols-2">
                    <div className="space-y-1">
                      <Label htmlFor="watcher-interval">{t('livingNotebook.intervalLabel')}</Label>
                      <Select
                        value={String(form.interval)}
                        onValueChange={(value) => setForm({ ...form, interval: Number(value) })}
                      >
                        <SelectTrigger id="watcher-interval" className="w-full">
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          {INTERVALS.map((minutes) => (
                            <SelectItem key={minutes} value={String(minutes)}>
                              {intervalLabel(minutes)}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    </div>
                    <div className="space-y-1">
                      <Label htmlFor="watcher-max-items">{t('livingNotebook.maxItemsLabel')}</Label>
                      <Input
                        id="watcher-max-items"
                        type="number"
                        min={1}
                        max={50}
                        value={form.maxItems}
                        onChange={(event) =>
                          setForm({ ...form, maxItems: Math.min(50, Math.max(1, Number(event.target.value) || 1)) })
                        }
                      />
                    </div>
                  </div>

                  <div className="flex justify-end gap-2">
                    <Button variant="outline" onClick={() => { setAdding(false); setForm(EMPTY_FORM) }}>
                      {t('common.cancel')}
                    </Button>
                    <Button onClick={submit} disabled={!canSubmit || create.isPending}>
                      {create.isPending ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : null}
                      {t('livingNotebook.addFeed')}
                    </Button>
                  </div>
                </div>
              ) : (
                <Button variant="outline" onClick={() => setAdding(true)}>
                  <Plus className="h-4 w-4 mr-2" />
                  {t('livingNotebook.addFeed')}
                </Button>
              )}
            </TabsContent>

            <TabsContent value="briefing">
              <BriefingPanel notebookId={notebookId} active={open} />
            </TabsContent>
          </Tabs>
        </DialogContent>
      </Dialog>

      <ConfirmDialog
        open={toDelete !== null}
        onOpenChange={(next) => { if (!next) setToDelete(null) }}
        title={t('livingNotebook.deleteFeedTitle')}
        description={t('livingNotebook.deleteFeedDesc')}
        confirmText={t('common.delete')}
        confirmVariant="destructive"
        onConfirm={() => {
          if (toDelete) remove.mutate(toDelete.id)
          setToDelete(null)
        }}
      />
    </>
  )
}

function browserTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
  } catch {
    return 'UTC'
  }
}

function BriefingPanel({ notebookId, active }: { notebookId: string; active: boolean }) {
  const { t, language } = useTranslation()
  const { data: briefing, isLoading } = useBriefing(notebookId, active)
  const { save, run } = useBriefingMutations(notebookId)
  // Only the user's edits are kept in state; everything else comes from the
  // saved settings. A notebook without a briefing yet gets the browser's
  // timezone instead of UTC.
  const [edits, setEdits] = useState<BriefingInput>({})
  const draft: BriefingInput | null = briefing
    ? {
        enabled: briefing.enabled,
        frequency: briefing.frequency,
        time: briefing.time,
        weekday: briefing.weekday,
        timezone: briefing.id ? briefing.timezone : browserTimezone(),
        skip_when_empty: briefing.skip_when_empty,
        make_podcast: briefing.make_podcast,
        ...edits,
      }
    : null
  const setDraft = (next: BriefingInput) => setEdits(next)

  const weekdays = useMemo(() => {
    // 2024-01-01 was a Monday; the API counts weekdays from Monday = 0.
    const formatter = new Intl.DateTimeFormat(language, { weekday: 'long', timeZone: 'UTC' })
    return Array.from({ length: 7 }, (_, index) =>
      formatter.format(new Date(Date.UTC(2024, 0, 1 + index)))
    )
  }, [language])

  if (isLoading || !briefing || !draft) {
    return (
      <div className="flex items-center gap-2 text-sm text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" />
        {t('common.loading')}
      </div>
    )
  }

  const when = (value?: string | null) =>
    value ? new Date(value).toLocaleString(language) : t('livingNotebook.never')

  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">{t('livingNotebook.briefingDesc')}</p>

      <div className="flex items-center gap-2">
        <Checkbox
          id="briefing-enabled"
          checked={!!draft.enabled}
          onCheckedChange={(checked) => setDraft({ ...draft, enabled: checked === true })}
        />
        <Label htmlFor="briefing-enabled">{t('livingNotebook.briefingEnabled')}</Label>
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <div className="space-y-1">
          <Label htmlFor="briefing-frequency">{t('livingNotebook.frequencyLabel')}</Label>
          <Select
            value={draft.frequency}
            onValueChange={(value) => setDraft({ ...draft, frequency: value as 'daily' | 'weekly' })}
          >
            <SelectTrigger id="briefing-frequency" className="w-full">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="daily">{t('livingNotebook.daily')}</SelectItem>
              <SelectItem value="weekly">{t('livingNotebook.weekly')}</SelectItem>
            </SelectContent>
          </Select>
        </div>
        {draft.frequency === 'weekly' ? (
          <div className="space-y-1">
            <Label htmlFor="briefing-weekday">{t('livingNotebook.weekdayLabel')}</Label>
            <Select
              value={String(draft.weekday ?? 0)}
              onValueChange={(value) => setDraft({ ...draft, weekday: Number(value) })}
            >
              <SelectTrigger id="briefing-weekday" className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {weekdays.map((name, index) => (
                  <SelectItem key={index} value={String(index)}>
                    {name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        ) : null}
        <div className="space-y-1">
          <Label htmlFor="briefing-time">{t('livingNotebook.timeLabel')}</Label>
          <Input
            id="briefing-time"
            type="time"
            value={draft.time ?? '07:00'}
            onChange={(event) => setDraft({ ...draft, time: event.target.value })}
          />
        </div>
        <div className="space-y-1">
          <Label htmlFor="briefing-timezone">{t('livingNotebook.timezoneLabel')}</Label>
          <Input
            id="briefing-timezone"
            value={draft.timezone ?? 'UTC'}
            onChange={(event) => setDraft({ ...draft, timezone: event.target.value })}
            placeholder="Europe/Paris"
          />
        </div>
      </div>

      <div className="space-y-2">
        <div className="flex items-center gap-2">
          <Checkbox
            id="briefing-skip-empty"
            checked={!!draft.skip_when_empty}
            onCheckedChange={(checked) => setDraft({ ...draft, skip_when_empty: checked === true })}
          />
          <Label htmlFor="briefing-skip-empty">{t('livingNotebook.skipWhenEmpty')}</Label>
        </div>
        <div className="flex items-center gap-2">
          <Checkbox
            id="briefing-podcast"
            checked={!!draft.make_podcast}
            onCheckedChange={(checked) => setDraft({ ...draft, make_podcast: checked === true })}
          />
          <Label htmlFor="briefing-podcast">{t('livingNotebook.makePodcast')}</Label>
        </div>
        <p className="text-xs text-muted-foreground">{t('livingNotebook.makePodcastHint')}</p>
      </div>

      <div className="rounded-md border p-3 text-xs text-muted-foreground space-y-1">
        <p>{t('livingNotebook.lastRun', { when: when(briefing.last_run_at) })}</p>
        {briefing.enabled && briefing.next_run_at ? (
          <p>{t('livingNotebook.nextRun', { when: when(briefing.next_run_at) })}</p>
        ) : null}
        {briefing.last_status === 'skipped' ? <p>{t('livingNotebook.briefingSkipped')}</p> : null}
        {briefing.last_error ? (
          <p role="alert" className="text-destructive">
            {briefing.last_error}
          </p>
        ) : null}
      </div>

      <div className="flex flex-wrap justify-end gap-2">
        <Button variant="outline" onClick={() => run.mutate()} disabled={run.isPending}>
          {run.isPending ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : <Play className="h-4 w-4 mr-2" />}
          {t('livingNotebook.runNow')}
        </Button>
        <Button onClick={() => save.mutate(draft, { onSuccess: () => setEdits({}) })} disabled={save.isPending}>
          {save.isPending ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : null}
          {t('common.save')}
        </Button>
      </div>
    </div>
  )
}
