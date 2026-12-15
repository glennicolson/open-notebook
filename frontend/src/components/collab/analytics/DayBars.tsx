'use client'

import type { DayCount } from '@/lib/types/shared-library'
import { cn } from '@/lib/utils'

/** A small bar per day; each bar's title gives the day and its count. */
export function DayBars({
  days,
  label,
  className,
}: {
  days: DayCount[]
  label: string
  className?: string
}) {
  const highest = Math.max(1, ...days.map((d) => d.count))
  return (
    <div
      role="img"
      aria-label={label}
      className={cn('flex h-16 items-end gap-px rounded-md bg-muted/40 p-1', className)}
    >
      {days.map((d) => (
        <div
          key={d.day}
          title={`${d.day}: ${d.count}`}
          className="flex-1 rounded-sm bg-primary/70"
          style={{ height: `${d.count === 0 ? 2 : Math.max(6, (d.count / highest) * 100)}%` }}
        />
      ))}
    </div>
  )
}

export function StatTile({ label, value }: { label: string; value: number | string }) {
  return (
    <div className="rounded-md border p-3">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="font-display text-2xl font-semibold tabular-nums">{value}</p>
    </div>
  )
}

export const DAY_CHOICES = [7, 30, 90, 365] as const
