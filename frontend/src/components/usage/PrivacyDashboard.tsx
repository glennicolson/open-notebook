'use client'

import { useMemo, useState } from 'react'
import { Lock, ShieldCheck } from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  usePrivacyLedger,
  usePrivacyStatus,
  usePrivacySummary,
  useUpdatePrivacySettings,
} from '@/lib/hooks/use-privacy'
import { useTranslation } from '@/lib/hooks/use-translation'
import { LedgerDestination, PrivacyStatus, UsageEvent } from '@/lib/types/usage'
import { formatDateTime } from '@/lib/utils/date-locale'
import { formatBytes, formatCount } from '@/lib/utils/usage-format'
import {
  EventStatusBadge,
  LocalityBadge,
  Pager,
  Segmented,
  TD,
  TD_NUM,
  TH,
  TH_NUM,
  kindLabel,
} from './shared'

const PERIODS = [7, 30, 90] as const
const LEDGER_PAGE_SIZE = 25

function LocalOnlyCard({ status }: { status: PrivacyStatus }) {
  const { t } = useTranslation()
  const update = useUpdatePrivacySettings()

  return (
    <Card className="gap-4 p-6">
      <div className="flex items-center justify-between gap-3">
        <h2 className="flex items-center gap-2 font-display text-xl font-semibold tracking-tight">
          <ShieldCheck className="h-5 w-5 text-fern" />
          {t('privacy.localOnlyTitle')}
        </h2>
        <Badge variant={status.local_only ? 'default' : 'secondary'} data-testid="local-only-state">
          {status.local_only ? t('privacy.on') : t('privacy.off')}
        </Badge>
      </div>

      <div className="flex items-start gap-2">
        <Checkbox
          id="local-only-mode"
          className="mt-0.5"
          checked={status.local_only}
          disabled={status.local_only_locked || update.isPending}
          onCheckedChange={(checked) => update.mutate({ local_only_mode: checked === true })}
        />
        <Label htmlFor="local-only-mode" className="leading-snug">
          {t('privacy.localOnlyLabel')}
        </Label>
      </div>

      {status.local_only_locked && (
        <p
          className="flex items-start gap-2 rounded-md bg-muted p-3 text-sm"
          data-testid="local-only-locked"
        >
          <Lock className="mt-0.5 h-4 w-4 shrink-0" />
          {t('privacy.localOnlyLocked', { envVar: status.local_only_env_var })}
        </p>
      )}

      <p className="text-sm text-muted-foreground">{t('privacy.localOnlyHelp')}</p>
      <p className="text-sm text-muted-foreground">{t('privacy.localOnlyUrlNote')}</p>
      {status.allowed_hosts.length > 0 && (
        <p className="text-sm text-muted-foreground">
          {t('privacy.allowedHosts', { hosts: status.allowed_hosts.join(', ') })}
        </p>
      )}
      <p className="text-xs text-muted-foreground">{t('privacy.limits')}</p>
    </Card>
  )
}

function RecordingCard({ status }: { status: PrivacyStatus }) {
  const { t } = useTranslation()
  const update = useUpdatePrivacySettings()
  const [retention, setRetention] = useState(String(status.retention_days))

  const retentionDays = Number(retention)
  const retentionValid =
    Number.isInteger(retentionDays) && retentionDays >= 1 && retentionDays <= 3650
  const retentionChanged = retentionValid && retentionDays !== status.retention_days

  return (
    <Card className="gap-4 p-6">
      <h2 className="font-display text-xl font-semibold tracking-tight">
        {t('privacy.recordingTitle')}
      </h2>

      <div className="flex items-start gap-2">
        <Checkbox
          id="usage-recording"
          className="mt-0.5"
          checked={status.recording_enabled}
          disabled={status.recording_locked || update.isPending}
          onCheckedChange={(checked) => update.mutate({ recording_enabled: checked === true })}
        />
        <Label htmlFor="usage-recording" className="leading-snug">
          {t('privacy.recordingLabel')}
        </Label>
      </div>

      {status.recording_locked && (
        <p className="flex items-start gap-2 rounded-md bg-muted p-3 text-sm">
          <Lock className="mt-0.5 h-4 w-4 shrink-0" />
          {t('privacy.recordingLocked', { envVar: status.recording_env_var })}
        </p>
      )}

      <p className="text-sm text-muted-foreground">{t('privacy.recordingHelp')}</p>

      <div className="flex items-end gap-3">
        <div className="space-y-1.5">
          <Label htmlFor="usage-retention">{t('privacy.retentionLabel')}</Label>
          <Input
            id="usage-retention"
            type="number"
            min={1}
            max={3650}
            value={retention}
            aria-invalid={!retentionValid}
            onChange={(event) => setRetention(event.target.value)}
            className="w-32"
          />
        </div>
        <Button
          type="button"
          variant="outline"
          disabled={!retentionChanged || update.isPending}
          onClick={() => update.mutate({ retention_days: retentionDays })}
        >
          {t('common.save')}
        </Button>
      </div>
    </Card>
  )
}

