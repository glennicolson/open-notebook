'use client'

import { useMemo, useState } from 'react'

import { Badge } from '@/components/ui/badge'
import { Card } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { usePrivacyStatus } from '@/lib/hooks/use-privacy'
import { useTranslation } from '@/lib/hooks/use-translation'
import { useUsageEvents, useUsageSummary } from '@/lib/hooks/use-usage'
import { useUsagePricingStore } from '@/lib/stores/usage-pricing-store'
import { UsageByModel } from '@/lib/types/usage'
import { formatDate, formatDateTime } from '@/lib/utils/date-locale'
import {
  ModelPrice,
  estimateCost,
  fillDays,
  formatCost,
  formatCount,
  formatLatency,
  parsePrice,
  priceKey,
  rowCost,
} from '@/lib/utils/usage-format'
import {
  EventStatusBadge,
  Pager,
  Segmented,
  TD,
  TD_NUM,
  TH,
  TH_NUM,
  kindLabel,
} from './shared'

const PERIODS = [7, 30, 90] as const
const EVENTS_PAGE_SIZE = 20

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <Card className="gap-1 p-4">
      <span className="text-xs font-medium text-muted-foreground">{label}</span>
      <span className="font-display text-2xl font-bold tracking-tight tabular-nums">{value}</span>
      {hint && <span className="text-xs text-muted-foreground">{hint}</span>}
    </Card>
  )
}

function PriceField({
  label,
  value,
  onCommit,
}: {
  label: string
  value: number | undefined
  onCommit: (value: number | undefined) => void
}) {
  return (
    <Input
      type="text"
      inputMode="decimal"
      aria-label={label}
      placeholder="—"
      defaultValue={value ?? ''}
      // Re-mount when the stored value changes (e.g. after hydration).
      key={value ?? 'empty'}
      onBlur={(event) => onCommit(parsePrice(event.target.value))}
      className="h-8 w-24 text-right tabular-nums"
    />
  )
}

function ModelRow({
  row,
  price,
  language,
  onPrice,
}: {
  row: UsageByModel
  price: ModelPrice | undefined
  language: string
  onPrice: (field: keyof ModelPrice, value: number | undefined) => void
}) {
  const { t } = useTranslation()
  const cost = rowCost(row, price)
  const name = `${row.provider} / ${row.model || '—'}`
  return (
    <tr className="border-b last:border-b-0">
      <td className={TD}>
        <div className="font-medium">{row.provider}</div>
        <div className="font-mono text-xs text-muted-foreground break-all">{row.model || '—'}</div>
      </td>
      <td className={TD}>{kindLabel(row.kind, t)}</td>
      <td className={TD_NUM}>{formatCount(row.calls, language)}</td>
      <td className={TD_NUM}>
        {row.estimated_calls > 0 && <span aria-hidden="true">~</span>}
        {formatCount(row.input_tokens, language)}
      </td>
      <td className={TD_NUM}>
        {row.estimated_calls > 0 && <span aria-hidden="true">~</span>}
        {formatCount(row.output_tokens, language)}
      </td>
      <td className={TD_NUM}>{formatLatency(row.avg_latency_ms, language)}</td>
      <td className={TD_NUM}>
        <PriceField
          label={`${t('usage.priceInput')}: ${name}`}
          value={price?.input}
          onCommit={(value) => onPrice('input', value)}
        />
      </td>
      <td className={TD_NUM}>
        <PriceField
          label={`${t('usage.priceOutput')}: ${name}`}
          value={price?.output}
          onCommit={(value) => onPrice('output', value)}
        />
      </td>
      <td className={TD_NUM} data-testid="model-cost">
        {cost === null ? '—' : formatCost(cost, language)}
      </td>
    </tr>
  )
}

