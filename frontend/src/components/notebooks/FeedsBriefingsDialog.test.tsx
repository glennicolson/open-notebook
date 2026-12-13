import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'

import { FeedsBriefingsDialog, watcherTarget } from './FeedsBriefingsDialog'
import type { Watcher } from '@/lib/types/living'

// useTranslation is mocked globally in setup.ts (t returns the key string)

const state = vi.hoisted(() => ({
  watchers: [] as unknown[],
  options: { folder_watching_enabled: true, watch_dirs: ['/data/inbox'], scheduler: 'worker' },
  create: vi.fn(),
  setPaused: vi.fn(),
  run: vi.fn(),
  remove: vi.fn(),
  briefing: undefined as unknown,
  saveBriefing: vi.fn(),
  runBriefing: vi.fn(),
}))

vi.mock('@/lib/hooks/use-living', () => ({
  useWatcherOptions: () => ({ data: state.options }),
  useWatchers: () => ({ data: state.watchers, isLoading: false }),
  useWatcherMutations: () => ({
    create: { mutate: state.create, isPending: false },
    setPaused: { mutate: state.setPaused, isPending: false },
    run: { mutate: state.run, isPending: false },
    remove: { mutate: state.remove, isPending: false },
  }),
  useBriefing: () => ({ data: state.briefing, isLoading: !state.briefing }),
  useBriefingMutations: () => ({
    save: { mutate: state.saveBriefing, isPending: false },
    run: { mutate: state.runBriefing, isPending: false },
  }),
}))

function makeWatcher(overrides: Partial<Watcher> = {}): Watcher {
  return {
    id: 'watcher:w1',
    notebook_id: 'notebook:n1',
    kind: 'rss',
    name: 'Example blog',
    config: { url: 'https://example.com/feed.xml' },
    has_api_key: false,
    interval_minutes: 60,
    max_items: 10,
    paused: false,
    last_status: 'ok',
    last_added: 2,
    total_added: 5,
    ...overrides,
  }
}

const renderDialog = () =>
  render(<FeedsBriefingsDialog open onOpenChange={vi.fn()} notebookId="notebook:n1" />)

describe('FeedsBriefingsDialog', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    state.watchers = []
    state.briefing = undefined
    state.options = { folder_watching_enabled: true, watch_dirs: ['/data/inbox'], scheduler: 'worker' }
  })

  it('describes what each kind of feed watches', () => {
    expect(watcherTarget(makeWatcher())).toBe('https://example.com/feed.xml')
    expect(watcherTarget(makeWatcher({ kind: 'folder', config: { path: '/data/inbox' } }))).toBe('/data/inbox')
    expect(
      watcherTarget(
        makeWatcher({ kind: 'zotero', config: { library_type: 'group', library_id: '42', collection_key: 'ABCD' } })
      )
    ).toBe('group 42 / ABCD')
  })

  it('says so when the notebook has no feeds', () => {
    renderDialog()
    expect(screen.getByText('livingNotebook.noFeeds')).toBeInTheDocument()
  })

  it('shows status and the last error of a failing feed', () => {
    state.watchers = [makeWatcher({ last_status: 'error', last_error: 'The feed returned HTTP 404.' })]
    renderDialog()

    const row = screen.getByTestId('watcher-row')
    expect(within(row).getByText('Example blog')).toBeInTheDocument()
    expect(within(row).getByText('livingNotebook.statusError')).toBeInTheDocument()
    expect(within(row).getByRole('alert')).toHaveTextContent('The feed returned HTTP 404.')
  })

  it('runs, pauses and resumes a feed', () => {
    state.watchers = [makeWatcher()]
    const { rerender } = renderDialog()

    fireEvent.click(screen.getByRole('button', { name: 'livingNotebook.runNow' }))
    expect(state.run).toHaveBeenCalledWith('watcher:w1')

    fireEvent.click(screen.getByRole('button', { name: 'livingNotebook.pause' }))
    expect(state.setPaused).toHaveBeenCalledWith({ id: 'watcher:w1', paused: true })

    state.watchers = [makeWatcher({ paused: true })]
    rerender(<FeedsBriefingsDialog open onOpenChange={vi.fn()} notebookId="notebook:n1" />)
    expect(screen.getByText('livingNotebook.statusPaused')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'livingNotebook.resume' }))
    expect(state.setPaused).toHaveBeenCalledWith({ id: 'watcher:w1', paused: false })
  })

  it('asks before deleting a feed', () => {
    state.watchers = [makeWatcher()]
    renderDialog()

    fireEvent.click(screen.getByRole('button', { name: 'common.delete' }))
    expect(state.remove).not.toHaveBeenCalled()
    expect(screen.getByText('livingNotebook.deleteFeedTitle')).toBeInTheDocument()

    const buttons = screen.getAllByRole('button', { name: 'common.delete' })
    fireEvent.click(buttons[buttons.length - 1])
    expect(state.remove).toHaveBeenCalledWith('watcher:w1')
  })

  it('adds an RSS feed with only the fields that kind needs', () => {
    renderDialog()
    fireEvent.click(screen.getByRole('button', { name: 'livingNotebook.addFeed' }))

    const submit = screen.getByRole('button', { name: 'livingNotebook.addFeed' })
    expect(submit).toBeDisabled()

    fireEvent.change(screen.getByLabelText('livingNotebook.nameLabel'), { target: { value: ' Blog ' } })
    fireEvent.change(screen.getByLabelText('livingNotebook.urlLabel'), {
      target: { value: 'https://example.com/feed.xml' },
    })
    expect(submit).toBeEnabled()
    fireEvent.click(submit)

    expect(state.create).toHaveBeenCalledWith(
      {
        kind: 'rss',
        name: 'Blog',
        url: 'https://example.com/feed.xml',
        interval_minutes: 60,
        max_items: 10,
      },
      expect.anything()
    )
  })

  it('warns when the scheduler is turned off', () => {
    state.options = { ...state.options, scheduler: 'off' }
    renderDialog()
    expect(screen.getByText('livingNotebook.schedulerOff')).toBeInTheDocument()
  })

  it('saves the briefing schedule and runs it on demand', () => {
    state.briefing = {
      id: 'briefing:b1',
      notebook_id: 'notebook:n1',
      enabled: false,
      frequency: 'daily',
      time: '07:00',
      weekday: 0,
      timezone: 'Europe/London',
      skip_when_empty: true,
      make_podcast: false,
      last_status: 'skipped',
    }
    renderDialog()
    // Radix tabs switch on mouse down.
    fireEvent.mouseDown(screen.getByRole('tab', { name: 'livingNotebook.briefingTab' }), { button: 0 })

    expect(screen.getByText('livingNotebook.briefingSkipped')).toBeInTheDocument()
    fireEvent.click(screen.getByLabelText('livingNotebook.briefingEnabled'))
    fireEvent.change(screen.getByLabelText('livingNotebook.timeLabel'), { target: { value: '18:30' } })
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))

    expect(state.saveBriefing).toHaveBeenCalledWith(
      {
        enabled: true,
        frequency: 'daily',
        time: '18:30',
        weekday: 0,
        timezone: 'Europe/London',
        skip_when_empty: true,
        make_podcast: false,
      },
      expect.anything()
    )

    fireEvent.click(screen.getByRole('button', { name: 'livingNotebook.runNow' }))
    expect(state.runBriefing).toHaveBeenCalled()
  })
})
