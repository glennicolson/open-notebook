'use client'

import { useState } from 'react'
import { CheckCircle2, XCircle } from 'lucide-react'

import { PassageLink } from '@/components/artifacts/PassageLink'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { useQuizAttempts, useSubmitQuiz } from '@/lib/hooks/use-study'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { QuizAttempt, QuizQuestion } from '@/lib/types/study'
import { cn } from '@/lib/utils'
import type { ArtifactRendererProps } from './types'
import { asArray, asString } from './types'

/**
 * A quiz: answer, submit, see the score, then review the mistakes with a
 * link to the passage each question came from. Grading happens on the server.
 */
export function QuizRenderer({ artifact }: ArtifactRendererProps) {
  const { t } = useTranslation()
  const questions: QuizQuestion[] = asArray(artifact.data?.questions).map(question => ({
    type: asString(question.type) as QuizQuestion['type'],
    question: asString(question.question),
    options: asArray<unknown>(question.options).map(option => asString(option)),
  }))
  const [responses, setResponses] = useState<Record<number, string>>({})
  const [attempt, setAttempt] = useState<QuizAttempt | null>(null)
  const [mistakesOnly, setMistakesOnly] = useState(false)
  const submit = useSubmitQuiz(artifact.id)
  const { data: attempts } = useQuizAttempts(artifact.id)
  const best = attempts?.length ? Math.max(...attempts.map(item => item.score)) : null

  const answer = (index: number, value: string) => setResponses(previous => ({ ...previous, [index]: value }))
  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault()
    submit.mutate(
      questions.map((_question, index) => ({ index, response: responses[index] ?? '' })),
      { onSuccess: setAttempt }
    )
  }

  if (attempt) {
    const shown = attempt.results.filter(result => !mistakesOnly || !result.correct)
    return (
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-muted px-4 py-3">
          <p className="font-display text-xl font-semibold" data-testid="quiz-score">
            {t('study.quizScore', { score: attempt.score, total: attempt.total })}
          </p>
          <div className="flex items-center gap-4">
            {attempt.score < attempt.total && (
              <label className="inline-flex cursor-pointer items-center gap-2 text-sm">
                <Checkbox checked={mistakesOnly} onCheckedChange={checked => setMistakesOnly(checked === true)} />
                {t('study.quizMistakesOnly')}
              </label>
            )}
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                setAttempt(null)
                setResponses({})
                setMistakesOnly(false)
              }}
            >
              {t('study.quizRetry')}
            </Button>
          </div>
        </div>
        <ol className="space-y-3">
          {shown.map(result => (
            <li
              key={result.index}
              data-correct={result.correct}
              className={cn(
                'rounded-lg border px-4 py-3',
                result.correct ? 'border-border' : 'border-destructive bg-destructive-tint'
              )}
            >
              <p className="flex items-start gap-2 text-sm font-medium">
                {result.correct ? (
                  <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-fern" aria-label={t('study.quizCorrect')} />
                ) : (
                  <XCircle className="mt-0.5 size-4 shrink-0 text-destructive" aria-label={t('study.quizIncorrect')} />
                )}
                <span>
                  {result.index + 1}. {result.question}
                </span>
              </p>
              <dl className="mt-2 space-y-1 pl-6 text-sm">
                <div className="flex gap-2">
                  <dt className="text-muted-foreground">{t('study.quizYourAnswer')}:</dt>
                  <dd>{result.response || t('study.quizNoAnswer')}</dd>
                </div>
                {!result.correct && (
                  <div className="flex gap-2">
                    <dt className="text-muted-foreground">{t('study.quizExpected')}:</dt>
                    <dd className="font-medium">{result.answer}</dd>
                  </div>
                )}
              </dl>
              {result.explanation && <p className="mt-2 pl-6 text-sm text-muted-foreground">{result.explanation}</p>}
              <PassageLink passage={result} className="mt-2 pl-6" />
            </li>
          ))}
        </ol>
      </div>
    )
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      {best !== null && attempts && (
        <p className="text-xs text-muted-foreground">
          {t('study.quizBest', { score: best, total: attempts[0].total, count: attempts.length })}
        </p>
      )}
      <ol className="space-y-4">
        {questions.map((question, index) => (
          <li key={index} className="rounded-lg border border-border px-4 py-3">
            <p id={`quiz-question-${index}`} className="text-sm font-medium">
              {index + 1}. {question.question}
            </p>
            {question.type === 'multiple_choice' ? (
              <div role="radiogroup" aria-labelledby={`quiz-question-${index}`} className="mt-3 space-y-2">
                {(question.options ?? []).map((option, position) => (
                  <label key={position} className="flex cursor-pointer items-center gap-2 text-sm">
                    <input
                      type="radio"
                      name={`quiz-${artifact.id}-${index}`}
                      value={option}
                      checked={responses[index] === option}
                      onChange={() => answer(index, option)}
                      className="accent-primary"
                    />
                    {option}
                  </label>
                ))}
              </div>
            ) : (
              <Input
                className="mt-3 max-w-md"
                aria-labelledby={`quiz-question-${index}`}
                placeholder={question.type === 'fill_blank' ? t('study.quizFillBlank') : t('study.quizShortAnswer')}
                value={responses[index] ?? ''}
                onChange={event => answer(index, event.target.value)}
                autoComplete="off"
              />
            )}
          </li>
        ))}
      </ol>
      <Button type="submit" disabled={submit.isPending || questions.length === 0}>
        {t('study.quizSubmit')}
      </Button>
    </form>
  )
}
