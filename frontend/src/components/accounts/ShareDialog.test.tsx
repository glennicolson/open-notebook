import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ShareDialog, shareLinkUrl } from './ShareDialog'
import { sharingApi, type NotebookShares, type ShareLinkInfo } from '@/lib/api/sharing'
import { accountsApi } from '@/lib/api/accounts'

vi.mock('@/lib/api/sharing', () => ({
  sharingApi: {
    shares: vi.fn(),
    share: vi.fn(),
    unshare: vi.fn(),
    transfer: vi.fn(),
    links: vi.fn(),
    createLink: vi.fn(),
    revokeLink: vi.fn(),
  },
}))

vi.mock('@/lib/api/accounts', () => ({
  accountsApi: { directory: vi.fn() },
}))

vi.mock('@/lib/api/chat', () => ({
  chatApi: { listSessions: vi.fn(async () => [{ id: 'chat:1', title: 'Budget questions' }]) },
}))

vi.mock('@/lib/hooks/use-artifacts', () => ({
  useArtifacts: () => ({
    data: [
      { id: 'artifact:1', title: 'Summary', status: 'completed' },
      { id: 'artifact:2', title: 'Still running', status: 'running' },
    ],
  }),
}))

vi.mock('sonner', () => ({
  toast: { error: vi.fn(), success: vi.fn() },
}))

const owner = { id: 'user:owner', username: 'owner', display_name: 'Owner' }
const reader = { id: 'user:reader', username: 'reader', display_name: 'reader' }
const newcomer = { id: 'user:new', username: 'newcomer', display_name: 'New Person' }

function shares(yourRole: NotebookShares['your_role']): NotebookShares {
  return {
    owner,
    your_role: yourRole,
    shares: [
      { user_id: reader.id, username: reader.username, display_name: reader.display_name, role: 'viewer', created: null },
    ],
  }
}

function link(overrides: Partial<ShareLinkInfo>): ShareLinkInfo {
  return {
    id: 'share_link:1',
    hint: 'onl_test…',
    kind: 'notebook',
    notebook_id: 'notebook:1',
    label: '',
    views: 0,
    created: null,
    created_by: null,
    expired: false,
    expires_at: null,
    last_used: null,
    target_id: null,
    ...overrides,
  }
}

function renderDialog(props: Partial<Parameters<typeof ShareDialog>[0]> = {}) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <ShareDialog notebookId="notebook:1" open onOpenChange={vi.fn()} {...props} />
    </QueryClientProvider>
  )
}

