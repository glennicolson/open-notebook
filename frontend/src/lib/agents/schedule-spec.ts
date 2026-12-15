/**
 * Schedule form state <-> the API's schedule spec (interval / daily /
 * weekly / cron, see open_notebook/scheduler/spec.py). Weekdays are 0 =
 * Monday ... 6 = Sunday, as the server expects.
 */

export type ScheduleKind = 'daily' | 'weekly' | 'interval' | 'cron'

export interface ScheduleDraft {
  kind: ScheduleKind
  time: string
  weekday: number
  minutes: number
  expr: string
}

export interface ScheduleSpecPayload {
  kind: ScheduleKind
  time?: string
  weekday?: number
  minutes?: number
  expr?: string
}

export const DEFAULT_SCHEDULE: ScheduleDraft = {
  kind: 'weekly',
  time: '07:00',
  weekday: 0,
  minutes: 1440,
  expr: '0 7 * * 1',
}

export function buildSpec(draft: ScheduleDraft): ScheduleSpecPayload {
  switch (draft.kind) {
    case 'daily':
      return { kind: 'daily', time: draft.time }
    case 'weekly':
      return { kind: 'weekly', time: draft.time, weekday: draft.weekday }
    case 'interval':
      return { kind: 'interval', minutes: Math.max(5, Math.round(draft.minutes)) }
    case 'cron':
      return { kind: 'cron', expr: draft.expr.trim().split(/\s+/).join(' ') }
  }
}

export function draftFromSpec(spec: Record<string, unknown> | null | undefined): ScheduleDraft {
  const kind = spec?.kind
  if (kind !== 'daily' && kind !== 'weekly' && kind !== 'interval' && kind !== 'cron') {
    return { ...DEFAULT_SCHEDULE }
  }
  return {
    kind,
    time: typeof spec?.time === 'string' ? spec.time : DEFAULT_SCHEDULE.time,
    weekday: typeof spec?.weekday === 'number' ? spec.weekday : DEFAULT_SCHEDULE.weekday,
    minutes: typeof spec?.minutes === 'number' ? spec.minutes : DEFAULT_SCHEDULE.minutes,
    expr: typeof spec?.expr === 'string' ? spec.expr : DEFAULT_SCHEDULE.expr,
  }
}

/** True when a cron expression has the five fields the server reads. */
export function looksLikeCron(expr: string): boolean {
  return expr.trim().split(/\s+/).filter(Boolean).length === 5
}

/** Email addresses typed one per line or separated by commas. */
export function parseRecipients(text: string): string[] {
  return Array.from(
    new Set(
      text
        .split(/[\n,;]+/)
        .map((item) => item.trim())
        .filter(Boolean)
    )
  )
}
