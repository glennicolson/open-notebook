import type { TFunction } from 'i18next'

import type { CardState, Rating } from '@/lib/types/study'

// Literal keys: the unused-key test looks for each one in the source.
export const CARD_STATE_KEYS: Record<CardState, string> = {
  new: 'study.stateNew',
  learning: 'study.stateLearning',
  review: 'study.stateReview',
  relearning: 'study.stateRelearning',
}

export const RATINGS: Array<{ rating: Rating; key: string; interval: 'again' | 'hard' | 'good' | 'easy'; className: string }> = [
  { rating: 1, key: 'study.gradeAgain', interval: 'again', className: 'border-destructive text-destructive hover:bg-destructive-tint' },
  { rating: 2, key: 'study.gradeHard', interval: 'hard', className: 'border-warn text-warn hover:bg-warn-tint' },
  { rating: 3, key: 'study.gradeGood', interval: 'good', className: 'border-fern text-fern hover:bg-fern-tint' },
  { rating: 4, key: 'study.gradeEasy', interval: 'easy', className: 'border-teal text-teal hover:bg-muted' },
]

/** "10 min", "3 d", "1.4 mo": how long until a card comes back. */
export function formatInterval(seconds: number, t: TFunction): string {
  const minutes = seconds / 60
  if (minutes < 60) return t('study.intervalMinutes', { count: Math.max(1, Math.round(minutes)) })
  const hours = minutes / 60
  if (hours < 24) return t('study.intervalHours', { count: Math.round(hours) })
  const days = hours / 24
  if (days < 31) return t('study.intervalDays', { count: Math.round(days) })
  if (days < 365) return t('study.intervalMonths', { count: Math.round((days / 30.44) * 10) / 10 })
  return t('study.intervalYears', { count: Math.round((days / 365.25) * 10) / 10 })
}
