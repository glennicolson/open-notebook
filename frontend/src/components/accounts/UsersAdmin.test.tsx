import type { ReactNode } from 'react'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { UsersAdmin, setupLink } from './UsersAdmin'
import { accountsApi, type SetupCodeResponse, type UserInfo } from '@/lib/api/accounts'

vi.mock('@/lib/api/accounts', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api/accounts')>()),
  accountsApi: {
    listUsers: vi.fn(),
    createUser: vi.fn(),
    updateUser: vi.fn(),
    resetUser: vi.fn(),
    signOutUser: vi.fn(),
    deleteUser: vi.fn(),
  },
}))

// The row menu as plain buttons: Radix menus need real pointer events.
vi.mock('@/components/ui/dropdown-menu', () => ({
  DropdownMenu: ({ children }: { children: ReactNode }) => <div>{children}</div>,
  DropdownMenuTrigger: ({ children }: { children: ReactNode }) => <>{children}</>,
  DropdownMenuContent: ({ children }: { children: ReactNode }) => <div>{children}</div>,
  DropdownMenuItem: ({ children, onClick }: { children: ReactNode; onClick?: () => void }) => (
    <button type="button" onClick={onClick}>
      {children}
    </button>
  ),
}))

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
vi.stubGlobal('ResizeObserver', ResizeObserverStub)

vi.mock('sonner', () => ({
  toast: { error: vi.fn(), success: vi.fn() },
}))

function user(overrides: Partial<UserInfo>): UserInfo {
  return {
    id: 'user:x',
    username: 'x',
    display_name: 'X',
    role: 'editor',
    disabled: false,
    has_password: true,
    setup_pending: false,
    created: null,
    email: null,
    last_login: null,
    second_step: false,
    setup_code_expires: null,
    sso: false,
    ...overrides,
  }
}

const admin = user({ id: 'user:admin', username: 'admin', display_name: 'Admin', role: 'admin' })
const robin = user({ id: 'user:robin', username: 'robin', display_name: 'Robin', role: 'viewer', setup_pending: true })

const created: SetupCodeResponse = {
  user: { ...robin, username: 'new.person', setup_code_expires: '2026-12-20T10:00:00Z' },
  setup_code: 'TEST-SETUP-CODE',
  setup_url_path: '/setup-account',
}

function renderAdmin() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <UsersAdmin currentUserId={admin.id} />
    </QueryClientProvider>
  )
}

