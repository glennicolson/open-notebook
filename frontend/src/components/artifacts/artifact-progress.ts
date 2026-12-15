import type { TFunction } from 'i18next'

import type { Artifact } from '@/lib/types/artifacts'

/** Steps a long-running output reports while it is being made. */
const STEP_KEYS: Record<string, string> = {
  illustration: 'outputs.progress.steps.illustration',
  panels: 'outputs.progress.steps.panels',
  page: 'outputs.progress.steps.page',
  narration: 'outputs.progress.steps.narration',
  render: 'outputs.progress.steps.render',
  code: 'outputs.progress.steps.code',
  repair: 'outputs.progress.steps.repair',
  explain: 'outputs.progress.steps.explain',
}

/**
 * "Drawing the panels · 2 of 6" for an artifact that reports progress, or
 * null when it reports none. Unknown steps fall back to a generic label.
 */
export function progressLabel(progress: Artifact['progress'], t: TFunction): string | null {
  if (!progress || (!progress.step && !progress.total)) return null
  const step = progress.step ? t(STEP_KEYS[progress.step] ?? 'outputs.progress.working') : t('outputs.progress.working')
  if (progress.total && progress.total > 0) {
    const count = t('outputs.progress.count', { done: progress.done ?? 0, total: progress.total })
    return `${step} · ${count}`
  }
  return step
}
