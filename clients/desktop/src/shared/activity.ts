// Activity feed -> desktop notification text, plus the filtering that keeps the
// app from notifying about jobs that finished before it started (or twice).

import type { ActivityEvent } from './types';

export const ACTIVITY_POLL_MS = 45_000;

export interface NotificationText {
  title: string;
  body: string;
}

const LABELS: Record<string, { completed: string; failed: string }> = {
  podcast: { completed: 'Podcast ready', failed: 'Podcast failed' },
  source: { completed: 'Source processed', failed: 'Source processing failed' },
  artifact: { completed: 'Studio artifact ready', failed: 'Studio artifact failed' },
};

function clip(s: string, max: number): string {
  const oneLine = s.replace(/\s+/g, ' ').trim();
  return oneLine.length > max ? `${oneLine.slice(0, max - 1).trimEnd()}…` : oneLine;
}

/** e.g. { title: 'Open Notebook', body: 'Podcast ready: Weekly digest' } */
export function notificationForEvent(ev: ActivityEvent): NotificationText {
  const label = LABELS[ev.kind] ?? { completed: 'Job finished', failed: 'Job failed' };
  const verb = ev.status === 'failed' ? label.failed : label.completed;
  const name = clip((ev.title ?? '').toString(), 120) || 'Untitled';
  return { title: 'Open Notebook', body: `${verb}: ${name}` };
}

function parseTime(s: string | undefined | null): number | null {
  if (!s) return null;
  const t = Date.parse(s);
  return Number.isNaN(t) ? null : t;
}

export function eventKey(ev: ActivityEvent): string {
  return `${ev.kind}|${ev.id}|${ev.status}|${ev.finished_at ?? ''}`;
}

/**
 * Keeps events that finished at/after `startedAt` (ISO time of app start, in server
 * time when known) and that were not already shown. Adds the kept keys to `seen`.
 */
export function selectNewEvents(
  events: ActivityEvent[] | null | undefined,
  startedAt: string,
  seen: Set<string>,
): ActivityEvent[] {
  const start = parseTime(startedAt);
  const out: ActivityEvent[] = [];
  for (const ev of events ?? []) {
    if (!ev || typeof ev.id !== 'string' || typeof ev.kind !== 'string') continue;
    if (ev.status !== 'completed' && ev.status !== 'failed') continue;
    const finished = parseTime(ev.finished_at);
    if (start !== null && finished !== null && finished < start) continue;
    const key = eventKey(ev);
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(ev);
  }
  return out;
}