describe('ShareDialog', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(accountsApi.directory).mockResolvedValue([owner, reader, newcomer])
    vi.mocked(sharingApi.links).mockResolvedValue([])
  })

  it('lets the owner share with someone not yet on the list', async () => {
    vi.mocked(sharingApi.shares).mockResolvedValue(shares('owner'))
    vi.mocked(sharingApi.share).mockResolvedValue(shares('owner'))
    renderDialog()

    const person = await screen.findByLabelText('accounts.sharePerson')
    // The owner and people already on the list are not offered again.
    await screen.findAllByRole('option', { name: 'New Person (newcomer)' })
    const offered = Array.from((person as HTMLSelectElement).options).map((o) => o.value)
    expect(offered).toEqual(['', newcomer.id])

    fireEvent.change(person, { target: { value: newcomer.id } })
    fireEvent.change(screen.getByLabelText('accounts.role'), { target: { value: 'editor' } })
    fireEvent.click(screen.getByRole('button', { name: 'accounts.share' }))

    await waitFor(() => expect(sharingApi.share).toHaveBeenCalledWith('notebook:1', newcomer.id, 'editor'))
  })

  it('lets the owner change a role and stop sharing', async () => {
    vi.mocked(sharingApi.shares).mockResolvedValue(shares('owner'))
    vi.mocked(sharingApi.share).mockResolvedValue(shares('owner'))
    vi.mocked(sharingApi.unshare).mockResolvedValue(shares('owner'))
    renderDialog()

    fireEvent.change(await screen.findByLabelText('accounts.role: reader'), { target: { value: 'editor' } })
    await waitFor(() => expect(sharingApi.share).toHaveBeenCalledWith('notebook:1', reader.id, 'editor'))

    fireEvent.click(screen.getByRole('button', { name: 'accounts.stopSharing: reader' }))
    await waitFor(() => expect(sharingApi.unshare).toHaveBeenCalledWith('notebook:1', reader.id))
  })

  it('transfers ownership only after confirming', async () => {
    vi.mocked(sharingApi.shares).mockResolvedValue(shares('owner'))
    vi.mocked(sharingApi.transfer).mockResolvedValue(shares('editor'))
    renderDialog()

    const target = await screen.findByLabelText('accounts.transferTo')
    await screen.findAllByRole('option', { name: 'New Person (newcomer)' })
    fireEvent.change(target, { target: { value: newcomer.id } })
    fireEvent.click(screen.getByRole('button', { name: 'accounts.transfer' }))
    expect(sharingApi.transfer).not.toHaveBeenCalled()

    const buttons = await screen.findAllByRole('button', { name: 'accounts.transfer' })
    fireEvent.click(buttons[buttons.length - 1])
    await waitFor(() => expect(sharingApi.transfer).toHaveBeenCalledWith('notebook:1', newcomer.id))
  })

  it('shows editors the list without controls', async () => {
    vi.mocked(sharingApi.shares).mockResolvedValue(shares('editor'))
    renderDialog()

    expect(await screen.findByText('accounts.shareOwnerOnly')).toBeInTheDocument()
    expect(screen.getByText('reader')).toBeInTheDocument()
    expect(screen.queryByLabelText('accounts.sharePerson')).toBeNull()
    expect(screen.queryByRole('button', { name: 'accounts.stopSharing: reader' })).toBeNull()
    expect(accountsApi.directory).not.toHaveBeenCalled()
    // Editors may make links.
    expect(screen.getByRole('tab', { name: 'accounts.linksTab' })).toBeInTheDocument()
  })

  it('gives viewers no links tab', async () => {
    vi.mocked(sharingApi.shares).mockResolvedValue(shares('viewer'))
    renderDialog({ initialTab: 'links' })

    expect(await screen.findByText('accounts.shareOwnerOnly')).toBeInTheDocument()
    expect(screen.queryByRole('tab', { name: 'accounts.linksTab' })).toBeNull()
    expect(sharingApi.links).not.toHaveBeenCalled()
  })

  it('makes an artifact link and shows its address once', async () => {
    vi.mocked(sharingApi.shares).mockResolvedValue(shares('editor'))
    vi.mocked(sharingApi.createLink).mockResolvedValue({
      token: 'onl_test-token',
      url_path: '/shared/onl_test-token',
      link: link({ kind: 'artifact', target_id: 'artifact:1' }),
    })
    renderDialog({ initialTab: 'links', initialKind: 'artifact', initialTarget: 'artifact:1' })

    const target = await screen.findByLabelText('accounts.linkArtifact')
    // Only finished artifacts can be shared.
    expect(screen.queryByRole('option', { name: 'Still running' })).toBeNull()
    expect(target).toHaveValue('artifact:1')

    fireEvent.change(screen.getByLabelText('accounts.linkLabel'), { target: { value: '  For the team ' } })
    fireEvent.change(screen.getByLabelText('accounts.keyExpiry'), { target: { value: '' } })
    fireEvent.click(screen.getByRole('button', { name: 'accounts.createLink' }))

    await waitFor(() =>
      expect(sharingApi.createLink).toHaveBeenCalledWith('notebook:1', {
        kind: 'artifact',
        target_id: 'artifact:1',
        label: 'For the team',
        expires_in_days: null,
      })
    )
    expect(await screen.findByDisplayValue(`${window.location.origin}/shared/onl_test-token`)).toBeInTheDocument()
  })

  it('needs a target before a chat link can be made', async () => {
    vi.mocked(sharingApi.shares).mockResolvedValue(shares('owner'))
    renderDialog({ initialTab: 'links' })

    fireEvent.change(await screen.findByLabelText('accounts.linkWhat'), { target: { value: 'chat' } })
    const create = screen.getByRole('button', { name: 'accounts.createLink' })
    expect(create).toBeDisabled()

    await screen.findByRole('option', { name: 'Budget questions' })
    fireEvent.change(screen.getByLabelText('accounts.linkChat'), { target: { value: 'chat:1' } })
    expect(create).toBeEnabled()
  })

  it('revokes a link', async () => {
    vi.mocked(sharingApi.shares).mockResolvedValue(shares('editor'))
    vi.mocked(sharingApi.links).mockResolvedValue([
      link({ hint: 'onl_abcd…', label: 'Class', views: 3 }),
    ])
    vi.mocked(sharingApi.revokeLink).mockResolvedValue(link({ label: 'Class' }))
    renderDialog({ initialTab: 'links' })

    fireEvent.click(await screen.findByRole('button', { name: 'accounts.revoke: Class' }))
    await waitFor(() => expect(sharingApi.revokeLink).toHaveBeenCalledWith('share_link:1'))
  })

  it('builds the public address from the path', () => {
    expect(shareLinkUrl({ token: 't', url_path: '/shared/t', link: {} as never })).toBe(
      `${window.location.origin}/shared/t`
    )
  })
})
