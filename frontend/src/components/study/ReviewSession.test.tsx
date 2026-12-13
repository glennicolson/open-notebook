import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

import type { StudyCard } from '@/lib/types/study'
import { ReviewSession } from './ReviewSession'

const review = vi.fn()
const refetch = vi.fn()
let queue: { data: StudyCard[] | undefined; isFetching: boolean; refetch: typeof refetch }

vi.mock('@/lib/hooks/use-modal-manager', () => ({ useModalManager: () => ({ openModal: vi.fn() }) }))
vi.mock('@/lib/hooks/use-study', () => ({
  useStudyQueue: () => queue,
  useReviewCard: () => ({ mutate: review, isPending: false }),
}))

const card = (id: string, front: string, back: string): StudyCard => ({
  id, notebook_id: 'notebook:n', front, back, tags: [], suspended: false, state: 'new', reps: 0, lapses: 0,
  intervals: { again: 60, hard: 360, good: 600, easy: 8 * 86400 },
})

describe('ReviewSession', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    queue = { data: [card('flashcard:1', 'Front one', 'Back one'), card('flashcard:2', 'Front two', 'Back two')], isFetching: false, refetch }
    review.mockImplementation((_variables, options) => options.onSuccess())
  })

  it('shows the front, reveals the back, and offers four grades with their intervals', () => {
    render(<ReviewSession onExit={vi.fn()} />)
    expect(screen.getByTestId('card-front')).toHaveTextContent('Front one')
    expect(screen.queryByTestId('card-back')).toBeNull()
    expect(screen.queryByRole('button', { name: /study.gradeGood/ })).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: /study.showAnswer/ }))
    expect(screen.getByTestId('card-back')).toHaveTextContent('Back one')
    for (const grade of ['study.gradeAgain', 'study.gradeHard', 'study.gradeGood', 'study.gradeEasy']) {
      expect(screen.getByRole('button', { name: new RegExp(grade) })).toBeInTheDocument()
    }
    expect(screen.getByRole('button', { name: /study.gradeEasy/ })).toHaveTextContent('study.intervalDays')

    fireEvent.click(screen.getByRole('button', { name: /study.gradeGood/ }))
    expect(review.mock.calls[0][0]).toEqual({ id: 'flashcard:1', rating: 3 })
    expect(screen.getByTestId('card-front')).toHaveTextContent('Front two')
    expect(screen.queryByTestId('card-back')).toBeNull()
  })

  it('is driven by the keyboard: space reveals, 1 to 4 grade, and grades wait for the reveal', () => {
    render(<ReviewSession onExit={vi.fn()} />)
    fireEvent.keyDown(window, { key: '3' })
    expect(review).not.toHaveBeenCalled()

    fireEvent.keyDown(window, { key: ' ' })
    expect(screen.getByTestId('card-back')).toBeInTheDocument()
    fireEvent.keyDown(window, { key: '1' })
    expect(review.mock.calls[0][0]).toEqual({ id: 'flashcard:1', rating: 1 })

    fireEvent.keyDown(window, { key: 'Enter' })
    fireEvent.keyDown(window, { key: '4', ctrlKey: true })
    expect(review).toHaveBeenCalledTimes(1)
    fireEvent.keyDown(window, { key: '4' })
    expect(review.mock.calls[1][0]).toEqual({ id: 'flashcard:2', rating: 4 })
    // The round is over: the session asks for whatever is due now.
    expect(refetch).toHaveBeenCalledTimes(1)
  })

  it('ignores keys typed into a field', () => {
    render(
      <>
        <input aria-label="other" />
        <ReviewSession onExit={vi.fn()} />
      </>
    )
    fireEvent.keyDown(screen.getByLabelText('other'), { key: ' ' })
    expect(screen.queryByTestId('card-back')).toBeNull()
  })

  it('says when nothing is due and lets the reader leave or check again', () => {
    queue = { data: [], isFetching: false, refetch }
    const onExit = vi.fn()
    render(<ReviewSession onExit={onExit} />)
    expect(screen.getByRole('heading', { name: 'study.sessionDone' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'study.checkAgain' }))
    expect(refetch).toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'study.backToOverview' }))
    expect(onExit).toHaveBeenCalled()
  })

  it('waits while the queue loads', () => {
    queue = { data: undefined, isFetching: true, refetch }
    render(<ReviewSession onExit={vi.fn()} />)
    expect(screen.getByRole('status')).toBeInTheDocument()
  })
})
