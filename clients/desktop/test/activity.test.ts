import { describe, expect, it } from 'vitest';

import { notificationForEvent, selectNewEvents } from '../src/shared/activity';
import { errorFromException, errorFromStatus, parseRetryAfter } from '../src/shared/errors';
import type { ActivityEvent } from '../src/shared/types';

const ev = (over: Partial<ActivityEvent>): ActivityEvent => ({
  kind: 'podcast',
  id: 'episode:1',
  title: 'Weekly digest',
  status: 'completed',
  finished_at: '2026-12-15T10:00:30Z',
  web_path: '/podcasts',
  ...over,
});

describe('notificationForEvent', () => {
  it.each([
    [ev({}), 'Podcast ready: Weekly digest'],
    [ev({ status: 'failed' }), 'Podcast failed: Weekly digest'],
    [ev({ kind: 'source', title: 'Paper' }), 'Source processed: Paper'],
    [ev({ kind: 'source', status: 'failed', title: 'Paper' }), 'Source processing failed: Paper'],
    [ev({ kind: 'artifact', title: 'Briefing' }), 'Studio artifact ready: Briefing'],
    [ev({ kind: 'artifact', status: 'failed', title: 'Briefing' }), 'Studio artifact failed: Briefing'],
    [ev({ kind: 'mystery', title: 'X' }), 'Job finished: X'],
    [ev({ title: null }), 'Podcast ready: Untitled'],
  ])('%#', (event, body) => {
    expect(notificationForEvent(event)).toEqual({ title: 'Open Notebook', body });
  });

  it('collapses whitespace and clips long titles', () => {
    const n = notificationForEvent(ev({ title: `a\n\nb ${'x'.repeat(500)}` }));
    expect(n.body.startsWith('Podcast ready: a b x')).toBe(true);
    expect(n.body.length).toBeLessThan(150);
  });
});

describe('selectNewEvents', () => {
  const start = '2026-12-15T10:00:00Z';

  it('drops events that finished before app start and duplicates', () => {
    const seen = new Set<string>();
    const events = [
      ev({ id: 'old', finished_at: '2026-12-15T09:59:59Z' }),
      ev({ id: 'new' }),
      ev({ id: 'new' }),
      ev({ id: 'running', status: 'running' }),
    ];
    expect(selectNewEvents(events, start, seen).map((e) => e.id)).toEqual(['new']);
    // A later poll returning the same event does not notify again.
    expect(selectNewEvents([ev({ id: 'new' })], start, seen)).toEqual([]);
  });

  it('accepts events without a finish time and tolerates junk', () => {
    const seen = new Set<string>();
    const junk = [null, { kind: 'source' }] as unknown as ActivityEvent[];
    expect(selectNewEvents([...junk, ev({ id: 'x', finished_at: undefined })], start, seen).map((e) => e.id)).toEqual(['x']);
    expect(selectNewEvents(undefined, start, seen)).toEqual([]);
  });
});

describe('errors', () => {
  it('maps status codes to clear messages', () => {
    expect(errorFromStatus(401).kind).toBe('auth');
    expect(errorFromStatus(401).message).toMatch(/access key/);
    const rl = errorFromStatus(429, undefined, 12);
    expect(rl).toMatchObject({ kind: 'rate_limit', retryAfterSeconds: 12 });
    expect(rl.message).toMatch(/12 s/);
    expect(errorFromStatus(500, 'boom').message).toMatch(/boom/);
  });

  it('parses Retry-After seconds and dates', () => {
    expect(parseRetryAfter('30')).toBe(30);
    expect(parseRetryAfter('Tue, 15 Dec 2026 10:01:00 GMT', Date.parse('2026-12-15T10:00:00Z'))).toBe(60);
    expect(parseRetryAfter('soon')).toBeUndefined();
    expect(parseRetryAfter(null)).toBeUndefined();
  });

  it('maps fetch failures', () => {
    const timeout = Object.assign(new Error('timed out'), { name: 'TimeoutError' });
    expect(errorFromException(timeout, 180_000)).toMatchObject({ kind: 'timeout', message: expect.stringMatching(/180 s/) });
    const refused = Object.assign(new TypeError('fetch failed'), { cause: { code: 'ECONNREFUSED' } });
    expect(errorFromException(refused, 1000)).toMatchObject({ kind: 'network', message: expect.stringMatching(/ECONNREFUSED/) });
  });
});
