'use client'

import { FormEvent, useState } from 'react'
import { Download } from 'lucide-react'
import { toast } from 'sonner'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { LoadingSpinner } from '@/components/common/LoadingSpinner'
import { accountsApi, AuditFilters } from '@/lib/api/accounts'
import { useAuditEvents, useAuditSettings, useSaveAuditSettings } from '@/lib/hooks/use-accounts'
import { useTranslation } from '@/lib/hooks/use-translation'
import { filenameFromContentDisposition, saveBlob } from '@/lib/utils/download'
import { getApiErrorMessage } from '@/lib/utils/error-handler'
import { NativeSelect, useWhen } from './common'

const PAGE = 50

/** A day picked in a date field, as the start (or end) of that day in UTC. */
function dayBound(day: string, end: boolean): string | undefined {
  if (!day) return undefined
  return `${day}T${end ? '23:59:59' : '00:00:00'}Z`
}

function RetentionSetting() {
  const { data } = useAuditSettings()
  if (!data) return null
  return <RetentionForm key={data.retention_days} initial={data.retention_days} />
}

function RetentionForm({ initial }: { initial: number }) {
  const { t } = useTranslation()
  const save = useSaveAuditSettings()
  const [days, setDays] = useState(String(initial))
  const value = Number(days)
  const valid = Number.isInteger(value) && value >= 7 && value <= 3650

  return (
    <form
      className="flex flex-wrap items-end gap-2"
      onSubmit={(event: FormEvent) => {
        event.preventDefault()
        if (valid) save.mutate(value)
      }}
    >
      <div className="space-y-1">
        <Label htmlFor="audit-retention">{t('accounts.retentionDays')}</Label>
        <Input
          id="audit-retention"
          type="number"
          min={7}
          max={3650}
          className="w-32"
          value={days}
          onChange={(e) => setDays(e.target.value)}
        />
      </div>
      <Button type="submit" variant="outline" disabled={!valid || save.isPending}>
        {t('common.save')}
      </Button>
      <p className="w-full text-xs text-muted-foreground">{t('accounts.retentionHint')}</p>
    </form>
  )
}

/** Settings > Users > Audit log: who did what, filterable and exportable. */
export function AuditLog() {
  const { t } = useTranslation()
  const when = useWhen()
  const [event, setEvent] = useState('')
  const [actor, setActor] = useState('')
  const [outcome, setOutcome] = useState<'' | 'success' | 'failure'>('')
  const [since, setSince] = useState('')
  const [until, setUntil] = useState('')
  const [offset, setOffset] = useState(0)
  const [exporting, setExporting] = useState(false)

  const filters: AuditFilters = {
    event,
    actor: actor.trim(),
    outcome,
    since: dayBound(since, false),
    until: dayBound(until, true),
    limit: PAGE,
    offset,
  }
  const { data, isLoading } = useAuditEvents(filters)
  const changeFilter = <T,>(set: (value: T) => void) => (value: T) => {
    set(value)
    setOffset(0)
  }

  const exportCsv = async () => {
    setExporting(true)
    try {
      const { blob, disposition } = await accountsApi.auditCsv(filters)
      saveBlob(blob, filenameFromContentDisposition(disposition) ?? 'audit-log.csv')
    } catch (error) {
      toast.error(getApiErrorMessage(error, t))
    } finally {
      setExporting(false)
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <div className="space-y-1">
          <Label htmlFor="audit-event">{t('accounts.auditEvent')}</Label>
          <NativeSelect id="audit-event" value={event} onChange={(e) => changeFilter(setEvent)(e.target.value)}>
            <option value="">{t('accounts.auditAllEvents')}</option>
            {(data?.event_types ?? []).map((type) => (
              <option key={type} value={type}>
                {type}
              </option>
            ))}
          </NativeSelect>
        </div>
        <div className="space-y-1">
          <Label htmlFor="audit-actor">{t('accounts.auditActor')}</Label>
          <Input id="audit-actor" className="h-9 w-40" value={actor} onChange={(e) => changeFilter(setActor)(e.target.value)} />
        </div>
        <div className="space-y-1">
          <Label htmlFor="audit-outcome">{t('accounts.auditOutcome')}</Label>
          <NativeSelect
            id="audit-outcome"
            value={outcome}
            onChange={(e) => changeFilter(setOutcome)(e.target.value as '' | 'success' | 'failure')}
          >
            <option value="">{t('accounts.auditAnyOutcome')}</option>
            <option value="success">{t('accounts.auditSuccess')}</option>
            <option value="failure">{t('accounts.auditFailure')}</option>
          </NativeSelect>
        </div>
        <div className="space-y-1">
          <Label htmlFor="audit-since">{t('accounts.auditSince')}</Label>
          <Input id="audit-since" type="date" className="h-9" value={since} onChange={(e) => changeFilter(setSince)(e.target.value)} />
        </div>
        <div className="space-y-1">
          <Label htmlFor="audit-until">{t('accounts.auditUntil')}</Label>
          <Input id="audit-until" type="date" className="h-9" value={until} onChange={(e) => changeFilter(setUntil)(e.target.value)} />
        </div>
        <Button variant="outline" onClick={() => void exportCsv()} disabled={exporting}>
          <Download className="mr-1 h-4 w-4" />
          {t('accounts.exportCsv')}
        </Button>
      </div>

      {isLoading && <LoadingSpinner />}
      {data && data.events.length === 0 && <p className="text-sm text-muted-foreground">{t('accounts.auditEmpty')}</p>}
      {data && data.events.length > 0 && (
        <div className="overflow-x-auto rounded-md border">
          <table className="min-w-full text-sm">
            <thead className="bg-muted text-left text-xs text-muted-foreground">
              <tr>
                <th scope="col" className="px-3 py-2">{t('accounts.auditWhen')}</th>
                <th scope="col" className="px-3 py-2">{t('accounts.auditEvent')}</th>
                <th scope="col" className="px-3 py-2">{t('accounts.auditActor')}</th>
                <th scope="col" className="px-3 py-2">{t('accounts.auditTarget')}</th>
                <th scope="col" className="px-3 py-2">{t('accounts.auditClient')}</th>
              </tr>
            </thead>
            <tbody>
              {data.events.map((item) => (
                <tr key={item.id} className="border-t align-top">
                  <td className="whitespace-nowrap px-3 py-2 text-xs text-muted-foreground">{when(item.at)}</td>
                  <td className="px-3 py-2">
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-xs">{item.event}</span>
                      {item.outcome === 'failure' && <Badge variant="destructive">{t('accounts.auditFailure')}</Badge>}
                    </div>
                    {item.detail && Object.keys(item.detail).length > 0 && (
                      <div className="mt-1 break-all font-mono text-xs text-muted-foreground">
                        {JSON.stringify(item.detail)}
                      </div>
                    )}
                  </td>
                  <td className="px-3 py-2 text-xs">
                    {item.actor_name || item.actor || '—'}
                    {item.via ? <span className="text-muted-foreground"> · {item.via}</span> : null}
                  </td>
                  <td className="break-all px-3 py-2 font-mono text-xs">{item.target || '—'}</td>
                  <td className="px-3 py-2 text-xs text-muted-foreground">{item.client || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="flex items-center gap-2">
        <Button variant="outline" size="sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>
          {t('accounts.newer')}
        </Button>
        <Button
          variant="outline"
          size="sm"
          disabled={!data || data.events.length < PAGE}
          onClick={() => setOffset(offset + PAGE)}
        >
          {t('accounts.older')}
        </Button>
      </div>

      <div className="border-t pt-4">
        <RetentionSetting />
      </div>
    </div>
  )
}
