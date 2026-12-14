// Usage log and privacy ledger (ADR-020). Mirrors api/routers/usage.py and
// api/routers/privacy.py.

export interface UsageTotals {
  calls: number
  input_tokens: number
  output_tokens: number
  errors: number
  estimated_calls: number
  avg_latency_ms: number
}

export interface UsageByDay extends UsageTotals {
  day: string
}

export interface UsageByModel extends UsageTotals {
  provider: string
  model: string
  kind: string
}

export interface UsageByFeature extends UsageTotals {
  feature: string
}

export interface UsageSummary {
  start: string
  end: string
  totals: UsageTotals
  by_day: UsageByDay[]
  by_model: UsageByModel[]
  by_feature: UsageByFeature[]
}

export interface UsageEvent {
  id: string | null
  created: string | null
  kind: string
  feature: string
  provider: string
  model: string
  input_tokens: number
  output_tokens: number
  tokens_estimated: boolean
  latency_ms: number
  success: boolean
  blocked: boolean
  error_class: string | null
  dest_host: string
  dest_is_local: boolean
  egress: boolean
  chars_sent: number
  bytes_sent: number
  content_hash: string | null
  notebook_id: string | null
  source_id: string | null
  note_id: string | null
}

export interface UsageEventsPage {
  events: UsageEvent[]
  total: number
  limit: number
  offset: number
}

export interface PrivacyStatus {
  local_only: boolean
  /** True when the server environment forces local-only mode on. */
  local_only_locked: boolean
  local_only_env_var: string
  recording_enabled: boolean
  /** True when the server environment turns recording off. */
  recording_locked: boolean
  recording_env_var: string
  retention_days: number
  allowed_hosts: string[]
  allowed_hosts_env_var: string
}

export interface PrivacySettingsUpdate {
  local_only_mode?: boolean
  recording_enabled?: boolean
  retention_days?: number
}

export interface EgressHost {
  host: string
  is_local: boolean
  providers: string[]
  requests: number
  bytes_sent: number
  last_seen: string | null
}

export interface PrivacySummary {
  start: string
  end: string
  requests: number
  bytes_sent: number
  local_requests: number
  local_bytes_sent: number
  external_requests: number
  external_bytes_sent: number
  blocked_requests: number
  hosts: EgressHost[]
}

export type LedgerDestination = 'all' | 'local' | 'external'

export interface LedgerFilters {
  destination: LedgerDestination
  provider?: string
  start?: string
  end?: string
  limit: number
  offset: number
}
