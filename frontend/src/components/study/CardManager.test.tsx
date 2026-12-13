import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'

import type { StudyCard } from '@/lib/types/study'
import { CardManager } from './CardManager'

const create = vi.fn()
const update = vi.fn()
const remove = vi.fn()
let cards: StudyCard[]

vi.mock('@/lib/hooks/use-modal-manager', () => ({ useModalManager: () => ({ openModal: vi.fn() }) }))
vi.mock('@/lib/hooks/use-study', () => ({
  useStudyCards: () => ({ data: cards, isLoading: false }),
  useCreateCard: () => ({ mutate: create, isPending: false }),
  useUpdateCard: () => ({ mutate: update, isPending: false }),
  useDeleteCard: () => ({ mutate: remove, isPending: false }),
}))

const card = (overrides: Partial<StudyCard>): StudyCard => ({
  id: 'flashcard:1', notebook_id: 'notebook:n', front: 'Front', back: 'Back', tags: [], suspended: false,
  state: 'new', reps: 0, lapses: 0, ...overrides,
})

describe('CardManager', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    cards = [
      card({ id: 'flashcard:1', front: 'What lights the lamp?', back: 'Oil', state: 'review', due: '2026-03-01T00:00:00Z' }),
      card({ id: 'flashcard:2', front: 'Who keeps it?', back: 'Mara', suspended: true }),
    ]
  })

  it('lists cards with their state and suspends or resumes them', () => {
    render(<CardManager notebookId="notebook:n" />)
    const rows = screen.getAllByRole('listitem')
    expect(within(rows[0]).getByText('study.stateReview')).toBeInTheDocument()
    expect(within(rows[0]).getByText('study.dueOn')).toBeInTheDocument()
    expect(within(rows[1]).getByText('study.suspended')).toBeInTheDocument()

    fireEvent.click(within(rows[0]).getByRole('button', { name: 'study.suspendCard' }))
    expect(update).toHaveBeenLastCalledWith({ id: 'flashcard:1', data: { suspended: true } })
    fireEvent.click(within(rows[1]).getByRole('button', { name: 'study.resumeCard' }))
    expect(update).toHaveBeenLastCalledWith({ id: 'flashcard:2', data: { suspended: false } })
  })

  it('edits a card', () => {
    render(<CardManager notebookId="notebook:n" />)
    fireEvent.click(screen.getAllByRole('button', { name: 'study.editCard' })[0])
    const dialog = screen.getByRole('dialog')
    const back = within(dialog).getByLabelText('study.back')
    expect(back).toHaveValue('Oil')
    fireEvent.change(back, { target: { value: ' Whale oil ' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'common.save' }))
    expect(update.mock.calls[0][0]).toEqual({ id: 'flashcard:1', data: { front: 'What lights the lamp?', back: 'Whale oil' } })
  })

  it('adds a card only when both sides are filled', () => {
    render(<CardManager notebookId="notebook:n" />)
    fireEvent.click(screen.getByRole('button', { name: 'study.addCard' }))
    const dialog = screen.getByRole('dialog')
    const save = within(dialog).getByRole('button', { name: 'common.save' })
    expect(save).toBeDisabled()
    fireEvent.change(within(dialog).getByLabelText('study.front'), { target: { value: 'Q' } })
    fireEvent.change(within(dialog).getByLabelText('study.back'), { target: { value: 'A' } })
    fireEvent.click(save)
    expect(create.mock.calls[0][0]).toEqual({ notebook_id: 'notebook:n', front: 'Q', back: 'A' })
  })

  it('asks before deleting', () => {
    render(<CardManager notebookId="notebook:n" />)
    fireEvent.click(screen.getAllByRole('button', { name: 'study.deleteCard' })[1])
    expect(remove).not.toHaveBeenCalled()
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'common.delete' }))
    expect(remove.mock.calls[0][0]).toBe('flashcard:2')
  })
})