export function UsageDashboard() {
  const { t, language } = useTranslation()
  const [days, setDays] = useState<number>(30)
  const [offset, setOffset] = useState(0)

  const { data: summary, isLoading, isError } = useUsageSummary(days)
  const { data: events } = useUsageEvents(days, EVENTS_PAGE_SIZE, offset)
  const { data: status } = usePrivacyStatus()

  const hasHydrated = useUsagePricingStore((state) => state.hasHydrated)
  const storedPrices = useUsagePricingStore((state) => state.prices)
  const setPrice = useUsagePricingStore((state) => state.setPrice)
  // Persisted state is only read after hydration (SSR renders without it).
  const prices = useMemo(() => (hasHydrated ? storedPrices : {}), [hasHydrated, storedPrices])

  const perDay = useMemo(() => fillDays(summary?.by_day ?? [], days), [summary, days])
  const busiestDay = Math.max(1, ...perDay.map((row) => row.calls))
  const totalCost = summary ? estimateCost(summary.by_model, prices) : null

  const changePeriod = (value: number) => {
    setDays(value)
    setOffset(0)
  }

  return (
    <>
      <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="font-display text-2xl font-bold tracking-tight">{t('usage.title')}</h1>
          <p className="text-muted-foreground mt-2">{t('usage.desc')}</p>
        </div>
        <Segmented
          label={t('usage.range')}
          value={days}
          onChange={changePeriod}
          options={PERIODS.map((value) => ({
            value,
            label: t('usage.lastDays', { days: value }),
          }))}
        />
      </div>

      {status && !status.recording_enabled && (
        <Card className="border-warn/30 bg-warn-tint p-4 text-sm text-warn" role="status">
          {t('usage.recordingOff')}
        </Card>
      )}

      {isError && (
        <Card className="p-6 text-sm text-destructive" role="alert">
          {t('usage.loadError')}
        </Card>
      )}

      {isLoading && (
        <Card className="p-6 text-sm text-muted-foreground">{t('common.loading')}</Card>
      )}

      {summary && (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-6">
            <Stat label={t('usage.calls')} value={formatCount(summary.totals.calls, language)} />
            <Stat
              label={t('usage.inputTokens')}
              value={formatCount(summary.totals.input_tokens, language)}
            />
            <Stat
              label={t('usage.outputTokens')}
              value={formatCount(summary.totals.output_tokens, language)}
            />
            <Stat label={t('usage.errors')} value={formatCount(summary.totals.errors, language)} />
            <Stat
              label={t('usage.avgLatency')}
              value={formatLatency(summary.totals.avg_latency_ms, language)}
            />
            <Stat
              label={t('usage.estimatedCost')}
              value={totalCost === null ? '—' : formatCost(totalCost, language)}
            />
          </div>

          {summary.totals.calls === 0 ? (
            <Card className="p-6 text-sm text-muted-foreground">{t('usage.empty')}</Card>
          ) : (
            <>
              <Card className="gap-4 p-6">
                <h2 className="font-display text-xl font-semibold tracking-tight">
                  {t('usage.byModel')}
                </h2>
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[860px]">
                    <thead>
                      <tr className="border-b">
                        <th className={TH}>
                          {t('usage.provider')} / {t('usage.model')}
                        </th>
                        <th className={TH}>{t('usage.type')}</th>
                        <th className={TH_NUM}>{t('usage.calls')}</th>
                        <th className={TH_NUM}>{t('usage.inputTokens')}</th>
                        <th className={TH_NUM}>{t('usage.outputTokens')}</th>
                        <th className={TH_NUM}>{t('usage.avgLatency')}</th>
                        <th className={TH_NUM}>{t('usage.priceInput')}</th>
                        <th className={TH_NUM}>{t('usage.priceOutput')}</th>
                        <th className={TH_NUM}>{t('usage.estimatedCost')}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {summary.by_model.map((row) => {
                        const key = priceKey(row.provider, row.model)
                        return (
                          <ModelRow
                            key={`${key}/${row.kind}`}
                            row={row}
                            price={prices[key]}
                            language={language}
                            onPrice={(field, value) => setPrice(key, field, value)}
                          />
                        )
                      })}
                    </tbody>
                  </table>
                </div>
                <p className="text-xs text-muted-foreground">{t('usage.costHelp')}</p>
                {summary.totals.estimated_calls > 0 && (
                  <p className="text-xs text-muted-foreground">{t('usage.estimatedNote')}</p>
                )}
              </Card>

              <div className="grid gap-6 lg:grid-cols-[2fr_1fr]">
                <Card className="gap-4 p-6">
                  <h2 className="font-display text-xl font-semibold tracking-tight">
                    {t('usage.perDay')}
                  </h2>
                  <div className="max-h-96 overflow-y-auto">
                    <table className="w-full">
                      <thead className="sticky top-0 bg-card">
                        <tr className="border-b">
                          <th className={TH}>{t('usage.day')}</th>
                          <th className={TH}>{t('usage.calls')}</th>
                          <th className={TH_NUM}>{t('usage.inputTokens')}</th>
                          <th className={TH_NUM}>{t('usage.outputTokens')}</th>
                          <th className={TH_NUM}>{t('usage.errors')}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {[...perDay].reverse().map((row) => (
                          <tr key={row.day} className="border-b last:border-b-0">
                            <td className={TD}>{formatDate(`${row.day}T12:00:00Z`, language)}</td>
                            <td className={TD}>
                              <div className="flex items-center gap-2">
                                <span className="w-10 text-right tabular-nums">
                                  {formatCount(row.calls, language)}
                                </span>
                                <span className="h-2 flex-1 rounded-sm bg-muted">
                                  <span
                                    className="block h-2 rounded-sm bg-fern"
                                    style={{ width: `${(row.calls / busiestDay) * 100}%` }}
                                  />
                                </span>
                              </div>
                            </td>
                            <td className={TD_NUM}>{formatCount(row.input_tokens, language)}</td>
                            <td className={TD_NUM}>{formatCount(row.output_tokens, language)}</td>
                            <td className={TD_NUM}>{formatCount(row.errors, language)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </Card>

                <Card className="gap-4 p-6">
                  <h2 className="font-display text-xl font-semibold tracking-tight">
                    {t('usage.byFeature')}
                  </h2>
                  <table className="w-full">
                    <thead>
                      <tr className="border-b">
                        <th className={TH}>{t('usage.feature')}</th>
                        <th className={TH_NUM}>{t('usage.calls')}</th>
                        <th className={TH_NUM}>{t('usage.tokens')}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {summary.by_feature.map((row) => (
                        <tr key={row.feature} className="border-b last:border-b-0">
                          <td className={TD}>
                            <Badge variant="outline" className="font-mono text-[11px]">
                              {row.feature}
                            </Badge>
                          </td>
                          <td className={TD_NUM}>{formatCount(row.calls, language)}</td>
                          <td className={TD_NUM}>
                            {formatCount(row.input_tokens + row.output_tokens, language)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </Card>
              </div>
            </>
          )}
        </>
      )}

      {events && events.total > 0 && (
        <Card className="gap-4 p-6">
          <h2 className="font-display text-xl font-semibold tracking-tight">
            {t('usage.recentCalls')}
          </h2>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px]">
              <thead>
                <tr className="border-b">
                  <th className={TH}>{t('usage.time')}</th>
                  <th className={TH}>{t('usage.feature')}</th>
                  <th className={TH}>
                    {t('usage.provider')} / {t('usage.model')}
                  </th>
                  <th className={TH_NUM}>{t('usage.tokens')}</th>
                  <th className={TH_NUM}>{t('usage.latency')}</th>
                  <th className={TH}>{t('usage.status')}</th>
                </tr>
              </thead>
              <tbody>
                {events.events.map((event, index) => (
                  <tr key={event.id ?? index} className="border-b last:border-b-0">
                    <td className={TD}>{formatDateTime(event.created, language)}</td>
                    <td className={TD}>
                      <Badge variant="outline" className="font-mono text-[11px]">
                        {event.feature}
                      </Badge>
                    </td>
                    <td className={TD}>
                      {event.provider}
                      {event.model && (
                        <span className="font-mono text-xs text-muted-foreground">
                          {' '}
                          {event.model}
                        </span>
                      )}
                    </td>
                    <td className={TD_NUM}>
                      {event.tokens_estimated && <span aria-hidden="true">~</span>}
                      {formatCount(event.input_tokens, language)} /{' '}
                      {formatCount(event.output_tokens, language)}
                    </td>
                    <td className={TD_NUM}>{formatLatency(event.latency_ms, language)}</td>
                    <td className={TD}>
                      <EventStatusBadge event={event} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pager
            total={events.total}
            limit={EVENTS_PAGE_SIZE}
            offset={offset}
            onChange={setOffset}
          />
        </Card>
      )}
    </>
  )
}
