import { UsageByDay, UsageByModel } from '@/lib/types/usage'

const BYTE_UNITS = ['B', 'KB', 'MB', 'GB', 'TB'] as const

/** "1.5 MB". Decimal units (1 MB = 1,000,000 bytes), digits in the UI language. */
export function formatBytes(bytes: number, language: string): string {
  let value = Math.max(0, bytes || 0)
  let unit = 0
  while (value >= 1000 && unit < BYTE_UNITS.length - 1) {
    value /= 1000
    unit += 1
  }
  const digits = unit === 0 || value >= 100 ? 0 : 1
  const number = new Intl.NumberFormat(language, {
    maximumFractionDigits: digits,
  }).format(value)
  return `${number} ${BYTE_UNITS[unit]}`
}

export function formatCount(value: number, language: string): string {
  return new Intl.NumberFormat(language).format(value || 0)
}

/** "850 ms" below a second, "2.4 s" above. */
export function formatLatency(ms: number, language: string): string {
  if (!ms || ms < 0) return `0 ms`
  if (ms < 1000) {
    return `${new Intl.NumberFormat(language, { maximumFractionDigits: 0 }).format(ms)} ms`
  }
  return `${new Intl.NumberFormat(language, { maximumFractionDigits: 1 }).format(ms / 1000)} s`
}

/** First day (YYYY-MM-DD, UTC) of a range covering the last `days` days. */
export function rangeStart(days: number, now: Date = new Date()): string {
  const start = new Date(
    Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() - (days - 1)),
  )
  return start.toISOString().slice(0, 10)
}

const EMPTY_DAY = {
  calls: 0,
  input_tokens: 0,
  output_tokens: 0,
  errors: 0,
  estimated_calls: 0,
  avg_latency_ms: 0,
}

/** One row per UTC day in the range, zero-filled where nothing was recorded. */
export function fillDays(byDay: UsageByDay[], days: number, now: Date = new Date()): UsageByDay[] {
  const known = new Map(byDay.map((row) => [row.day, row]))
  const filled: UsageByDay[] = []
  for (let offset = days - 1; offset >= 0; offset -= 1) {
    const date = new Date(
      Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() - offset),
    )
    const day = date.toISOString().slice(0, 10)
    filled.push(known.get(day) ?? { day, ...EMPTY_DAY })
  }
  return filled
}

export interface ModelPrice {
  /** Price per million input tokens, in whatever currency the user thinks in. */
  input?: number
  /** Price per million output tokens. */
  output?: number
}

export function priceKey(provider: string, model: string): string {
  return `${provider}/${model}`
}

/** Cost of one row at the user's price, or null when no price was entered. */
export function rowCost(row: UsageByModel, price: ModelPrice | undefined): number | null {
  if (!price || (price.input === undefined && price.output === undefined)) return null
  return (
    (row.input_tokens * (price.input ?? 0) + row.output_tokens * (price.output ?? 0)) / 1_000_000
  )
}

/** Sum over the rows that have a price. Null when none has one. */
export function estimateCost(
  rows: UsageByModel[],
  prices: Record<string, ModelPrice>,
): number | null {
  let total: number | null = null
  for (const row of rows) {
    const cost = rowCost(row, prices[priceKey(row.provider, row.model)])
    if (cost !== null) total = (total ?? 0) + cost
  }
  return total
}

/** A plain number: the app does not know which currency the prices are in. */
export function formatCost(value: number, language: string): string {
  const digits = value !== 0 && Math.abs(value) < 1 ? 4 : 2
  return new Intl.NumberFormat(language, {
    minimumFractionDigits: 2,
    maximumFractionDigits: digits,
  }).format(value)
}

/** Parse a price field. Empty, negative or non-numeric input means "no price". */
export function parsePrice(text: string): number | undefined {
  const trimmed = text.trim().replace(',', '.')
  if (trimmed === '') return undefined
  const value = Number(trimmed)
  return Number.isFinite(value) && value >= 0 ? value : undefined
}