function relatedTo(event: UsageEvent): string {
  return event.source_id ?? event.note_id ?? event.notebook_id ?? '—'
}

export function PrivacyDashboard() {
  const { t, language } = useTranslation()
  const [days, setDays] = useState<number>(30)
  const [destination, setDestination] = useState<LedgerDestination>('all')
  const [provider, setProvider] = useState('')
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [offset, setOffset] = useState(0)

  const { data: status, isError: statusError } = usePrivacyStatus()
  const { data: summary, isError: summaryError } = usePrivacySummary(days)
  const { data: ledger, isError: ledgerError } = usePrivacyLedger({
    destination,
    provider: provider || undefined,
    start: start || undefined,
    end: end || undefined,
    limit: LEDGER_PAGE_SIZE,
    offset,
  })

  const providers = useMemo(() => {
    const names = new Set<string>()
    for (const host of summary?.hosts ?? []) {
      for (const name of host.providers) names.add(name)
    }
    if (provider) names.add(provider)
    return [...names].sort()
  }, [summary, provider])

  // Any filter change goes back to the first page.
  const filter = <T,>(setter: (value: T) => void) => (value: T) => {
    setter(value)
    setOffset(0)
  }

  return (
    <>
      <div>
        <h1 className="font-display text-2xl font-bold tracking-tight">{t('privacy.title')}</h1>
        <p className="text-muted-foreground mt-2">{t('privacy.desc')}</p>
      </div>

      {(statusError || summaryError || ledgerError) && (
        <Card className="p-6 text-sm text-destructive" role="alert">
          {t('privacy.loadError')}
        </Card>
      )}

      {status && (
        <div className="grid gap-6 lg:grid-cols-2">
          <LocalOnlyCard status={status} />
          {/* Re-mount when the stored retention changes so the field follows it. */}
          <RecordingCard key={status.retention_days} status={status} />
        </div>
      )}

      {summary && (
        <Card className="gap-4 p-6">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <h2 className="font-display text-xl font-semibold tracking-tight">
              {t('privacy.summaryTitle')}
            </h2>
            <Segmented
              label={t('usage.range')}
              value={days}
              onChange={setDays}
              options={PERIODS.map((value) => ({
                value,
                label: t('usage.lastDays', { days: value }),
              }))}
            />
          </div>

          <div className="space-y-1 text-sm" data-testid="privacy-summary">
            <p className="text-base font-medium">
              {summary.external_requests > 0
                ? t('privacy.summarySentence', {
                    days,
                    requests: formatCount(summary.external_requests, language),
                    size: formatBytes(summary.external_bytes_sent, language),
                  })
                : t('privacy.summaryNone', { days })}
            </p>
            <p className="text-muted-foreground">
              {t('privacy.summaryLocal', {
                requests: formatCount(summary.local_requests, language),
                size: formatBytes(summary.local_bytes_sent, language),
              })}
            </p>
            {summary.blocked_requests > 0 && (
              <p className="text-muted-foreground">
                {t('privacy.summaryBlocked', {
                  requests: formatCount(summary.blocked_requests, language),
                })}
              </p>
            )}
          </div>

          {summary.hosts.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[640px]">
                <thead>
                  <tr className="border-b">
                    <th className={TH}>{t('privacy.host')}</th>
                    <th className={TH}>{t('privacy.destination')}</th>
                    <th className={TH}>{t('privacy.providers')}</th>
                    <th className={TH_NUM}>{t('privacy.requests')}</th>
                    <th className={TH_NUM}>{t('privacy.dataSent')}</th>
                    <th className={TH}>{t('privacy.lastSeen')}</th>
                  </tr>
                </thead>
                <tbody>
                  {summary.hosts.map((host) => (
                    <tr key={host.host} className="border-b last:border-b-0">
                      <td className={`${TD} font-mono text-xs break-all`}>{host.host}</td>
                      <td className={TD}>
                        <LocalityBadge isLocal={host.is_local} />
                      </td>
                      <td className={TD}>{host.providers.join(', ')}</td>
                      <td className={TD_NUM}>{formatCount(host.requests, language)}</td>
                      <td className={TD_NUM}>{formatBytes(host.bytes_sent, language)}</td>
                      <td className={TD}>{formatDateTime(host.last_seen, language)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}

      <Card className="gap-4 p-6">
        <div>
          <h2 className="font-display text-xl font-semibold tracking-tight">
            {t('privacy.ledgerTitle')}
          </h2>
          <p className="mt-1 text-sm text-muted-foreground">{t('privacy.ledgerDesc')}</p>
        </div>

        <div className="flex flex-wrap items-end gap-3">
          <Segmented<LedgerDestination>
            label={t('privacy.destination')}
            value={destination}
            onChange={filter(setDestination)}
            options={[
              { value: 'all', label: t('privacy.filterAll') },
              { value: 'local', label: t('privacy.local') },
              { value: 'external', label: t('privacy.external') },
            ]}
          />
          <div className="space-y-1">
            <Label htmlFor="ledger-provider" className="text-xs text-muted-foreground">
              {t('usage.provider')}
            </Label>
            <select
              id="ledger-provider"
              value={provider}
              onChange={(event) => filter(setProvider)(event.target.value)}
              className="h-8 rounded-md border border-input bg-card px-2 text-sm"
            >
              <option value="">{t('privacy.allProviders')}</option>
              {providers.map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </select>
          </div>
          <div className="space-y-1">
            <Label htmlFor="ledger-from" className="text-xs text-muted-foreground">
              {t('privacy.from')}
            </Label>
            <Input
              id="ledger-from"
              type="date"
              value={start}
              max={end || undefined}
              onChange={(event) => filter(setStart)(event.target.value)}
              className="h-8 w-40"
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor="ledger-to" className="text-xs text-muted-foreground">
              {t('privacy.to')}
            </Label>
            <Input
              id="ledger-to"
              type="date"
              value={end}
              min={start || undefined}
              onChange={(event) => filter(setEnd)(event.target.value)}
              className="h-8 w-40"
            />
          </div>
        </div>

        {ledger && ledger.events.length === 0 && (
          <p className="text-sm text-muted-foreground">{t('privacy.ledgerEmpty')}</p>
        )}

        {ledger && ledger.events.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[920px]">
              <thead>
                <tr className="border-b">
                  <th className={TH}>{t('usage.time')}</th>
                  <th className={TH}>{t('privacy.purpose')}</th>
                  <th className={TH}>{t('usage.provider')}</th>
                  <th className={TH}>{t('privacy.host')}</th>
                  <th className={TH}>{t('privacy.destination')}</th>
                  <th className={TH_NUM}>{t('privacy.dataSent')}</th>
                  <th className={TH}>{t('privacy.fingerprint')}</th>
                  <th className={TH}>{t('privacy.relatedTo')}</th>
                  <th className={TH}>{t('usage.status')}</th>
                </tr>
              </thead>
              <tbody>
                {ledger.events.map((event, index) => (
                  <tr key={event.id ?? index} className="border-b last:border-b-0">
                    <td className={TD}>{formatDateTime(event.created, language)}</td>
                    <td className={TD}>
                      <div>{kindLabel(event.kind, t)}</div>
                      <div className="font-mono text-xs text-muted-foreground">{event.feature}</div>
                    </td>
                    <td className={TD}>
                      <div>{event.provider}</div>
                      {event.model && (
                        <div className="font-mono text-xs text-muted-foreground break-all">
                          {event.model}
                        </div>
                      )}
                    </td>
                    <td className={`${TD} font-mono text-xs break-all`}>{event.dest_host}</td>
                    <td className={TD}>
                      <LocalityBadge isLocal={event.dest_is_local} />
                    </td>
                    <td className={TD_NUM}>{formatBytes(event.bytes_sent, language)}</td>
                    <td className={`${TD} font-mono text-xs`}>{event.content_hash ?? '—'}</td>
                    <td className={`${TD} font-mono text-xs break-all`}>{relatedTo(event)}</td>
                    <td className={TD}>
                      <EventStatusBadge event={event} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {ledger && (
          <Pager
            total={ledger.total}
            limit={LEDGER_PAGE_SIZE}
            offset={offset}
            onChange={setOffset}
          />
        )}
      </Card>
    </>
  )
}
