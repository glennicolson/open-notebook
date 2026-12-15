import type { TFunction } from 'i18next'

import {
  CHAT_TOP_K_MAX,
  CHAT_TOP_K_MIN,
  type RerankMode,
  type RetrievalMode,
  type Threshold,
} from '@/lib/api/chat-settings'

export interface Option<Value extends string> {
  value: Value
  label: string
}

// Literal keys on purpose: the locale test looks for every key in the source.

export const retrievalModeOptions = (t: TFunction): Option<RetrievalMode>[] => [
  { value: 'auto', label: t('chatFeatures.notebookSettings.modeAuto') },
  { value: 'full', label: t('chatFeatures.notebookSettings.modeFull') },
  { value: 'hybrid', label: t('chatFeatures.notebookSettings.modeHybrid') },
  { value: 'graph', label: t('chatFeatures.notebookSettings.modeGraph') },
]

export const thresholdOptions = (t: TFunction): Option<Threshold>[] => [
  { value: 'off', label: t('chatFeatures.notebookSettings.thresholdOff') },
  { value: 'low', label: t('chatFeatures.notebookSettings.thresholdLow') },
  { value: 'medium', label: t('chatFeatures.notebookSettings.thresholdMedium') },
  { value: 'high', label: t('chatFeatures.notebookSettings.thresholdHigh') },
]

export const rerankOptions = (t: TFunction): Option<RerankMode>[] => [
  { value: 'off', label: t('chatFeatures.notebookSettings.rerankOff') },
  { value: 'model', label: t('chatFeatures.notebookSettings.rerankModel') },
  { value: 'llm', label: t('chatFeatures.notebookSettings.rerankLlm') },
  { value: 'auto', label: t('chatFeatures.notebookSettings.rerankAuto') },
]

export const labelOf = <Value extends string>(options: Option<Value>[], value: Value) =>
  options.find((option) => option.value === value)?.label ?? value

/** Select value for "use the default" (Radix Select does not accept ''). */
export const DEFAULT_VALUE = '__default__'

/** Parse a top-k field: empty or invalid gives null; numbers are clamped to 1-40. */
export function parseTopK(value: string): number | null {
  const parsed = Number.parseInt(value, 10)
  if (Number.isNaN(parsed)) return null
  return Math.min(CHAT_TOP_K_MAX, Math.max(CHAT_TOP_K_MIN, parsed))
}
