import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { NotebookResponse } from '@/lib/types/api'
import { NotebookHeader } from './NotebookHeader'

const mutateAsync = vi.fn()

vi.mock('@/lib/hooks/use-notebooks', () => ({
  useUpdateNotebook: () => ({ mutateAsync, mutate: vi.fn() }),
}))

vi.mock('./NotebookDeleteDialog', () => ({
  NotebookDeleteDialog: () => null,
}))

// Tags, export and merge have their own tests and need a QueryClient.
vi.mock('@/components/notebooks/NotebookExtraActions', () => ({
  useNotebookExtraActions: () => ({ menuItems: null, dialogs: null }),
}))

vi.mock('@/components/comments/CommentsButton', () => ({
  NotebookCommentsButton: () => null,
}))
vi.mock('@/components/knowledge-graph/KnowledgeGraphDialog', () => ({ KnowledgeGraphButton: () => null }))
vi.mock('@/components/coediting/NotebookPresence', () => ({ NotebookPresence: () => null }))
vi.mock('@/components/gallery/NotebookGalleryDialog', () => ({
  NotebookGalleryDialog: ({ open }: { open: boolean }) => (open ? <p>gallery dialog</p> : null),
}))
vi.mock('@/components/gallery/DuplicateNotebookDialog', () => ({ DuplicateNotebookDialog: () => null }))
const role = vi.hoisted(() => ({ canWrite: true }))
vi.mock('@/lib/hooks/use-accounts', () => ({ useAccountRole: () => role }))
vi.mock('@/components/accounts/ShareDialog', () => ({
  ShareButton: () => null,
}))
vi.mock('@/components/collab/analytics/NotebookUsageDialog', () => ({
  NotebookUsageDialog: () => null,
  useCanSeeNotebookUsage: () => true,
}))

vi.mock('@/components/tags/TagChips', () => ({
  ItemTagChips: () => null,
}))

const notebook: NotebookResponse = {
  id: 'notebook:n1',
  name: 'My notebook',
  description: 'old description',
  archived: false,
  created: '2026-01-01T00:00:00Z',
  updated: '2026-01-02T00:00:00Z',
  source_count: 0,
  note_count: 0,
}

describe('NotebookHeader', () => {
  beforeEach(() => {
    mutateAsync.mockReset()
    mutateAsync.mockResolvedValue(undefined)
  })

  // An empty description used to be sent as `undefined`, i.e. dropped from the
  // update, so the old text came back after a refresh (#1396).
  it('sends an empty description when the description is cleared', async () => {
    render(<NotebookHeader notebook={notebook} />)

    fireEvent.click(screen.getByText('old description'))
    const textarea = screen.getByDisplayValue('old description')
    fireEvent.change(textarea, { target: { value: '' } })
    fireEvent.blur(textarea)

    await waitFor(() =>
      expect(mutateAsync).toHaveBeenCalledWith({
        id: 'notebook:n1',
        data: { description: '' },
      })
    )
  })

  // Every action used to be a button in the row, which covered the title.
  it('keeps the title readable and the less used actions in a menu', async () => {
    render(<NotebookHeader notebook={notebook} />)

    const heading = screen.getByRole('heading', { level: 1, name: 'My notebook' })
    expect(heading.querySelector('button')?.title).toBe('My notebook')
    expect(screen.queryByText('common.delete')).toBeNull()

    fireEvent.keyDown(screen.getByRole('button', { name: 'common.actions' }), { key: 'Enter' })
    const menu = await screen.findByRole('menu')
    for (const name of ['collab.gallery.duplicate', 'collab.analytics.usageButton', 'notebooks.archive', 'common.delete']) {
      expect(within(menu).getByRole('menuitem', { name })).toBeTruthy()
    }
    fireEvent.click(within(menu).getByRole('menuitem', { name: 'collab.gallery.navLabel' }))
    expect(await screen.findByText('gallery dialog')).toBeTruthy()
  })
})
