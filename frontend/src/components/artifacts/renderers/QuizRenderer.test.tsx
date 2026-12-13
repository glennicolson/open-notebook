import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'

import type { Artifact } from '@/lib/types/artifacts'
import type { QuizAttempt } from '@/lib/types/study'
import { QuizRenderer } from './QuizRenderer'

const openModal = vi.fn()
const submit = vi.fn()
vi.mock('@/lib/hooks/use-modal-manager', () => ({ useModalManager: () => ({ openModal }) }))
vi.mock('@/lib/hooks/use-study', () => ({
  useSubmitQuiz: () => ({ mutate: submit, isPending: false }),
  useQuizAttempts: () => ({ data: [{ id: 'a', artifact_id: 'x', score: 1, total: 3, created: '', results: [] }] }),
}))

const quiz: Artifact = {
  id: 'generated_artifact:q', notebook_id: 'notebook:n', type_name: 'quiz', type_title: 'Quiz', title: 'Quiz',
  status: 'completed', output_format: 'json', renderer: 'quiz', source_ids: [], export_formats: [],
  created: '', updated: '',
  data: {
    questions: [
      { type: 'multiple_choice', question: 'When was the lamp lit?', options: ['1874', '1902'], answer: '1874' },
      { type: 'short_answer', question: 'Who kept the light?', answer: 'Mara' },
      { type: 'fill_blank', question: 'The lamp burned ___.', answer: 'oil' },
    ],
  },
}

const attempt: QuizAttempt = {
  id: 'quiz_attempt:1', artifact_id: quiz.id, score: 2, total: 3, created: '',
  results: [
    { index: 0, question: 'When was the lamp lit?', options: ['1874', '1902'], response: '1874', answer: '1874', correct: true },
    { index: 1, question: 'Who kept the light?', options: [], response: '', answer: 'Mara', correct: false, explanation: 'Mara kept it.', source_id: 'source:light', quote: 'Mara kept', char_start: 3, char_end: 12 },
    { index: 2, question: 'The lamp burned ___.', options: [], response: 'oil', answer: 'oil', correct: true },
  ],
}

describe('QuizRenderer', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    submit.mockImplementation((_answers, options) => options.onSuccess(attempt))
  })

  it('asks each kind of question and never shows the answers before submission', () => {
    render(<QuizRenderer artifact={quiz} />)
    expect(screen.getAllByRole('radio')).toHaveLength(2)
    expect(screen.getAllByRole('textbox')).toHaveLength(2)
    expect(screen.getByPlaceholderText('study.quizFillBlank')).toBeInTheDocument()
    expect(screen.queryByText('Mara')).toBeNull()
    expect(screen.getByText('study.quizBest')).toBeInTheDocument()
  })

  it('submits every question, scores, and reviews mistakes with their passage', () => {
    render(<QuizRenderer artifact={quiz} />)
    fireEvent.click(screen.getByRole('radio', { name: '1874' }))
    fireEvent.change(screen.getByPlaceholderText('study.quizFillBlank'), { target: { value: 'oil' } })
    fireEvent.click(screen.getByRole('button', { name: 'study.quizSubmit' }))

    expect(submit.mock.calls[0][0]).toEqual([
      { index: 0, response: '1874' },
      { index: 1, response: '' },
      { index: 2, response: 'oil' },
    ])
    expect(screen.getByTestId('quiz-score')).toHaveTextContent('study.quizScore')
    expect(screen.getAllByRole('listitem')).toHaveLength(3)

    const wrong = screen.getAllByRole('listitem')[1]
    expect(wrong).toHaveAttribute('data-correct', 'false')
    expect(within(wrong).getByText('Mara')).toBeInTheDocument()
    expect(within(wrong).getByText('study.quizNoAnswer')).toBeInTheDocument()
    expect(within(wrong).getByText('Mara kept it.')).toBeInTheDocument()
    fireEvent.click(within(wrong).getByRole('button', { name: 'artifacts.sourcePassage' }))
    expect(openModal).toHaveBeenCalledWith('source', 'source:light', { start: 3, end: 12 })

    fireEvent.click(screen.getByRole('checkbox'))
    expect(screen.getAllByRole('listitem')).toHaveLength(1)

    fireEvent.click(screen.getByRole('button', { name: 'study.quizRetry' }))
    expect(screen.getByRole('button', { name: 'study.quizSubmit' })).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: '1874' })).not.toBeChecked()
  })
})
