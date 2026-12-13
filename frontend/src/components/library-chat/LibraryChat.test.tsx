import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { NewLibraryChatDialog } from './NewLibraryChatDialog'
import { LibraryChatSessionList } from './LibraryChatSessionList'
import { notebooksApi } from '@/lib/api/notebooks'
import { LibraryChatSession, WHOLE_LIBRARY_SCOPE } from '@/lib/types/library-chat'

// Radix form controls (radio, checkbox) measure themselves via ResizeObserver,
// which jsdom lacks.
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
vi.stubGlobal('ResizeObserver', ResizeObserverStub)

vi.mock('@/lib/api/notebooks', () => ({
  notebooksApi: { list: vi.fn() },
}))

vi.mock('@/lib/api/organization', () => ({
  tagsApi: { list: vi.fn(async () => []) },
  collectionsApi: { list: vi.fn(async () => []) },
}))

function withClient(ui: React.ReactNode) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>)
}

describe('NewLibraryChatDialog', () => {
  const onCreate = vi.fn()
  const onOpenChange = vi.fn()

  beforeEach(() => {
    vi.clearAllMocks()
    onCreate.mockResolvedValue(undefined)
    vi.mocked(notebooksApi.list).mockResolvedValue([
      { id: 'notebook:1', name: 'Research' },
      { id: 'notebook:2', name: 'Teaching' },
    ] as Awaited<ReturnType<typeof notebooksApi.list>>)
  })

  const renderDialog = () =>
    withClient(<NewLibraryChatDialog open onOpenChange={onOpenChange} onCreate={onCreate} />)

  it('starts a whole-library chat by default', async () => {
    renderDialog()

    expect(screen.getByRole('radio', { name: 'libraryChat.scopeLibrary' })).toBeChecked()
    fireEvent.click(screen.getByRole('button', { name: 'libraryChat.createChat' }))

    await waitFor(() => expect(onCreate).toHaveBeenCalledWith(WHOLE_LIBRARY_SCOPE, undefined))
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
  })

  it('needs at least one notebook for a notebook scope', async () => {
    renderDialog()

    fireEvent.click(screen.getByRole('radio', { name: 'libraryChat.scopeNotebooks' }))
    const create = screen.getByRole('button', { name: 'libraryChat.createChat' })
    expect(create).toBeDisabled()

    fireEvent.click(await screen.findByRole('checkbox', { name: /Teaching/ }))
    expect(create).toBeEnabled()
    fireEvent.change(screen.getByLabelText('common.title'), { target: { value: ' Course prep ' } })
    fireEvent.click(create)

    await waitFor(() =>
      expect(onCreate).toHaveBeenCalledWith(
        { kind: 'notebooks', notebook_ids: ['notebook:2'], tag: null, collection_id: null },
        'Course prep'
      )
    )
  })

  it('says what is missing when no tag or collection exists yet', async () => {
    renderDialog()

    fireEvent.click(screen.getByRole('radio', { name: 'libraryChat.scopeTag' }))
    expect(screen.getByText('libraryChat.noTags')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'libraryChat.createChat' })).toBeDisabled()

    fireEvent.click(screen.getByRole('radio', { name: 'libraryChat.scopeCollection' }))
    expect(screen.getByText('libraryChat.noCollections')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'libraryChat.createChat' })).toBeDisabled()
  })

  it('stays open when the session could not be created', async () => {
    onCreate.mockRejectedValue(new Error('nope'))
    renderDialog()

    fireEvent.click(screen.getByRole('button', { name: 'libraryChat.createChat' }))

    await waitFor(() => expect(onCreate).toHaveBeenCalled())
    expect(onOpenChange).not.toHaveBeenCalledWith(false)
  })
})

describe('LibraryChatSessionList', () => {
  const sessions: LibraryChatSession[] = [
    {
      id: 'library_chat_session:1',
      title: 'Thesis questions',
      scope: { kind: 'tag', notebook_ids: [], tag: 'physics', collection_id: null },
      created: '2026-01-01T00:00:00Z',
      updated: '2026-01-02T00:00:00Z',
    },
    {
      id: 'library_chat_session:2',
      title: 'Everything',
      scope: WHOLE_LIBRARY_SCOPE,
      created: '2026-01-01T00:00:00Z',
      updated: '2026-01-01T00:00:00Z',
    },
  ]
  const handlers = {
    onNew: vi.fn(),
    onSelect: vi.fn(),
    onRename: vi.fn(),
    onDelete: vi.fn(),
  }

  const renderList = (props: Partial<React.ComponentProps<typeof LibraryChatSessionList>> = {}) =>
    render(
      <LibraryChatSessionList
        sessions={sessions}
        currentSessionId="library_chat_session:1"
        loading={false}
        scopeLabel={(scope) => `scope:${scope.kind}`}
        {...handlers}
        {...props}
      />
    )

  beforeEach(() => vi.clearAllMocks())

  it('shows each session with its scope and marks the open one', () => {
    renderList()

    const current = screen.getByRole('button', { name: /Thesis questions.*scope:tag/ })
    expect(current).toHaveAttribute('aria-current', 'true')
    const other = screen.getByRole('button', { name: /Everything.*scope:library/ })
    expect(other).not.toHaveAttribute('aria-current')

    fireEvent.click(other)
    expect(handlers.onSelect).toHaveBeenCalledWith('library_chat_session:2')

    fireEvent.click(screen.getByRole('button', { name: 'libraryChat.newChat' }))
    expect(handlers.onNew).toHaveBeenCalled()
  })

  it('renames a session', () => {
    renderList()

    fireEvent.click(screen.getByRole('button', { name: 'common.edit: Thesis questions' }))
    const field = screen.getByLabelText('common.title')
    fireEvent.change(field, { target: { value: ' Defence prep ' } })
    fireEvent.keyDown(field, { key: 'Enter' })

    expect(handlers.onRename).toHaveBeenCalledWith('library_chat_session:1', 'Defence prep')
  })

  it('deletes a session only after confirmation', async () => {
    renderList()

    fireEvent.click(screen.getByRole('button', { name: 'common.delete: Everything' }))
    expect(handlers.onDelete).not.toHaveBeenCalled()

    const dialog = await screen.findByRole('alertdialog')
    fireEvent.click(within(dialog).getByRole('button', { name: 'common.delete' }))

    expect(handlers.onDelete).toHaveBeenCalledWith('library_chat_session:2')
  })

  // Switching threads while an answer streams would mix the two up.
  it('locks switching and new chats while an answer is streaming', () => {
    renderList({ disabled: true })

    expect(screen.getByRole('button', { name: /Everything.*scope:library/ })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'libraryChat.newChat' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'common.delete: Thesis questions' })).toBeDisabled()
  })

  it('invites a first question when there are no sessions', () => {
    renderList({ sessions: [], currentSessionId: null })

    expect(screen.getByText('chat.noSessions')).toBeInTheDocument()
    expect(screen.getByText('libraryChat.noSessionsHint')).toBeInTheDocument()
  })
})
