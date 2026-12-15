import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { toast } from 'sonner'
import { PasskeysSettingsCard } from './PasskeysSettingsCard'
import { authAccountApi, LoginAccount } from '@/lib/api/auth-account'
import { passkeysApi, PasskeyList } from '@/lib/api/passkeys'
import { useAuthStore } from '@/lib/stores/auth-store'

vi.mock('@/lib/api/auth-account', () => ({
  authAccountApi: { get: vi.fn() },
}))

vi.mock('@/lib/api/passkeys', () => ({
  passkeysApi: { list: vi.fn() },
}))

vi.mock('sonner', () => ({
  toast: { error: vi.fn(), success: vi.fn() },
}))

const supported = vi.hoisted(() => vi.fn(() => true))
vi.mock('@/lib/webauthn', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/webauthn')>()),
  passkeysSupported: supported,
}))

const stored: LoginAccount = {
  source: 'database',
  username: 'morgan',
  can_change: true,
  setup_available: false,
  setup_code_path: null,
  password_min_length: 10,
  user_id: null,
  display_name: null,
  email: null,
  role: null,
  has_password: true,
  totp_enabled: false,
}

const none: PasskeyList = { available: true, passkeys: [], recovery_codes_left: 0, max_passkeys: 20, totp_enabled: false }
const two: PasskeyList = {
  available: true,
  passkeys: [
    { id: 'p1', name: 'Laptop', origin: 'https://notebook.example.com', created: '2026-12-01T10:00:00Z', last_used: '2026-12-10T10:00:00Z' },
    { id: 'p2', name: 'Phone', origin: 'https://notebook.example.com', created: '2026-12-02T10:00:00Z', last_used: null },
  ],
  recovery_codes_left: 9,
  max_passkeys: 20,
  totp_enabled: false,
}

const addPasskey = vi.fn()
const removePasskey = vi.fn()
const newRecoveryCodes = vi.fn()

function renderCard() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <PasskeysSettingsCard />
    </QueryClientProvider>
  )
}

function type(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } })
}

