import type { TFunction } from 'i18next'
import { describe, expect, it } from 'vitest'

import { formatInterval } from './study-labels'

const t = ((key: string, options?: { count: number }) => `${key}:${options?.count}`) as unknown as TFunction

describe('formatInterval', () => {
  it('picks the unit that fits', () => {
    expect(formatInterval(20, t)).toBe('study.intervalMinutes:1')
    expect(formatInterval(600, t)).toBe('study.intervalMinutes:10')
    expect(formatInterval(3 * 3600, t)).toBe('study.intervalHours:3')
    expect(formatInterval(2 * 86400, t)).toBe('study.intervalDays:2')
    expect(formatInterval(46 * 86400, t)).toBe('study.intervalMonths:1.5')
    expect(formatInterval(498 * 86400, t)).toBe('study.intervalYears:1.4')
  })
})
