import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AccessKeysCard } from './AccessKeysCard'
import { accountsApi, type AccessKeyCreated, type AccessKeyInfo, type LoginAccountInfo } from '@/lib/api/accounts'

vi.mock('@/lib/api/accounts', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api/accounts')>()),
  accountsApi: {
    listAccessKeys: vi.fn(),
    createAccessKey: vi.fn(),
    deleteAccessKey: vi.fn(),
  },
}))

vi.mock('@/lib/hooks/use-notebooks', () => ({
  useNotebooks: () => ({ data: [{ id: 'notebook:1', name: 'Research' }] }),
}))

// Radix Checkbox measures itself with ResizeObserver, which jsdom lacks.
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
vi.stubGlobal('ResizeObserver', ResizeObserverStub)

/** The first argument of the latest call (TanStack passes a context after it). */
function sent(mock: unknown) {
  return vi.mocked(mock as (...args: unknown[]) => unknown).mock.lastCall?.[0]
}

vi.mock('sonner', () => ({
  toast: { error: vi.fn(), success: vi.fn() },
}))

const editor: LoginAccountInfo = {
  source: 'database',
  username: 'casey',
  can_change: true,
  setup_available: false,
  setup_code_path: null,
  password_min_length: 10,
  user_id: 'user:casey',
  display_name: 'Casey',
  email: null,
  role: 'editor',
  has_password: true,
  totp_enabled: false,
}

function key(overrides: Partial<AccessKeyInfo>): AccessKeyInfo {
  return {
    id: 'access_key:1',
    name: 'Agent',
    hint: 'onk_test…',
    scopes: ['read'],
    notebook_ids: null,
    created: null,
    expired: false,
    expires_at: null,
    last_used: null,
    user_id: null,
    username: null,
    ...overrides,
  }
}

const TOKEN = 'onk_test-token-not-real-0000000000000000000000'

const created: AccessKeyCreated = {
  token: TOKEN,
  key: key({ scopes: ['read', 'write'] }),
}

function renderCard(account: LoginAccountInfo = editor, isAdmin = false) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <AccessKeysCard account={account} isAdmin={isAdmin} />
    </QueryClientProvider>
  )
}

async function openCreate() {
  fireEvent.click(await screen.findByRole('button', { name: 'accounts.newKey' }))
  return screen.findByRole('dialog')
}

