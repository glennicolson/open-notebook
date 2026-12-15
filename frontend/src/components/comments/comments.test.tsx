import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { CommentComposer, mentionQueryAt, mentionsInText } from './CommentComposer'
import { CommentBody } from './CommentThreadView'
import { CommentThreadsPanel } from './CommentThreadsPanel'
import { NotificationBell, notificationHref } from './NotificationBell'
import { findPassageRange, locateQuote } from './SourcePassageComments'
import {
  commentsApi,
  notificationsApi,
  type CommentItem,
  type CommentThread,
} from '@/lib/api/comments'

vi.mock('@/lib/api/comments', async importOriginal => ({
  ...(await importOriginal<typeof import('@/lib/api/comments')>()),
  commentsApi: {
    threads: vi.fn(),
    counts: vi.fn(),
    mentionable: vi.fn(),
    create: vi.fn(),
    reply: vi.fn(),
    edit: vi.fn(),
    remove: vi.fn(),
    setResolved: vi.fn(),
  },
  notificationsApi: {
    list: vi.fn(),
    unread: vi.fn(),
    markRead: vi.fn(),
    markAllRead: vi.fn(),
  },
}))

const push = vi.fn()
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push, replace: vi.fn() }),
  usePathname: () => '/notebooks/notebook:1',
  useSearchParams: () => new URLSearchParams(),
}))

vi.mock('@/lib/hooks/use-accounts', () => ({
  useAccountRole: () => ({ multiUser: true }),
}))

vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }))

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
vi.stubGlobal('ResizeObserver', ResizeObserverStub)

function wrap(ui: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>)
}

const co = { id: 'user:co', username: 'co', display_name: 'Co Worker' }

function comment(overrides: Partial<CommentItem> = {}): CommentItem {
  return {
    id: 'comment:1',
    notebook_id: 'notebook:1',
    target_kind: 'note',
    target_id: 'note:1',
    body: 'Hello',
    mentions: [],
    author_name: 'Ed',
    is_mine: false,
    resolved: false,
    can_edit: false,
    can_delete: false,
    created: new Date().toISOString(),
    ...overrides,
  }
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(commentsApi.mentionable).mockResolvedValue([co])
  vi.mocked(commentsApi.counts).mockResolvedValue([])
})

describe('mention helpers', () => {
  it('finds the @word before the caret', () => {
    expect(mentionQueryAt('hi @co', 6)).toBe('co')
    expect(mentionQueryAt('hi @', 4)).toBe('')
    expect(mentionQueryAt('mail a@b', 8)).toBeNull()
    expect(mentionQueryAt('hi @co there', 12)).toBeNull()
  })

  it('keeps only people still named in the text', () => {
    const people = [co, { id: 'user:vi', username: 'vi', display_name: 'Vi' }]
    expect(mentionsInText('thanks @co!', people)).toEqual(['user:co'])
    expect(mentionsInText('@cobalt is not co', people)).toEqual([])
  })
})

describe('CommentBody', () => {
  it('sets apart mentions of real people only', () => {
    render(<CommentBody comment={comment({ body: 'ping @co and @nobody', mentions: [co] })} />)
    expect(screen.getByText('@co').tagName).toBe('SPAN')
    expect(screen.getByText(/and @nobody/)).toBeInTheDocument()
  })
})

describe('CommentComposer', () => {
  it('suggests people after @ and sends their ids', async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    wrap(
      <CommentComposer
        notebookId="notebook:1"
        placeholder="Write"
        submitLabel="Send"
        onSubmit={onSubmit}
      />
    )
    const box = screen.getByLabelText('Write') as HTMLTextAreaElement
    fireEvent.change(box, { target: { value: 'look @c', selectionStart: 7 } })
    const option = await screen.findByRole('option', { name: /Co Worker/ })
    fireEvent.mouseDown(option)
    await waitFor(() => expect(box.value).toBe('look @co '))
    fireEvent.click(screen.getByRole('button', { name: 'Send' }))
    await waitFor(() => expect(onSubmit).toHaveBeenCalledWith('look @co', ['user:co']))
  })
})

