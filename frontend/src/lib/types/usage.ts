// Usage log and privacy ledger (ADR-020). Mirrors api/routers/usage.py and
// api/routers/privacy.py. Derived from the API schema: see
// src/lib/api/schema.ts.
import type { ApiRequest, ApiResponse } from '@/lib/api/schema'

export type UsageTotals = ApiResponse<'UsageTotals'>

export type UsageByDay = ApiResponse<'UsageByDay'>

export type UsageByModel = ApiResponse<'UsageByModel'>

export type UsageByFeature = ApiResponse<'UsageByFeature'>

export type UsageSummary = ApiResponse<'UsageSummaryResponse'>

export type UsageEvent = ApiResponse<'UsageEvent'>

export type UsageEventsPage = ApiResponse<'UsageEventsResponse'>

/**
 * `local_only_locked` / `recording_locked` are true when the server
 * environment forces the setting, so it cannot be changed here.
 */
export type PrivacyStatus = ApiResponse<'PrivacyStatusResponse'>

export type PrivacySettingsUpdate = ApiRequest<'PrivacySettingsUpdate'>

export type EgressHost = ApiResponse<'EgressHost'>

export type PrivacySummary = ApiResponse<'PrivacySummaryResponse'>

export type LedgerDestination = 'all' | 'local' | 'external'

export interface LedgerFilters {
  destination: LedgerDestination
  provider?: string
  start?: string
  end?: string
  limit: number
  offset: number
}
