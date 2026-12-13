export type CardState = 'new' | 'learning' | 'review' | 'relearning'
/** 1 again, 2 hard, 3 good, 4 easy. */
export type Rating = 1 | 2 | 3 | 4

export interface StudyCard {
  id: string
  notebook_id: string
  artifact_id?: string | null
  front: string
  back: string
  tags: string[]
  source_id?: string | null
  quote?: string | null
  char_start?: number | null
  char_end?: number | null
  suspended: boolean
  state: CardState
  due?: string | null
  last_review?: string | null
  stability?: number | null
  difficulty?: number | null
  reps: number
  lapses: number
  /** Seconds until next due for each grade; present on queue cards. */
  intervals?: { again: number; hard: number; good: number; easy: number } | null
}

export interface NotebookDue {
  notebook_id: string
  name: string
  due: number
  new: number
  total: number
  suspended: number
}

export interface StudySummary {
  due: number
  new: number
  total: number
  new_left_today: number
  reviewed_today: number
  streak: number
  notebooks: NotebookDue[]
}

export interface DailyStat {
  day: string
  reviews: number
  again: number
  hard: number
  good: number
  easy: number
}

export interface StudyStats {
  today: string
  reviewed_today: number
  streak: number
  retention: number | null
  total_reviews: number
  daily: DailyStat[]
}

export type QuizQuestionType = 'multiple_choice' | 'short_answer' | 'fill_blank'

/** A quiz question as shown before submission: no answer. */
export interface QuizQuestion {
  type: QuizQuestionType
  question: string
  options?: string[]
}

export interface QuizQuestionResult {
  index: number
  type?: QuizQuestionType | null
  question?: string | null
  options: string[]
  response: string
  answer?: string | null
  correct: boolean
  explanation?: string | null
  source_id?: string | null
  quote?: string | null
  char_start?: number | null
  char_end?: number | null
}

export interface QuizAttempt {
  id: string
  artifact_id: string
  score: number
  total: number
  created: string
  results: QuizQuestionResult[]
}
