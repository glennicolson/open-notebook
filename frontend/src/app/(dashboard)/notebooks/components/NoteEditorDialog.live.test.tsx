import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import * as Y from 'yjs'
import { Awareness } from 'y-protocols/awareness'
import { NoteEditorDialog } from './NoteEditorDialog'
import type { NoteCoediting } from '@/lib/hooks/use-note-coediting'

const updateNote = vi.fn()
const flush = vi.fn(async () => undefined)
let session: NoteCoediting | null = null

// One object for every render, like a cached query result.
const noteResult = {
  data: { id: 'note:n1', title: 'Plan', content: 'Hello', note_type: 'human' },
  isLoading: false,
  isError: false,
}

vi.mock('@/lib/hooks/use-notes', () => ({
  useNote: () => noteResult,
  useCreateNote: () => ({ isPending: false, mutateAsync: vi.fn() }),
  useUpdateNote: () => ({ isPending: false, mutateAsync: updateNote }),
}))

vi.mock('@/lib/hooks/use-note-coediting', () => ({
  useNoteCoediting: () => session,
}))

vi.mock('@/components/ui/markdown-editor', () => ({
  MarkdownEditor: () => <textarea data-testid="markdown-editor" />,
}))

function makeSession(status: NoteCoediting['status']): NoteCoediting {
  const doc = new Y.Doc()
  const text = doc.getText('content')
  text.insert(0, 'Hello')
  const awareness = new Awareness(doc)
  const other = new Y.Doc()
  const otherAwareness = new Awareness(other)
  otherAwareness.setLocalStateField('user', { name: 'Bob Example', color: 'var(--chart-2)' })
  awareness.states.set(other.clientID, otherAwareness.getLocalState()!)
  return {
    doc,
    text,
    awareness,
    status,
    synced: status === 'connected',
    provider: { flush } as unknown as NoteCoediting['provider'],
  }
}

function renderDialog() {
  const queryClient = new QueryClient()
  return render(
    <QueryClientProvider client={queryClient}>
      <NoteEditorDialog
        open
        onOpenChange={vi.fn()}
        notebookId="notebook:nb"
        note={{ id: 'note:n1', title: 'Plan', content: 'Hello' }}
      />
    </QueryClientProvider>
  )
}

describe('NoteEditorDialog with a live session', () => {
  beforeEach(() => {
    updateNote.mockReset()
    flush.mockClear()
  })

  it('edits the note live and shows who else is in it', async () => {
    session = makeSession('connected')
    renderDialog()
    expect(screen.queryByTestId('markdown-editor')).not.toBeInTheDocument()
    expect(screen.getByTestId('coediting-peers')).toBeInTheDocument()
    expect(screen.getByLabelText('Bob Example')).toHaveTextContent('BE')
    await waitFor(() =>
      expect(document.querySelector('[data-testid="coediting-editor"]')).not.toBeNull()
    )
  })

  it('sends pending changes, then saves only the title', async () => {
    session = makeSession('connected')
    renderDialog()
    await waitFor(() =>
      expect(document.querySelector('[data-testid="coediting-editor"]')).not.toBeNull()
    )
    await act(async () => {
      fireEvent.click(screen.getByText('sources.saveNote'))
    })
    await waitFor(() => expect(updateNote).toHaveBeenCalled())
    expect(flush).toHaveBeenCalled()
    expect(updateNote).toHaveBeenCalledWith({ id: 'note:n1', data: { title: 'Plan' } })
  })

  it('falls back to the plain editor when the session is refused', () => {
    session = makeSession('denied')
    renderDialog()
    expect(screen.getByTestId('markdown-editor')).toBeInTheDocument()
    expect(screen.queryByTestId('coediting-peers')).not.toBeInTheDocument()
  })

  it('says so while reconnecting', () => {
    session = { ...makeSession('offline'), synced: false }
    renderDialog()
    expect(screen.getAllByText('collab.coediting.reconnecting').length).toBeGreaterThan(0)
  })
})
