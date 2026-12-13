import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'

import type { StudySummary } from '@/lib/types/study'
import StudyPage from './page'

let summary: StudySummary | undefined
const exportCards = vi.fn()

vi.mock('@/components/layout/AppShell', () => ({ AppShell: ({ children }: { children: React.ReactNode }) => <div>{children}</div> }))
vi.mock('@/components/study/ReviewSession', () => ({
  ReviewSession: ({ notebookId, onExit }: { notebookId?: string; onExit: () => void }) => (
    <button data-testid="session" onClick={onExit}>{notebookId ?? 'all'}</button>
  ),
}))
vi.mock('@/components/study/CardManager', () => ({
  CardManager: ({ notebookId }: { notebookId: string }) => <div data-testid="cards">{notebookId}</div>,
}))
vi.mock('@/components/study/StudyStatsPanel', () => ({ StudyStatsPanel: () => <div data-testid="stats" /> }))
vi.mock('@/lib/hooks/use-study', () => ({
  useStudySummary: () => ({ data: summary, isLoading: false }),
  useExportCards: () => ({ mutate: exportCards, isPending: false }),
}))

describe('StudyPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    summary = {
      due: 4, new: 30, total: 50, new_left_today: 20, reviewed_today: 7, streak: 3,
      notebooks: [
        { notebook_id: 'notebook:a', name: 'Tides', due: 4, new: 10, total: 30, suspended: 1 },
        { notebook_id: 'notebook:b', name: 'Lighthouses', due: 0, new: 0, total: 20, suspended: 0 },
      ],
    }
  })

  it('shows due counts overall and per notebook', () => {
    render(<StudyPage />)
    expect(screen.getByText('study.dueNow', { selector: 'dt' }).nextSibling).toHaveTextContent('4')
    expect(screen.getByText('study.reviewedToday').nextSibling).toHaveTextContent('7')
    const rows = screen.getAllByRole('row').slice(1)
    expect(within(rows[0]).getByRole('rowheader')).toHaveTextContent('Tides')
    expect(within(rows[0]).getAllByRole('cell').slice(0, 3).map(cell => cell.textContent)).toEqual(['4', '10', '30'])
    // Nothing due and nothing new: no session to start.
    expect(within(rows[1]).getByRole('button', { name: 'study.studyNow' })).toBeDisabled()
    expect(screen.getByTestId('stats')).toBeInTheDocument()
  })

  it('starts a session for everything or for one notebook, and comes back', () => {
    render(<StudyPage />)
    fireEvent.click(screen.getByRole('button', { name: /study.studyAll/ }))
    expect(screen.getByTestId('session')).toHaveTextContent('all')
    fireEvent.click(screen.getByTestId('session'))

    fireEvent.click(screen.getAllByRole('button', { name: 'study.studyNow' })[0])
    expect(screen.getByTestId('session')).toHaveTextContent('notebook:a')
  })

  it('opens the card manager and exports a deck', () => {
    render(<StudyPage />)
    fireEvent.keyDown(screen.getAllByRole('button', { name: 'study.exportDeck' })[0], { key: 'ArrowDown' })
    fireEvent.click(screen.getByRole('menuitem', { name: 'study.exportAnki' }))
    expect(exportCards).toHaveBeenCalledWith({ notebookId: 'notebook:a', format: 'apkg' })

    fireEvent.click(screen.getAllByRole('button', { name: 'study.manageCards' })[0])
    expect(screen.getByTestId('cards')).toHaveTextContent('notebook:a')
    expect(screen.getByRole('heading', { name: 'Tides' })).toBeInTheDocument()
  })

  it('explains how to get cards when there are none', () => {
    summary = { due: 0, new: 0, total: 0, new_left_today: 20, reviewed_today: 0, streak: 0, notebooks: [] }
    render(<StudyPage />)
    expect(screen.getByText('study.emptyTitle')).toBeInTheDocument()
  })
})
