import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

import { SubscribeFeedDialog } from './SubscribeFeedDialog'
import type { PodcastFeed } from '@/lib/types/living'

// useTranslation is mocked globally in setup.ts (t returns the key string)

const state = vi.hoisted(() => ({
  feeds: [] as unknown[],
  create: vi.fn(),
  rotate: vi.fn(),
  revoke: vi.fn(),
}))

vi.mock('@/lib/hooks/use-living', () => ({
  usePodcastFeeds: () => ({ data: state.feeds, isLoading: false }),
  useCreatePodcastFeed: () => ({ mutate: state.create, isPending: false }),
  useRotatePodcastFeed: () => ({ mutate: state.rotate, isPending: false }),
  useRevokePodcastFeed: () => ({ mutate: state.revoke, isPending: false }),
}))

vi.mock('@/lib/hooks/use-notebooks', () => ({
  useNotebooks: () => ({ data: [{ id: 'notebook:n1', name: 'Physics' }] }),
}))

const feed: PodcastFeed = { id: 'podcast_feed:1', scope: 'all', token_hint: 'x9Qz' }

describe('SubscribeFeedDialog', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    state.feeds = []
  })

  it('warns that anyone with the link can listen', () => {
    render(<SubscribeFeedDialog open onOpenChange={vi.fn()} />)
    expect(screen.getByText('podcastFeed.warningTitle')).toBeInTheDocument()
    expect(screen.getByText('podcastFeed.warning')).toBeInTheDocument()
  })

  it('creates the all-episodes link and shows it once created', () => {
    state.create.mockImplementation((_scope, options) =>
      options.onSuccess({ ...feed, url: 'https://nb.example/feeds/podcast/secret.xml' })
    )
    render(<SubscribeFeedDialog open onOpenChange={vi.fn()} />)

    expect(screen.getByText('podcastFeed.noLink')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'podcastFeed.create' }))

    expect(state.create).toHaveBeenCalledWith(null, expect.anything())
    expect(screen.getByLabelText('podcastFeed.urlLabel')).toHaveValue(
      'https://nb.example/feeds/podcast/secret.xml'
    )
    expect(screen.getByText('podcastFeed.copyNow')).toBeInTheDocument()
  })

  it('never shows the link of an existing feed, only that one is active', () => {
    state.feeds = [feed]
    render(<SubscribeFeedDialog open onOpenChange={vi.fn()} />)

    expect(screen.queryByLabelText('podcastFeed.urlLabel')).not.toBeInTheDocument()
    expect(screen.getByText('podcastFeed.activeLink')).toBeInTheDocument()
    expect(screen.getByText('podcastFeed.cannotShowAgain')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'podcastFeed.create' })).not.toBeInTheDocument()
  })

  it('asks before replacing the link, then rotates', () => {
    state.feeds = [feed]
    render(<SubscribeFeedDialog open onOpenChange={vi.fn()} />)

    fireEvent.click(screen.getByRole('button', { name: 'podcastFeed.rotate' }))
    expect(state.rotate).not.toHaveBeenCalled()
    expect(screen.getByText('podcastFeed.rotateConfirmTitle')).toBeInTheDocument()

    const buttons = screen.getAllByRole('button', { name: 'podcastFeed.rotate' })
    fireEvent.click(buttons[buttons.length - 1])
    expect(state.rotate).toHaveBeenCalledWith('podcast_feed:1', expect.anything())
  })

  it('asks before turning the feed off, then revokes', () => {
    state.feeds = [feed]
    render(<SubscribeFeedDialog open onOpenChange={vi.fn()} />)

    fireEvent.click(screen.getByRole('button', { name: 'podcastFeed.revoke' }))
    expect(state.revoke).not.toHaveBeenCalled()
    expect(screen.getByText('podcastFeed.revokeConfirmDesc')).toBeInTheDocument()

    const buttons = screen.getAllByRole('button', { name: 'podcastFeed.revoke' })
    fireEvent.click(buttons[buttons.length - 1])
    expect(state.revoke).toHaveBeenCalledWith('podcast_feed:1', expect.anything())
  })
})