describe('AccessKeysCard', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(accountsApi.listAccessKeys).mockResolvedValue([])
  })

  it('offers only the scopes the role allows', async () => {
    renderCard({ ...editor, role: 'viewer' })
    const dialog = await openCreate()
    const read = within(dialog).getByRole('checkbox', { name: 'accounts.scopeRead' })
    expect(read).toBeChecked()
    expect(read).toBeDisabled()
    expect(within(dialog).queryByRole('checkbox', { name: 'accounts.scopeWrite' })).toBeNull()
    expect(within(dialog).queryByRole('checkbox', { name: 'accounts.scopeAdmin' })).toBeNull()
  })

  it('creates a key and shows the token once', async () => {
    vi.mocked(accountsApi.createAccessKey).mockResolvedValue(created)
    renderCard()
    const dialog = await openCreate()

    expect(within(dialog).queryByRole('checkbox', { name: 'accounts.scopeAdmin' })).toBeNull()
    fireEvent.change(within(dialog).getByLabelText('accounts.keyName'), { target: { value: ' Agent ' } })
    fireEvent.click(within(dialog).getByRole('checkbox', { name: 'accounts.scopeWrite' }))
    fireEvent.click(within(dialog).getByRole('checkbox', { name: 'Research' }))
    fireEvent.change(within(dialog).getByLabelText('accounts.keyExpiry'), { target: { value: '' } })
    const submit = within(dialog).getByRole('button', { name: 'accounts.createKey' })
    expect(submit).toBeDisabled()
    fireEvent.change(within(dialog).getByLabelText('accounts.currentPassword'), {
      target: { value: 'test passphrase' },
    })
    fireEvent.click(submit)

    await waitFor(() =>
      expect(sent(accountsApi.createAccessKey)).toEqual({
        name: 'Agent',
        scopes: ['read', 'write'],
        notebook_ids: ['notebook:1'],
        expires_in_days: null,
        current_password: 'test passphrase',
        totp_code: null,
      })
    )

    expect(await screen.findByText('accounts.keyCreatedTitle')).toBeInTheDocument()
    expect(screen.getByDisplayValue(TOKEN)).toBeInTheDocument()
    expect(screen.getByText('accounts.keyUsage')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'accounts.keySaved' }))
    await waitFor(() => expect(screen.queryByDisplayValue(TOKEN)).toBeNull())
    // Opening the form again shows no trace of the token.
    await openCreate()
    expect(screen.queryByDisplayValue(TOKEN)).toBeNull()
  })

  it('the token dialog cannot be dismissed with Escape', async () => {
    vi.mocked(accountsApi.createAccessKey).mockResolvedValue(created)
    renderCard()
    const dialog = await openCreate()
    fireEvent.change(within(dialog).getByLabelText('accounts.keyName'), { target: { value: 'Agent' } })
    fireEvent.change(within(dialog).getByLabelText('accounts.currentPassword'), {
      target: { value: 'test passphrase' },
    })
    fireEvent.click(within(dialog).getByRole('button', { name: 'accounts.createKey' }))

    const token = await screen.findByDisplayValue(TOKEN)
    fireEvent.keyDown(token, { key: 'Escape' })
    expect(screen.getByDisplayValue(TOKEN)).toBeInTheDocument()
  })

  it('confirms with the authenticator code when the account has no password', async () => {
    vi.mocked(accountsApi.createAccessKey).mockResolvedValue(created)
    renderCard({ ...editor, has_password: false, totp_enabled: true })
    const dialog = await openCreate()

    expect(within(dialog).queryByLabelText('accounts.currentPassword')).toBeNull()
    fireEvent.change(within(dialog).getByLabelText('accounts.keyName'), { target: { value: 'Agent' } })
    fireEvent.change(within(dialog).getByLabelText('accounts.totpCodeLabel'), { target: { value: ' 123456 ' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'accounts.createKey' }))

    await waitFor(() =>
      expect(sent(accountsApi.createAccessKey)).toEqual(
        expect.objectContaining({ current_password: null, totp_code: '123456' })
      )
    )
  })

  it('shows a refused password in the form', async () => {
    vi.mocked(accountsApi.createAccessKey).mockRejectedValue(new Error('That password is not right'))
    renderCard()
    const dialog = await openCreate()
    fireEvent.change(within(dialog).getByLabelText('accounts.keyName'), { target: { value: 'Agent' } })
    fireEvent.change(within(dialog).getByLabelText('accounts.currentPassword'), {
      target: { value: 'wrong passphrase' },
    })
    fireEvent.click(within(dialog).getByRole('button', { name: 'accounts.createKey' }))
    expect(await within(dialog).findByRole('alert')).toBeInTheDocument()
    expect(screen.queryByText('accounts.keyCreatedTitle')).toBeNull()
  })

  it('lists keys and revokes one after confirming', async () => {
    vi.mocked(accountsApi.listAccessKeys).mockResolvedValue([
      key({ hint: 'onk_abcd…', notebook_ids: ['notebook:1'] }),
    ])
    vi.mocked(accountsApi.deleteAccessKey).mockResolvedValue(undefined as never)
    renderCard()

    expect(await screen.findByText('Agent')).toBeInTheDocument()
    expect(screen.getByText(/accounts\.keyLimited/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'accounts.revoke: Agent' }))
    fireEvent.click(await screen.findByRole('button', { name: 'accounts.revoke' }))
    await waitFor(() => expect(sent(accountsApi.deleteAccessKey)).toBe('access_key:1'))
  })

  it("lets admins list everyone's keys", async () => {
    renderCard({ ...editor, role: 'admin' }, true)
    await waitFor(() => expect(accountsApi.listAccessKeys).toHaveBeenCalledWith(false))
    fireEvent.click(screen.getByRole('checkbox', { name: 'accounts.keysEveryone' }))
    await waitFor(() => expect(accountsApi.listAccessKeys).toHaveBeenCalledWith(true))
  })

  it('does not offer everyone\'s keys to others', async () => {
    renderCard()
    await screen.findByText('accounts.noKeys')
    expect(screen.queryByRole('checkbox', { name: 'accounts.keysEveryone' })).toBeNull()
  })
})
