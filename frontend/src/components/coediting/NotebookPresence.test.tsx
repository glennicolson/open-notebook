import { render, screen, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { NotebookPresence } from './NotebookPresence'
import { coeditingApi } from '@/lib/api/coediting'

vi.mock('@/lib/api/coediting', () => ({
  coeditingApi: {
    heartbeat: vi.fn(),
    leavePresence: vi.fn(async () => undefined),
  },
}))

const heartbeat = vi.mocked(coeditingApi.heartbeat)

describe('NotebookPresence', () => {
  beforeEach(() => heartbeat.mockReset())

  it('shows the other people viewing, not you', async () => {
    heartbeat.mockResolvedValue([
      { user_id: 'user:a', name: 'Ada Lovelace', viewing: [], tabs: 1, is_you: false },
      { user_id: 'user:me', name: 'Me', viewing: [], tabs: 1, is_you: true },
    ])
    const { unmount } = render(<NotebookPresence notebookId="notebook:nb" />)
    await waitFor(() => expect(screen.getByTestId('notebook-presence')).toBeInTheDocument())
    expect(screen.getByText('AL')).toBeInTheDocument()
    expect(screen.queryByText('ME')).not.toBeInTheDocument()
    expect(heartbeat).toHaveBeenCalledWith('notebook:nb', expect.any(String), undefined)
    unmount()
    expect(coeditingApi.leavePresence).toHaveBeenCalledWith('notebook:nb', expect.any(String))
  })

  it('renders nothing when you are alone', async () => {
    heartbeat.mockResolvedValue([
      { user_id: 'user:me', name: 'Me', viewing: [], tabs: 1, is_you: true },
    ])
    const { container } = render(<NotebookPresence notebookId="notebook:nb" />)
    await waitFor(() => expect(heartbeat).toHaveBeenCalled())
    expect(container).toBeEmptyDOMElement()
  })
})