describe('CommentThreadsPanel', () => {
  it('lists open threads and starts a new one on the item', async () => {
    const thread: CommentThread = { ...comment(), replies: [comment({ id: 'comment:2', body: 'A reply' })] }
    const resolved: CommentThread = { ...comment({ id: 'comment:3', body: 'Old', resolved: true }), replies: [] }
    vi.mocked(commentsApi.threads).mockResolvedValue({ threads: [thread, resolved], can_comment: true })
    vi.mocked(commentsApi.create).mockResolvedValue({ ...comment({ id: 'comment:9' }), replies: [] })
    wrap(<CommentThreadsPanel notebookId="notebook:1" target={{ kind: 'note', id: 'note:1' }} />)

    expect(await screen.findByText('Hello')).toBeInTheDocument()
    expect(screen.getByText('A reply')).toBeInTheDocument()
    expect(screen.queryByText('Old')).not.toBeInTheDocument()

    const box = screen.getByLabelText('collab.comments.placeholder')
    fireEvent.change(box, { target: { value: 'New thought' } })
    fireEvent.click(screen.getByRole('button', { name: 'collab.comments.post' }))
    await waitFor(() =>
      expect(commentsApi.create).toHaveBeenCalledWith('notebook:1', {
        target_kind: 'note',
        target_id: 'note:1',
        body: 'New thought',
        mentions: [],
        anchor: undefined,
      })
    )
  })

  it('resolves a thread and offers no box to read-only callers', async () => {
    vi.mocked(commentsApi.threads).mockResolvedValue({
      threads: [{ ...comment(), replies: [] }],
      can_comment: false,
    })
    wrap(<CommentThreadsPanel notebookId="notebook:1" target={{ kind: 'note', id: 'note:1' }} />)
    expect(await screen.findByText('collab.comments.readOnly')).toBeInTheDocument()
    expect(screen.queryByLabelText('collab.comments.placeholder')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /collab.comments.resolve/ })).not.toBeInTheDocument()
  })

  it('resolves through the thread actions', async () => {
    vi.mocked(commentsApi.threads).mockResolvedValue({
      threads: [{ ...comment(), replies: [] }],
      can_comment: true,
    })
    vi.mocked(commentsApi.setResolved).mockResolvedValue({ ...comment({ resolved: true }), replies: [] })
    wrap(<CommentThreadsPanel notebookId="notebook:1" target={{ kind: 'note', id: 'note:1' }} />)
    fireEvent.click(await screen.findByRole('button', { name: /collab.comments.resolve/ }))
    await waitFor(() => expect(commentsApi.setResolved).toHaveBeenCalledWith('comment:1', true))
  })
})

describe('NotificationBell', () => {
  it('shows the unread count and opens the thread', async () => {
    vi.mocked(notificationsApi.unread).mockResolvedValue(2)
    vi.mocked(notificationsApi.markRead).mockResolvedValue(undefined)
    vi.mocked(notificationsApi.list).mockResolvedValue({
      unread: 2,
      notifications: [
        {
          id: 'notification:1',
          kind: 'mention',
          comment_id: 'comment:5',
          thread_id: 'comment:4',
          notebook_id: 'notebook:1',
          notebook_name: 'Alpha',
          actor_name: 'Ed',
          excerpt: '@vi look',
          read: false,
        },
      ],
    })
    wrap(<NotificationBell />)
    expect(await screen.findByTestId('notification-count')).toHaveTextContent('2')
    fireEvent.click(screen.getByTestId('notification-bell'))
    fireEvent.click(await screen.findByTestId('notification-item'))
    await waitFor(() => expect(notificationsApi.markRead).toHaveBeenCalled())
    expect(vi.mocked(notificationsApi.markRead).mock.calls[0][0]).toBe('notification:1')
    expect(push).toHaveBeenCalledWith('/notebooks/notebook%3A1?comment=comment%3A4')
  })

  it('links to the notebook even without a thread', () => {
    expect(
      notificationHref({
        id: 'n',
        kind: 'reply',
        notebook_id: 'notebook:1',
        notebook_name: '',
        actor_name: '',
        excerpt: '',
        read: true,
      })
    ).toBe('/notebooks/notebook%3A1')
  })
})

describe('source passages', () => {
  it('locates a quote in the full text, preferring the matching context', () => {
    const text = 'One cat. Two cat. Three cat.'
    expect(locateQuote(text, 'cat')).toEqual({ start: 4, end: 7 })
    expect(locateQuote(text, 'cat', 'Two ')).toEqual({ start: 13, end: 16 })
    expect(locateQuote(text, 'dog')).toBeNull()
    // Offsets count code points, as the API does.
    expect(locateQuote('😀 cat', 'cat')).toEqual({ start: 2, end: 5 })
  })

  it('finds a passage across elements, ignoring spacing', () => {
    const root = document.createElement('div')
    root.innerHTML = '<p>First <b>bold</b> line</p><p>Second line</p>'
    const range = findPassageRange(root, 'bold line\n\nSecond')
    expect(range?.toString()).toBe('bold lineSecond')
    expect(findPassageRange(root, 'missing')).toBeNull()
  })
})
