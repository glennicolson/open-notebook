// Polls GET /api/clients/activity every 45 s and shows a desktop notification per
// finished job. Jobs that finished before the app started are never announced.

import { Notification } from 'electron';

import { ACTIVITY_POLL_MS, notificationForEvent, selectNewEvents } from '../shared/activity';
import type { ActivityEvent } from '../shared/types';
import { webUrl } from '../shared/url';
import * as api from './api';
import type { Connection } from './api';

export interface ActivityPollerDeps {
  connection: () => Promise<Connection>;
  serverUrl: () => string;
  enabled: () => boolean;
  /** Focuses the main window and loads the URL. */
  openInMain: (url: string) => void;
}

export class ActivityPoller {
  private timer: NodeJS.Timeout | null = null;
  private since: string | null = null;
  private startedAt: string | null = null;
  private readonly seen = new Set<string>();
  /** Keeps notifications referenced so their click handlers are not garbage-collected. */
  private readonly live = new Set<Notification>();
  private running = false;
  private generation = 0;
  private authWarned = false;

  constructor(private readonly deps: ActivityPollerDeps) {}

  /** (Re)starts polling from "now". Call after start-up and whenever settings change. */
  restart(): void {
    this.stop();
    if (!this.deps.enabled() || !this.deps.serverUrl() || !Notification.isSupported()) return;
    this.running = true;
    const gen = ++this.generation;
    this.authWarned = false;
    void this.init(gen);
  }

  stop(): void {
    this.running = false;
    this.generation++;
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    this.since = null;
  }

  private async init(gen: number): Promise<void> {
    // Prefer the server's clock as "app start" so clock skew cannot replay old jobs.
    const ping = await api.ping(await this.deps.connection());
    if (gen !== this.generation) return;
    const serverNow = ping.ok && typeof ping.data.server_time === 'string' ? ping.data.server_time : null;
    this.startedAt ??= serverNow ?? new Date().toISOString();
    this.since = serverNow ?? new Date().toISOString();
    this.schedule(gen, ACTIVITY_POLL_MS);
  }

  private schedule(gen: number, delay: number): void {
    if (!this.running || gen !== this.generation) return;
    this.timer = setTimeout(() => void this.poll(gen), delay);
  }

  private async poll(gen: number): Promise<void> {
    if (!this.running || gen !== this.generation || !this.since) return;
    const res = await api.activity(await this.deps.connection(), this.since);
    if (gen !== this.generation) return;

    let delay = ACTIVITY_POLL_MS;
    if (res.ok) {
      if (typeof res.data?.now === 'string') this.since = res.data.now;
      const events = selectNewEvents(Array.isArray(res.data?.events) ? res.data.events : [], this.startedAt ?? this.since, this.seen);
      for (const ev of events) this.notify(ev);
      this.authWarned = false;
    } else if (res.error.kind === 'rate_limit' && res.error.retryAfterSeconds) {
      delay = Math.max(delay, res.error.retryAfterSeconds * 1000);
    } else if (res.error.kind === 'auth' && !this.authWarned) {
      this.authWarned = true;
      console.warn('[activity] the server rejected the access key; notifications are paused until it is fixed.');
    }
    this.schedule(gen, delay);
  }

  private notify(ev: ActivityEvent): void {
    if (!this.deps.enabled()) return;
    const { title, body } = notificationForEvent(ev);
    const n = new Notification({ title, body, silent: false });
    const server = this.deps.serverUrl();
    const target = ev.web_path && server ? webUrl(server, ev.web_path) : null;
    n.on('click', () => {
      this.live.delete(n);
      if (target) this.deps.openInMain(target);
      else if (server) this.deps.openInMain(server);
    });
    n.on('close', () => this.live.delete(n));
    this.live.add(n);
    if (this.live.size > 50) {
      const oldest = this.live.values().next().value;
      if (oldest) this.live.delete(oldest);
    }
    n.show();
  }
}
