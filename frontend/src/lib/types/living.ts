// Types for private podcast feeds, notebook feeds (watchers), briefings and
// source discovery. They mirror the API responses.

export interface PodcastFeed {
  id: string
  scope: string
  notebook_id?: string | null
  notebook_name?: string | null
  token_hint: string
  created?: string | null
  updated?: string | null
  last_accessed?: string | null
  /** Only in the response that creates or rotates the feed. */
  url?: string | null
}

export type WatcherKind = 'rss' | 'folder' | 'zotero'
export type WatcherStatus = 'never' | 'ok' | 'partial' | 'error'

export interface Watcher {
  id: string
  notebook_id: string
  kind: WatcherKind
  name: string
  config: {
    url?: string
    path?: string
    library_type?: 'user' | 'group'
    library_id?: string
    collection_key?: string | null
  }
  has_api_key: boolean
  interval_minutes: number
  max_items: number
  paused: boolean
  last_run_at?: string | null
  last_status: WatcherStatus | string
  last_error?: string | null
  last_added: number
  total_added: number
  next_run_at?: string | null
  created?: string | null
}

export interface WatcherInput {
  kind: WatcherKind
  name: string
  url?: string
  path?: string
  library_type?: 'user' | 'group'
  library_id?: string
  collection_key?: string
  api_key?: string
  interval_minutes: number
  max_items: number
}

export interface WatcherOptions {
  folder_watching_enabled: boolean
  watch_dirs: string[]
  scheduler: 'worker' | 'api' | 'off'
}

export interface Briefing {
  id?: string | null
  notebook_id: string
  enabled: boolean
  frequency: 'daily' | 'weekly'
  time: string
  weekday: number
  timezone: string
  skip_when_empty: boolean
  make_podcast: boolean
  episode_profile?: string | null
  last_briefing_at?: string | null
  last_run_at?: string | null
  last_status: string
  last_error?: string | null
  last_note_id?: string | null
  next_run_at?: string | null
}

export type BriefingInput = Partial<
  Pick<
    Briefing,
    | 'enabled'
    | 'frequency'
    | 'time'
    | 'weekday'
    | 'timezone'
    | 'skip_when_empty'
    | 'make_podcast'
    | 'episode_profile'
  >
>

export interface DiscoveryProvider {
  name: string
  label: string
  description: string
  requires_config: boolean
  configured: boolean
  enabled: boolean
}

export interface DiscoverySettings {
  searxng_url?: string | null
  enabled_providers: string[]
}

export interface DiscoveryCandidate {
  title: string
  url: string
  snippet: string
  provider: string
  date?: string | null
  authors?: string | null
  query?: string | null
  score: number
  added_source_id?: string | null
}

export interface DiscoveryRun {
  id: string
  notebook_id: string
  question: string
  providers: string[]
  suggest_queries: boolean
  status: 'queued' | 'running' | 'completed' | 'failed' | string
  progress: { stage?: string; done?: number; total?: number; already_in_notebook?: number }
  queries: string[]
  warnings: string[]
  error?: string | null
  candidate_count: number
  candidates?: DiscoveryCandidate[] | null
  report_status?: string | null
  report_error?: string | null
  report_note_id?: string | null
  created?: string | null
  updated?: string | null
}

export interface AddCandidatesResult {
  added: { url: string; source_id: string }[]
  skipped: { url: string; reason: string }[]
  report_command_id?: string | null
}

export const ACTIVE_DISCOVERY_STATUSES = ['queued', 'running']
export const ACTIVE_REPORT_STATUSES = ['queued', 'waiting', 'writing']