describe('PasskeysSettingsCard', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    supported.mockReturnValue(true)
    vi.mocked(authAccountApi.get).mockResolvedValue(stored)
    vi.mocked(passkeysApi.list).mockResolvedValue(none)
    useAuthStore.setState({ addPasskey, removePasskey, newRecoveryCodes })
  })

  it('needs a login first', async () => {
    vi.mocked(authAccountApi.get).mockResolvedValue({ ...stored, source: 'none', username: null })
    renderCard()
    expect(await screen.findByText('passkeys.needsLogin')).toBeInTheDocument()
    expect(passkeysApi.list).not.toHaveBeenCalled()
  })

  it('is not offered for a login set in the configuration', async () => {
    vi.mocked(authAccountApi.get).mockResolvedValue({ ...stored, source: 'environment', can_change: false })
    renderCard()
    expect(await screen.findByText('passkeys.fromConfiguration')).toBeInTheDocument()
    expect(passkeysApi.list).not.toHaveBeenCalled()
  })

  it('adds the first passkey and shows the recovery codes once', async () => {
    addPasskey.mockResolvedValue({ ok: true, recoveryCodes: ['abcd-efgh-jkmn-pqrs', 'wxyz-wxyz-wxyz-wxyz'] })
    renderCard()
    expect(await screen.findByText('passkeys.off')).toBeInTheDocument()

    type('loginSettings.currentPassword', 'the current passphrase')
    type('passkeys.name', '  Laptop ')
    fireEvent.click(screen.getByRole('button', { name: 'passkeys.add' }))

    await waitFor(() => expect(addPasskey).toHaveBeenCalledWith('the current passphrase', 'Laptop'))
    const codes = await screen.findByTestId('recovery-codes')
    expect(within(codes).getByText('abcd-efgh-jkmn-pqrs')).toBeInTheDocument()
    expect(toast.success).toHaveBeenCalledWith('passkeys.firstAddedToast')
    // The password does not linger in the form.
    expect(screen.getByLabelText('loginSettings.currentPassword')).toHaveValue('')
    await waitFor(() => expect(passkeysApi.list).toHaveBeenCalledTimes(2))

    fireEvent.click(screen.getByRole('button', { name: 'passkeys.codesSaved' }))
    await waitFor(() => expect(screen.queryByTestId('recovery-codes')).toBeNull())
  })

  it('asks for the current password before anything is sent', async () => {
    renderCard()
    await screen.findByText('passkeys.off')
    fireEvent.click(screen.getByRole('button', { name: 'passkeys.add' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('passkeys.passwordNeeded')
    expect(addPasskey).not.toHaveBeenCalled()
  })

  it.each([
    [{ ok: false, status: 401 }, 'loginSettings.currentPasswordWrong'],
    [{ ok: false, passkeyError: 'duplicate' }, 'passkeys.alreadyRegistered'],
    [{ ok: false, passkeyError: 'cancelled' }, 'passkeys.cancelled'],
    [{ ok: false, status: 400, detail: 'Passkeys work on https only.' }, 'Passkeys work on https only.'],
  ])('explains a refusal: %j', async (result, message) => {
    addPasskey.mockResolvedValue(result)
    renderCard()
    await screen.findByText('passkeys.off')
    type('loginSettings.currentPassword', 'x')
    fireEvent.click(screen.getByRole('button', { name: 'passkeys.add' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(message)
    expect(toast.success).not.toHaveBeenCalled()
  })

  it('lists the passkeys with where they work', async () => {
    vi.mocked(passkeysApi.list).mockResolvedValue(two)
    renderCard()
    expect(await screen.findByText('passkeys.on')).toBeInTheDocument()
    expect(screen.getByText('Laptop')).toBeInTheDocument()
    expect(screen.getByText('Phone')).toBeInTheDocument()
    expect(screen.getByText(/passkeys\.neverUsed/)).toBeInTheDocument()
    expect(screen.getByTestId('recovery-codes-left')).toBeInTheDocument()
  })

  it('removes a passkey after a confirmation', async () => {
    vi.mocked(passkeysApi.list).mockResolvedValue(two)
    removePasskey.mockResolvedValue({ ok: true })
    renderCard()
    await screen.findByText('Phone')

    // Without the password nothing opens.
    fireEvent.click(screen.getByRole('button', { name: 'passkeys.remove: Phone' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('passkeys.passwordNeeded')

    type('loginSettings.currentPassword', 'the current passphrase')
    fireEvent.click(screen.getByRole('button', { name: 'passkeys.remove: Phone' }))
    const dialog = await screen.findByRole('alertdialog')
    fireEvent.click(within(dialog).getByRole('button', { name: 'passkeys.remove' }))

    await waitFor(() => expect(removePasskey).toHaveBeenCalledWith('p2', 'the current passphrase'))
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('passkeys.removed'))
  })

  it('creates new recovery codes after a confirmation', async () => {
    vi.mocked(passkeysApi.list).mockResolvedValue(two)
    newRecoveryCodes.mockResolvedValue({ ok: true, recoveryCodes: ['wxyz-wxyz-wxyz-wxyz'] })
    renderCard()
    await screen.findByText('Phone')

    type('loginSettings.currentPassword', 'the current passphrase')
    fireEvent.click(screen.getByRole('button', { name: 'passkeys.newCodes' }))
    const dialog = await screen.findByRole('alertdialog')
    fireEvent.click(within(dialog).getByRole('button', { name: 'passkeys.newCodes' }))

    await waitFor(() => expect(newRecoveryCodes).toHaveBeenCalledWith('the current passphrase'))
    expect(await screen.findByText('wxyz-wxyz-wxyz-wxyz')).toBeInTheDocument()
  })

  it('says so where the browser cannot register a passkey', async () => {
    supported.mockReturnValue(false)
    renderCard()
    expect(await screen.findByText('passkeys.unsupported')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'passkeys.add' })).toBeDisabled()
  })

  it('reports a list that could not be loaded', async () => {
    vi.mocked(passkeysApi.list).mockRejectedValue(new Error('down'))
    renderCard()
    expect(await screen.findByRole('alert')).toHaveTextContent('passkeys.loadFailed')
  })
})
