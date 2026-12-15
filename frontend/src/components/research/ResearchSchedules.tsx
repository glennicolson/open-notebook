'use client'

import { useState } from 'react'
import { Pencil, Play, Plus, Trash2 } from 'lucide-react'

import { formatWhen } from '@/components/agents/shared'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import {
  buildSpec,
  DEFAULT_SCHEDULE,
  draftFromSpec,
  looksLikeCron,
  parseRecipients,
  type ScheduleDraft,
  type ScheduleKind,
} from '@/lib/agents/schedule-spec'
import type { ResearchSchedule } from '@/lib/api/agents'
import {
  useDeleteResearchSchedule,
  useResearchSchedules,
  useRunResearchSchedule,
  useSaveResearchSchedule,
} from '@/lib/hooks/use-agents'
import { useEpisodeProfiles } from '@/lib/hooks/use-podcasts'
import { useTranslation } from '@/lib/hooks/use-translation'
import { cleanConfig, configFromStored, ResearchConfigFields, type ResearchConfigDraft } from './ResearchConfigFields'

const DEFAULT_PROFILE = '__default__'

interface Draft {
  name: string
  query: string
  mode: 'deep' | 'search'
  schedule: ScheduleDraft
  timezone: string
  enabled: boolean
  podcast: boolean
  episodeProfile: string
  emailText: string
  addSources: number
  config: ResearchConfigDraft
}

const browserTimezone = () => {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
  } catch {
    return 'UTC'
  }
}

function draftFrom(schedule: ResearchSchedule | null): Draft {
  const deliver = (schedule?.deliver ?? {}) as {
    podcast?: boolean
    episode_profile?: string | null
    email_to?: string[]
    add_sources?: number
  }
  return {
    name: schedule?.name ?? '',
    query: schedule?.query ?? '',
    mode: schedule?.mode === 'search' ? 'search' : 'deep',
    schedule: schedule ? draftFromSpec(schedule.spec) : { ...DEFAULT_SCHEDULE },
    timezone: schedule?.timezone ?? browserTimezone(),
    enabled: schedule?.enabled ?? true,
    podcast: !!deliver.podcast,
    episodeProfile: deliver.episode_profile || DEFAULT_PROFILE,
    emailText: (deliver.email_to ?? []).join('\n'),
    addSources: deliver.add_sources ?? 0,
    config: configFromStored(schedule?.config),
  }
}

