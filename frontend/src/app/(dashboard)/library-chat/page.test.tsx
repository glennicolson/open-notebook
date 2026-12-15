import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import LibraryChatPage from './page'
import { useLibraryChat } from '@/lib/hooks/use-library-chat'

vi.mock('@/components/layout/AppShell', () => ({
  AppShell: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}))

vi.mock('@/lib/hooks/use-library-chat', () => ({
  useLibraryChat: vi.fn(),
}))

vi.mock('@/lib/hooks/use-notebooks', () => ({
  useNotebooks: () => ({ data: [{ id: 'notebook:1', name: 'Research' }] }),
}))

vi.mock('@/lib/hooks/use-collections', () => ({
  useCollections: () => ({ data: [{ id: 'collection:1', name: 'Thesis', description: null, notebook_ids: [] }] }),
}))

vi.mock('@/components/library-chat/NewLibraryChatDialog', () => ({
  NewLibraryChatDialog: ({ open }: { open: boolean }) => (open ? <div>new chat dialog</div> : null),
}))

// Stands in for the shared panel: shows what the page hands it.
vi.mock('@/components/sources/ChatPanel', () => ({
  ChatPanel: (props: {
    title?: string
    emptyMessage?: string
    notebookId?: string
    isStreaming?: boolean
    messages: { content: string }[]
    onSendMessage: (message: string, model?: string) => void
    onStop?: () => void
  }) => (
    <div>
      <span data-testid="panel-title">{props.title}</span>
      <span data-testid="panel-empty">{props.emptyMessage}</span>
      <span data-testid="panel-notebook">{props.notebookId ?? 'none'}</span>
      <span data-testid="panel-streaming">{String(props.isStreaming)}</span>
      <span data-testid="panel-messages">{props.messages.map((m) => m.content).join('|')}</span>
      <button onClick={() => props.onSendMessage('hello', 'model:1')}>send</button>
      <button onClick={() => props.onStop?.()}>stop</button>
    </div>
  ),
}))

const session = {
  id: 'library_chat_session:1',
  title: 'Thesis questions',
  scope: { kind: 'collection' as const, notebook_ids: [], tag: null, collection_id: 'collection:1' },
  created: '2026-01-01T00:00:00Z',
  updated: '2026-01-02T00:00:00Z',
}

function chatState(overrides: Partial<ReturnType<typeof useLibraryChat>> = {}) {
  return {
    sessions: [session],
    currentSession: session,
    resolvedNotebookIds: ['notebook:1', 'notebook:2'],
    currentSessionId: session.id,
    messages: [{ id: 'm1', type: 'ai', content: 'An answer [source:1]' }],
    isSending: false,
    loadingSessions: false,
    isCreatingSession: false,
    pendingModelOverride: null,
    sendMessage: vi.fn(),
    stopStreaming: vi.fn(),
    switchSession: vi.fn(),
    createSession: vi.fn(),
    updateSession: vi.fn(),
    deleteSession: vi.fn(),
    setModelOverride: vi.fn(),
    ...overrides,
  } as unknown as ReturnType<typeof useLibraryChat>
}

describe('LibraryChatPage', () => {
  beforeEach(() => vi.clearAllMocks())

  it("hands the conversation to the shared chat panel, labelled with the session's scope", () => {
    vi.mocked(useLibraryChat).mockReturnValue(chatState())
    render(<LibraryChatPage />)

    expect(screen.getByRole('heading', { name: 'libraryChat.title' })).toBeInTheDocument()
    expect(screen.getByTestId('panel-title')).toHaveTextContent(
      'libraryChat.title · libraryChat.scopeCollectionLabel'
    )
    expect(screen.getByTestId('panel-empty')).toHaveTextContent('libraryChat.emptyState')
    expect(screen.getByTestId('panel-messages')).toHaveTextContent('An answer [source:1]')
    // Several notebooks in scope: there is no single notebook to save a note into.
    expect(screen.getByTestId('panel-notebook')).toHaveTextContent('none')
  })

  it('names the notebook when the scope resolves to exactly one', () => {
    vi.mocked(useLibraryChat).mockReturnValue(chatState({ resolvedNotebookIds: ['notebook:1'] }))
    render(<LibraryChatPage />)

    expect(screen.getByTestId('panel-notebook')).toHaveTextContent('notebook:1')
  })

  it('sends and stops through the hook', () => {
    const state = chatState({ isSending: true })
    vi.mocked(useLibraryChat).mockReturnValue(state)
    render(<LibraryChatPage />)

    expect(screen.getByTestId('panel-streaming')).toHaveTextContent('true')
    fireEvent.click(screen.getByText('send'))
    expect(state.sendMessage).toHaveBeenCalledWith('hello', 'model:1', undefined)
    fireEvent.click(screen.getByText('stop'))
    expect(state.stopStreaming).toHaveBeenCalled()
  })

  it('opens the new chat dialog from the session list', () => {
    vi.mocked(useLibraryChat).mockReturnValue(chatState({ sessions: [], currentSession: undefined, currentSessionId: null, resolvedNotebookIds: null }))
    render(<LibraryChatPage />)

    expect(screen.getByTestId('panel-title')).toHaveTextContent('libraryChat.title · libraryChat.scopeLibrary')
    expect(screen.queryByText('new chat dialog')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'libraryChat.newChat' }))
    expect(screen.getByText('new chat dialog')).toBeInTheDocument()
  })
})