describe('UsersAdmin', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(accountsApi.listUsers).mockResolvedValue([admin, robin])
  })

  it('lists the users with their status', async () => {
    renderAdmin()
    expect(await screen.findByText('Robin')).toBeInTheDocument()
    expect(screen.getByText('accounts.statusPending')).toBeInTheDocument()
    expect(screen.getByText('accounts.statusActive')).toBeInTheDocument()
  })

  it('creates a user and shows the setup link', async () => {
    vi.mocked(accountsApi.createUser).mockResolvedValue(created)
    renderAdmin()
    fireEvent.click(await screen.findByRole('button', { name: 'accounts.newUser' }))
    const dialog = await screen.findByRole('dialog')

    fireEvent.change(within(dialog).getByLabelText('accounts.username'), { target: { value: ' new.person ' } })
    fireEvent.change(within(dialog).getByLabelText('accounts.email'), { target: { value: 'new@example.com' } })
    fireEvent.change(within(dialog).getByLabelText('accounts.role'), { target: { value: 'viewer' } })
    // Only an admin needs the creator's password.
    expect(within(dialog).queryByLabelText('accounts.currentPassword')).toBeNull()
    fireEvent.click(within(dialog).getByRole('button', { name: 'accounts.createUser' }))

    await waitFor(() =>
      expect(accountsApi.createUser).toHaveBeenCalledWith({
        username: 'new.person',
        display_name: null,
        email: 'new@example.com',
        role: 'viewer',
        current_password: null,
      })
    )
    const link = `${window.location.origin}/setup-account?username=new.person&code=TEST-SETUP-CODE`
    expect(await screen.findByDisplayValue(link)).toBeInTheDocument()
    expect(screen.getByDisplayValue('TEST-SETUP-CODE')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'common.done' }))
    await waitFor(() => expect(screen.queryByDisplayValue('TEST-SETUP-CODE')).toBeNull())
  })

  it('asks for the password before making an admin', async () => {
    vi.mocked(accountsApi.createUser).mockResolvedValue(created)
    renderAdmin()
    fireEvent.click(await screen.findByRole('button', { name: 'accounts.newUser' }))
    const dialog = await screen.findByRole('dialog')

    fireEvent.change(within(dialog).getByLabelText('accounts.username'), { target: { value: 'boss' } })
    fireEvent.change(within(dialog).getByLabelText('accounts.role'), { target: { value: 'admin' } })
    const submit = within(dialog).getByRole('button', { name: 'accounts.createUser' })
    expect(submit).toBeDisabled()
    fireEvent.change(within(dialog).getByLabelText('accounts.currentPassword'), {
      target: { value: 'test passphrase' },
    })
    fireEvent.click(submit)
    await waitFor(() =>
      expect(accountsApi.createUser).toHaveBeenCalledWith(
        expect.objectContaining({ role: 'admin', current_password: 'test passphrase' })
      )
    )
  })

  it('shows why a user could not be made', async () => {
    vi.mocked(accountsApi.createUser).mockRejectedValue(new Error('That username is taken'))
    renderAdmin()
    fireEvent.click(await screen.findByRole('button', { name: 'accounts.newUser' }))
    const dialog = await screen.findByRole('dialog')
    fireEvent.change(within(dialog).getByLabelText('accounts.username'), { target: { value: 'robin' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'accounts.createUser' }))
    expect(await within(dialog).findByRole('alert')).toBeInTheDocument()
  })

  it('resets a password and shows the new link', async () => {
    vi.mocked(accountsApi.resetUser).mockResolvedValue({ ...created, user: robin })
    renderAdmin()
    await screen.findByText('Robin')
    const rows = screen.getAllByRole('row')
    fireEvent.click(within(rows[2]).getByRole('button', { name: 'accounts.resetUser' }))

    const dialog = await screen.findByRole('dialog')
    fireEvent.change(within(dialog).getByLabelText('accounts.currentPassword'), {
      target: { value: 'test passphrase' },
    })
    fireEvent.click(within(dialog).getByRole('button', { name: 'accounts.resetUser' }))
    await waitFor(() => expect(accountsApi.resetUser).toHaveBeenCalledWith(robin.id, 'test passphrase'))
    expect(await screen.findByText('accounts.resetDoneTitle')).toBeInTheDocument()
  })

  it('edits a user', async () => {
    vi.mocked(accountsApi.updateUser).mockResolvedValue(robin)
    renderAdmin()
    await screen.findByText('Robin')
    fireEvent.click(within(screen.getAllByRole('row')[2]).getByRole('button', { name: 'common.edit' }))

    const dialog = await screen.findByRole('dialog')
    fireEvent.change(within(dialog).getByLabelText('accounts.role'), { target: { value: 'editor' } })
    fireEvent.click(within(dialog).getByRole('checkbox', { name: 'accounts.disabledLabel' }))
    fireEvent.click(within(dialog).getByRole('button', { name: 'common.save' }))
    await waitFor(() =>
      expect(accountsApi.updateUser).toHaveBeenCalledWith(robin.id, {
        display_name: 'Robin',
        email: null,
        role: 'editor',
        disabled: true,
        current_password: null,
      })
    )
  })

  it('deletes a user, giving their content to an admin', async () => {
    vi.mocked(accountsApi.deleteUser).mockResolvedValue({})
    renderAdmin()
    await screen.findByText('Robin')
    // Admins cannot delete themselves here.
    expect(within(screen.getAllByRole('row')[1]).queryByRole('button', { name: 'accounts.deleteUser' })).toBeNull()
    fireEvent.click(within(screen.getAllByRole('row')[2]).getByRole('button', { name: 'accounts.deleteUser' }))

    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByLabelText('accounts.reassignTo')).toHaveValue(admin.id)
    fireEvent.change(within(dialog).getByLabelText('accounts.currentPassword'), {
      target: { value: 'test passphrase' },
    })
    fireEvent.click(within(dialog).getByRole('button', { name: 'accounts.deleteUser' }))
    await waitFor(() => expect(accountsApi.deleteUser).toHaveBeenCalledWith(robin.id, admin.id, 'test passphrase'))
  })

  it('signs a user out everywhere', async () => {
    vi.mocked(accountsApi.signOutUser).mockResolvedValue({})
    renderAdmin()
    await screen.findByText('Robin')
    fireEvent.click(within(screen.getAllByRole('row')[2]).getByRole('button', { name: 'accounts.signOutUser' }))
    await waitFor(() => expect(vi.mocked(accountsApi.signOutUser).mock.lastCall?.[0]).toBe(robin.id))
  })

  it('builds the setup link with the username and code', () => {
    expect(setupLink({ ...created, setup_url_path: null })).toBe(
      `${window.location.origin}/setup-account?username=new.person&code=TEST-SETUP-CODE`
    )
  })
})