function ScheduleDialog({
  notebookId,
  schedule,
  onClose,
}: {
  notebookId: string
  schedule: ResearchSchedule | null
  onClose: () => void
}) {
  const { t } = useTranslation()
  const save = useSaveResearchSchedule()
  const { episodeProfiles } = useEpisodeProfiles()
  const [draft, setDraft] = useState<Draft>(() => draftFrom(schedule))
  const set = (patch: Partial<Draft>) => setDraft((current) => ({ ...current, ...patch }))
  const setSchedule = (patch: Partial<ScheduleDraft>) => set({ schedule: { ...draft.schedule, ...patch } })
  const weekdays = [
    t('agents.monday'),
    t('agents.tuesday'),
    t('agents.wednesday'),
    t('agents.thursday'),
    t('agents.friday'),
    t('agents.saturday'),
    t('agents.sunday'),
  ]
  const cronBad = draft.schedule.kind === 'cron' && !looksLikeCron(draft.schedule.expr)

  const submit = () =>
    save.mutate(
      {
        id: schedule?.id,
        payload: {
          name: draft.name.trim() || draft.query.trim().slice(0, 80),
          notebook_id: notebookId,
          query: draft.query.trim(),
          mode: draft.mode,
          config: cleanConfig(draft.config),
          spec: buildSpec(draft.schedule),
          timezone: draft.timezone.trim() || 'UTC',
          enabled: draft.enabled,
          deliver: {
            podcast: draft.podcast,
            episode_profile: draft.episodeProfile === DEFAULT_PROFILE ? null : draft.episodeProfile,
            email_to: parseRecipients(draft.emailText),
            add_sources: Math.min(10, Math.max(0, Math.round(draft.addSources) || 0)),
          },
        },
      },
      { onSuccess: onClose }
    )

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{schedule ? t('agents.editSchedule') : t('agents.newSchedule')}</DialogTitle>
        </DialogHeader>
        <div className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1">
              <Label htmlFor="schedule-name">{t('common.name')}</Label>
              <Input id="schedule-name" value={draft.name} onChange={(event) => set({ name: event.target.value })} />
            </div>
            <div className="space-y-1">
              <Label htmlFor="schedule-mode">{t('agents.mode')}</Label>
              <Select value={draft.mode} onValueChange={(mode) => set({ mode: mode as Draft['mode'] })}>
                <SelectTrigger id="schedule-mode">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="deep">{t('agents.modeDeep')}</SelectItem>
                  <SelectItem value="search">{t('agents.modeSearch')}</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>
          <div className="space-y-1">
            <Label htmlFor="schedule-query">{t('agents.researchQuestion')}</Label>
            <Textarea id="schedule-query" rows={2} value={draft.query} onChange={(event) => set({ query: event.target.value })} />
          </div>

          <fieldset className="space-y-3 rounded-md border p-3">
            <legend className="px-1 text-sm font-medium">{t('agents.when')}</legend>
            <div className="grid gap-3 sm:grid-cols-3">
              <div className="space-y-1">
                <Label htmlFor="schedule-kind">{t('agents.repeat')}</Label>
                <Select value={draft.schedule.kind} onValueChange={(kind) => setSchedule({ kind: kind as ScheduleKind })}>
                  <SelectTrigger id="schedule-kind">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="daily">{t('agents.daily')}</SelectItem>
                    <SelectItem value="weekly">{t('agents.weekly')}</SelectItem>
                    <SelectItem value="interval">{t('agents.interval')}</SelectItem>
                    <SelectItem value="cron">{t('agents.cron')}</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              {draft.schedule.kind === 'weekly' ? (
                <div className="space-y-1">
                  <Label htmlFor="schedule-weekday">{t('agents.weekday')}</Label>
                  <Select value={String(draft.schedule.weekday)} onValueChange={(value) => setSchedule({ weekday: Number(value) })}>
                    <SelectTrigger id="schedule-weekday">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {weekdays.map((label, index) => (
                        <SelectItem key={index} value={String(index)}>
                          {label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
              ) : null}
              {draft.schedule.kind === 'daily' || draft.schedule.kind === 'weekly' ? (
                <div className="space-y-1">
                  <Label htmlFor="schedule-time">{t('agents.time')}</Label>
                  <Input id="schedule-time" type="time" value={draft.schedule.time} onChange={(event) => setSchedule({ time: event.target.value })} />
                </div>
              ) : null}
              {draft.schedule.kind === 'interval' ? (
                <div className="space-y-1">
                  <Label htmlFor="schedule-minutes">{t('agents.everyMinutes')}</Label>
                  <Input id="schedule-minutes" type="number" min={5} value={draft.schedule.minutes}
                    onChange={(event) => setSchedule({ minutes: Number(event.target.value) })} />
                </div>
              ) : null}
              {draft.schedule.kind === 'cron' ? (
                <div className="space-y-1 sm:col-span-2">
                  <Label htmlFor="schedule-cron">{t('agents.cronExpr')}</Label>
                  <Input id="schedule-cron" className="font-mono" value={draft.schedule.expr}
                    onChange={(event) => setSchedule({ expr: event.target.value })} />
                  {cronBad ? <p className="text-xs text-destructive">{t('agents.cronInvalid')}</p> : null}
                </div>
              ) : null}
            </div>
            <div className="space-y-1">
              <Label htmlFor="schedule-tz">{t('agents.timezone')}</Label>
              <Input id="schedule-tz" value={draft.timezone} onChange={(event) => set({ timezone: event.target.value })} />
            </div>
            <label className="flex items-center gap-2 text-sm">
              <Checkbox checked={draft.enabled} onCheckedChange={(checked) => set({ enabled: checked === true })} />
              {t('agents.enabled')}
            </label>
          </fieldset>

          <fieldset className="space-y-3 rounded-md border p-3">
            <legend className="px-1 text-sm font-medium">{t('agents.deliver')}</legend>
            <p className="text-xs text-muted-foreground">{t('agents.deliverHint')}</p>
            <div className="grid items-end gap-3 sm:grid-cols-2">
              <label className="flex items-center gap-2 text-sm">
                <Checkbox checked={draft.podcast} onCheckedChange={(checked) => set({ podcast: checked === true })} />
                {t('agents.deliverPodcast')}
              </label>
              <Select value={draft.episodeProfile} disabled={!draft.podcast} onValueChange={(episodeProfile) => set({ episodeProfile })}>
                <SelectTrigger aria-label={t('agents.episodeProfile')}>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={DEFAULT_PROFILE}>{t('agents.defaultEpisodeProfile')}</SelectItem>
                  {episodeProfiles.map((profile) => (
                    <SelectItem key={profile.id} value={profile.name}>
                      {profile.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-1">
              <Label htmlFor="schedule-email">{t('agents.deliverEmail')}</Label>
              <Textarea id="schedule-email" rows={2} placeholder="team@example.com" value={draft.emailText}
                onChange={(event) => set({ emailText: event.target.value })} />
            </div>
            <div className="max-w-48 space-y-1">
              <Label htmlFor="schedule-add">{t('agents.deliverAddSources')}</Label>
              <Input id="schedule-add" type="number" min={0} max={10} value={draft.addSources}
                onChange={(event) => set({ addSources: Number(event.target.value) })} />
            </div>
          </fieldset>

          {draft.mode === 'deep' ? (
            <fieldset className="space-y-3 rounded-md border p-3">
              <legend className="px-1 text-sm font-medium">{t('agents.researchOptions')}</legend>
              <ResearchConfigFields idPrefix="schedule" value={draft.config} onChange={(config) => set({ config })} />
            </fieldset>
          ) : null}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            {t('common.cancel')}
          </Button>
          <Button onClick={submit} disabled={!draft.query.trim() || cronBad || save.isPending}>
            {t('common.save')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

export function ResearchSchedules({ notebookId }: { notebookId: string }) {
  const { t } = useTranslation()
  const { data: all = [], isLoading } = useResearchSchedules()
  const run = useRunResearchSchedule()
  const remove = useDeleteResearchSchedule()
  const [editing, setEditing] = useState<ResearchSchedule | 'new' | null>(null)
  const [deleting, setDeleting] = useState<ResearchSchedule | null>(null)
  const schedules = all.filter((schedule) => schedule.notebook_id === notebookId)

  return (
    <Card>
      <CardHeader className="flex flex-row items-start justify-between gap-4 space-y-0">
        <div className="space-y-1.5">
          <CardTitle>{t('agents.schedulesTitle')}</CardTitle>
          <CardDescription>{t('agents.schedulesDesc')}</CardDescription>
        </div>
        <Button size="sm" onClick={() => setEditing('new')}>
          <Plus className="mr-2 h-4 w-4" />
          {t('agents.newSchedule')}
        </Button>
      </CardHeader>
      <CardContent className="space-y-2">
        {!isLoading && schedules.length === 0 ? <p className="text-sm text-muted-foreground">{t('agents.noSchedules')}</p> : null}
        {schedules.map((schedule) => (
          <div key={schedule.id} className="flex flex-wrap items-center gap-3 rounded-md border p-3">
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2">
                <span className="truncate font-medium">{schedule.name}</span>
                <Badge variant="secondary">{schedule.mode === 'search' ? t('agents.modeSearch') : t('agents.modeDeep')}</Badge>
                {!schedule.enabled ? <Badge variant="outline">{t('agents.paused')}</Badge> : null}
              </div>
              <div className="truncate text-xs text-muted-foreground">
                {schedule.enabled && schedule.next_run_at
                  ? t('agents.nextRun', { when: formatWhen(schedule.next_run_at) })
                  : null}
                {schedule.last_run_at
                  ? ` · ${t('agents.lastRun', { when: formatWhen(schedule.last_run_at), status: schedule.last_status })}`
                  : ''}
              </div>
              {schedule.last_error ? <p className="truncate text-xs text-destructive">{schedule.last_error}</p> : null}
            </div>
            <Button variant="ghost" size="icon" aria-label={t('agents.runNow')} disabled={run.isPending} onClick={() => run.mutate(schedule.id)}>
              <Play className="h-4 w-4" />
            </Button>
            <Button variant="ghost" size="icon" aria-label={t('common.edit')} onClick={() => setEditing(schedule)}>
              <Pencil className="h-4 w-4" />
            </Button>
            <Button variant="ghost" size="icon" aria-label={t('common.delete')} onClick={() => setDeleting(schedule)}>
              <Trash2 className="h-4 w-4 text-destructive" />
            </Button>
          </div>
        ))}
      </CardContent>
      {editing ? (
        <ScheduleDialog notebookId={notebookId} schedule={editing === 'new' ? null : editing} onClose={() => setEditing(null)} />
      ) : null}
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(open) => !open && setDeleting(null)}
        title={t('agents.deleteScheduleTitle')}
        description={t('agents.deleteScheduleDesc', { name: deleting?.name ?? '' })}
        confirmText={t('common.delete')}
        confirmVariant="destructive"
        isLoading={remove.isPending}
        onConfirm={() => deleting && remove.mutate(deleting.id, { onSettled: () => setDeleting(null) })}
      />
    </Card>
  )
}
