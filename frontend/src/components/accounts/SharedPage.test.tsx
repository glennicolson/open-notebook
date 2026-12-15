import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { AxiosError, AxiosHeaders } from 'axios'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { SharedPage } from './SharedPage'
import { sharingApi } from '@/lib/api/sharing'
import type { SharedView } from '@/lib/types/shared'

vi.mock('@/lib/api/sharing', () => ({
  sharingApi: { shared: vi.fn() },
}))

vi.mock('@/components/artifacts/renderers/registry', () => ({
  ArtifactView: ({ artifact }: { artifact: { renderer: string; content: string | null } }) => (
    <div data-testid="artifact" data-renderer={artifact.renderer}>
      {artifact.content}
    </div>
  ),
}))

function httpError(status: number) {
  const headers = new AxiosHeaders()
  return new AxiosError('failed', String(status), undefined, undefined, {
    status,
    statusText: '',
    headers,
    config: { headers },
    data: {},
  })
}

const view: SharedView = {
  kind: 'notebook',
  notebook_name: 'Field notes',
  notebook_description: 'What we found',
  label: '',
  notes: [{ id: 'note:1', title: 'Summary', content: 'See [the paper](https://example.org/paper).' }],
  sources: [
    { id: 'source:1', title: 'A paper', url: 'https://example.org/paper' },
    { id: 'source:2', title: 'Local file', url: 'javascript:alert(1)' },
  ],
  artifacts: [{ id: 'artifact:1', title: 'Timeline', format: 'markdown', content: '# Plan' }],
  messages: [],
  expires_at: null,
}

function renderPage() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <SharedPage token="onl_test-token" />
    </QueryClientProvider>
  )
}

describe('SharedPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('shows a friendly page for a link that does not work', async () => {
    vi.mocked(sharingApi.shared).mockRejectedValue(httpError(404))
    renderPage()
    expect(await screen.findByText('accounts.sharedMissingTitle')).toBeInTheDocument()
    expect(screen.getByText('accounts.sharedMissingDesc')).toBeInTheDocument()
    expect(sharingApi.shared).toHaveBeenCalledTimes(1)
  })

  it('asks to wait when rate limited', async () => {
    vi.mocked(sharingApi.shared).mockRejectedValue(httpError(429))
    renderPage()
    expect(await screen.findByText('accounts.sharedBusyTitle')).toBeInTheDocument()
  })

  it('renders the shared notebook read-only, with safe links', async () => {
    vi.mocked(sharingApi.shared).mockResolvedValue(view)
    renderPage()

    expect(await screen.findByRole('heading', { name: 'Field notes' })).toBeInTheDocument()
    expect(screen.getByText('accounts.sharedReadOnly')).toBeInTheDocument()
    expect(screen.getByTestId('artifact')).toHaveAttribute('data-renderer', 'markdown')

    const inNote = screen.getByRole('link', { name: 'the paper' })
    expect(inNote).toHaveAttribute('rel', 'noopener noreferrer nofollow')
    expect(inNote).toHaveAttribute('target', '_blank')

    const source = screen.getByRole('link', { name: /A paper/ })
    expect(source).toHaveAttribute('href', 'https://example.org/paper')
    expect(source).toHaveAttribute('rel', 'noopener noreferrer nofollow')
    // A source address that is not http(s) is shown as text only.
    expect(screen.getByText('Local file').closest('a')).toBeNull()
  })

  it('renders a shared chat', async () => {
    vi.mocked(sharingApi.shared).mockResolvedValue({
      ...view,
      kind: 'chat',
      label: 'Budget chat',
      chat_title: 'Budget',
      notes: [],
      sources: [],
      artifacts: [],
      messages: [
        { role: 'human', content: 'How much?' },
        { role: 'ai', content: 'About **ten**.' },
      ],
      expires_at: '2027-01-31T00:00:00Z',
    })
    renderPage()

    expect(await screen.findByRole('heading', { name: 'Budget chat' })).toBeInTheDocument()
    expect(screen.getByText('accounts.sharedQuestion')).toBeInTheDocument()
    expect(screen.getByText('How much?')).toBeInTheDocument()
    expect(screen.getByText('ten')).toBeInTheDocument()
    expect(screen.getByText('accounts.sharedExpires')).toBeInTheDocument()
  })
})
