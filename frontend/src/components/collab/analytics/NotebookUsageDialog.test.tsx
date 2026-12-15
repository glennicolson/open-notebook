import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'

import { NotebookUsageButton, NotebookUsageDialog } from './NotebookUsageDialog'
import type { NotebookUsage } from '@/lib/types/shared-library'

const { usage, role, shares } = vi.hoisted(() => ({
  usage: { current: {} as { data?: unknown; isLoading: boolean; error: unknown } },
  role: { multiUser: true },
  shares: { your_role: 'owner' as string | undefined },
}))

vi.mock('@/lib/hooks/use-shared-library', () => ({
  useNotebookUsage: () => usage.current,
}))
vi.mock('@/lib/hooks/use-accounts', () => ({ useAccountRole: () => role }))
vi.mock('@/lib/hooks/use-sharing', () => ({
  useNotebookShares: () => ({ data: { your_role: shares.your_role } }),
}))

const day = (d: string, count: number) => ({ day: d, count })
const data: NotebookUsage = {
  days: 2,
  items: [
    {
      kind: 'share_link',
      target: 'share_link:a',
      label: 'For the class',
      detail: 'ab12',
      total: 5,
      by_day: [day('2026-12-01', 2), day('2026-12-02', 3)],
    },
  ],
  views_by_day: [day('2026-12-01', 2), day('2026-12-02', 3)],
  total_views: 5,
  visitors: [
    { user_id: 'user:v', user_name: 'Vi', visits: 3, first_at: '2026-12-01T10:00:00Z', last_at: '2026-12-02T10:00:00Z' },
  ],
  comments_by_day: [day('2026-12-01', 0), day('2026-12-02', 1)],
  total_comments: 1,
  threads: 1,
  commenters: 1,
}

afterEach(() => {
  cleanup()
  role.multiUser = true
  shares.your_role = 'owner'
})

describe('NotebookUsageDialog', () => {
  it('shows views per shared item, who opened it and comments', () => {
    usage.current = { data, isLoading: false, error: null }
    render(<NotebookUsageDialog notebookId="notebook:n" open onOpenChange={() => {}} />)
    expect(screen.getByText('For the class')).toBeTruthy()
    expect(screen.getByText('Vi')).toBeTruthy()
    expect(screen.getByText('collab.analytics.privacyNote')).toBeTruthy()
    expect(screen.getAllByRole('img', { name: 'collab.analytics.viewsByDay' })).toHaveLength(1)
  })

  it('says when nothing was viewed yet', () => {
    usage.current = {
      data: { ...data, items: [], visitors: [], total_views: 0 },
      isLoading: false,
      error: null,
    }
    render(<NotebookUsageDialog notebookId="notebook:n" open onOpenChange={() => {}} />)
    expect(screen.getByText('collab.analytics.noViews')).toBeTruthy()
    expect(screen.getByText('collab.analytics.noVisitors')).toBeTruthy()
  })
})

describe('NotebookUsageButton', () => {
  it('is for the owner only', () => {
    usage.current = { data, isLoading: false, error: null }
    shares.your_role = 'viewer'
    const { container } = render(<NotebookUsageButton notebookId="notebook:n" />)
    expect(container.innerHTML).toBe('')
    cleanup()
    shares.your_role = 'owner'
    render(<NotebookUsageButton notebookId="notebook:n" />)
    expect(screen.getByRole('button', { name: /collab.analytics.usageButton/ })).toBeTruthy()
  })
})
