import { describe, it, expect } from 'vitest'
import {
  estimateCost,
  fillDays,
  formatBytes,
  formatCost,
  formatCount,
  formatLatency,
  parsePrice,
  priceKey,
  rangeStart,
  rowCost,
} from './usage-format'
import { UsageByModel } from '@/lib/types/usage'

const row = (overrides: Partial<UsageByModel> = {}): UsageByModel => ({
  provider: 'openai',
  model: 'gpt-x',
  kind: 'llm',
  calls: 1,
  input_tokens: 1_000_000,
  output_tokens: 500_000,
  errors: 0,
  estimated_calls: 0,
  avg_latency_ms: 0,
  ...overrides,
})

describe('formatBytes', () => {
  it('uses decimal units', () => {
    expect(formatBytes(0, 'en-US')).toBe('0 B')
    expect(formatBytes(999, 'en-US')).toBe('999 B')
    expect(formatBytes(1500, 'en-US')).toBe('1.5 KB')
    expect(formatBytes(2_340_000, 'en-US')).toBe('2.3 MB')
    expect(formatBytes(150_000_000, 'en-US')).toBe('150 MB')
  })

  it('formats digits in the UI language', () => {
    expect(formatBytes(1500, 'de-DE')).toBe('1,5 KB')
  })

  it('treats a missing or negative size as zero', () => {
    expect(formatBytes(-5, 'en-US')).toBe('0 B')
    expect(formatBytes(Number.NaN, 'en-US')).toBe('0 B')
  })
})

describe('formatCount and formatLatency', () => {
  it('groups thousands', () => {
    expect(formatCount(1234567, 'en-US')).toBe('1,234,567')
  })

  it('switches from milliseconds to seconds', () => {
    expect(formatLatency(0, 'en-US')).toBe('0 ms')
    expect(formatLatency(849.6, 'en-US')).toBe('850 ms')
    expect(formatLatency(2400, 'en-US')).toBe('2.4 s')
  })
})

describe('date range', () => {
  const now = new Date('2026-03-10T23:30:00Z')

  it('starts days-1 before today so today is included', () => {
    expect(rangeStart(1, now)).toBe('2026-03-10')
    expect(rangeStart(7, now)).toBe('2026-03-04')
    expect(rangeStart(30, now)).toBe('2026-02-09')
  })

  it('fills the days nothing was recorded on', () => {
    const filled = fillDays(
      [{ day: '2026-03-09', calls: 4, input_tokens: 10, output_tokens: 2, errors: 1, estimated_calls: 0, avg_latency_ms: 5 }],
      3,
      now,
    )
    expect(filled.map((r) => r.day)).toEqual(['2026-03-08', '2026-03-09', '2026-03-10'])
    expect(filled.map((r) => r.calls)).toEqual([0, 4, 0])
  })
})

describe('cost estimate', () => {
  it('is null until the user enters a price', () => {
    expect(rowCost(row(), undefined)).toBeNull()
    expect(rowCost(row(), {})).toBeNull()
    expect(estimateCost([row()], {})).toBeNull()
  })

  it('multiplies tokens by the price per million', () => {
    expect(rowCost(row(), { input: 2, output: 8 })).toBe(6)
    expect(rowCost(row(), { input: 2 })).toBe(2)
  })

  it('sums only the models that have a price', () => {
    const rows = [row(), row({ provider: 'ollama', model: 'llama3' })]
    const prices = { [priceKey('openai', 'gpt-x')]: { input: 1, output: 1 } }
    expect(estimateCost(rows, prices)).toBe(1.5)
  })

  it('counts a zero price as a price', () => {
    expect(estimateCost([row()], { 'openai/gpt-x': { input: 0, output: 0 } })).toBe(0)
  })

  it('formats without a currency, with more digits for small amounts', () => {
    expect(formatCost(12.5, 'en-US')).toBe('12.50')
    expect(formatCost(0.00321, 'en-US')).toBe('0.0032')
    expect(formatCost(0, 'en-US')).toBe('0.00')
  })
})

describe('parsePrice', () => {
  it('accepts numbers with a dot or a comma', () => {
    expect(parsePrice('2.5')).toBe(2.5)
    expect(parsePrice(' 0,15 ')).toBe(0.15)
    expect(parsePrice('0')).toBe(0)
  })

  it('treats empty, negative and non-numeric input as no price', () => {
    expect(parsePrice('')).toBeUndefined()
    expect(parsePrice('   ')).toBeUndefined()
    expect(parsePrice('-1')).toBeUndefined()
    expect(parsePrice('abc')).toBeUndefined()
  })
})
