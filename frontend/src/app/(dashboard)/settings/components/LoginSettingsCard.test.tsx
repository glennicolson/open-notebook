import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { toast } from 'sonner'
import { LoginSettingsCard } from './LoginSettingsCard'
import { authAccountApi, LoginAccount } from '@/lib/api/auth-account'
import { useAuthStore } from '@/lib/stores/auth-store'

vi.mock('@/lib/api/auth-account', () => ({
  authAccountApi: { get: vi.fn() },
}))

vi.mock('sonner', () => ({
  toast: { error: vi.fn(), success: vi.fn() },
}))

const noLogin: LoginAccount = {
  source: 'none',
  username: null,
  can_change: false,
  setup_available: true,
  setup_code_path: '/srv/open-notebook/data/login-setup-code',
  password_min_length: 10,
  user_id: null,
  display_name: null,
  email: null,
  role: null,
  has_password: true,
  totp_enabled: false,
}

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

const setupLogin = vi.fn()
const changeLogin = vi.fn()

function renderCard() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <LoginSettingsCard />
    </QueryClientProvider>
  )
}

function type(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } })
}

describe('LoginSettingsCard', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    useAuthStore.setState({ setupLogin, changeLogin })
  })

  describe('with no login yet', () => {
    beforeEach(() => {
      vi.mocked(authAccountApi.get).mockResolvedValue(noLogin)
    })

    it('warns that the app is open and says where the setup code is', async () => {
      renderCard()

      expect(await screen.findByText('loginSettings.noLogin')).toBeInTheDocument()
      expect(screen.getByText('/srv/open-notebook/data/login-setup-code')).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'loginSettings.create' })).toBeDisabled()
    })

    it('checks the password before anything is sent', async () => {
      renderCard()
      await screen.findByText('loginSettings.noLogin')
      type('loginSettings.username', 'morgan')
      type('loginSettings.setupCode', 'the-code')

      type('loginSettings.password', 'short')
      type('loginSettings.confirmPassword', 'short')
      fireEvent.click(screen.getByRole('button', { name: 'loginSettings.create' }))
      expect(await screen.findByRole('alert')).toHaveTextContent('loginSettings.passwordTooShort')

      type('loginSettings.password', 'a long enough passphrase')
      type('loginSettings.confirmPassword', 'a long enough passphrasx')
      fireEvent.click(screen.getByRole('button', { name: 'loginSettings.create' }))
      expect(await screen.findByRole('alert')).toHaveTextContent('loginSettings.passwordsDiffer')

      expect(setupLogin).not.toHaveBeenCalled()
    })

    it('creates the login and then shows it as protected', async () => {
      setupLogin.mockResolvedValue({ ok: true })
      renderCard()
      await screen.findByText('loginSettings.noLogin')
      type('loginSettings.username', '  morgan ')
      type('loginSettings.password', 'a long enough passphrase')
      type('loginSettings.confirmPassword', 'a long enough passphrase')
      type('loginSettings.setupCode', ' the-code ')
      vi.mocked(authAccountApi.get).mockResolvedValue(stored)

      fireEvent.click(screen.getByRole('button', { name: 'loginSettings.create' }))

      await waitFor(() =>
        expect(setupLogin).toHaveBeenCalledWith('morgan', 'a long enough passphrase', 'the-code')
      )
      expect(await screen.findByText('loginSettings.protected')).toBeInTheDocument()
      expect(toast.success).toHaveBeenCalledWith('loginSettings.created')
    })

    it('says so when the setup code is wrong, and when to try again after too many', async () => {
      setupLogin.mockResolvedValueOnce({ ok: false, status: 401 })
      setupLogin.mockResolvedValueOnce({ ok: false, status: 429, retryAfterSeconds: 45 })
      renderCard()
      await screen.findByText('loginSettings.noLogin')
      type('loginSettings.username', 'morgan')
      type('loginSettings.password', 'a long enough passphrase')
      type('loginSettings.confirmPassword', 'a long enough passphrase')
      type('loginSettings.setupCode', 'guess')

      fireEvent.click(screen.getByRole('button', { name: 'loginSettings.create' }))
      expect(await screen.findByRole('alert')).toHaveTextContent('loginSettings.setupCodeWrong')

      fireEvent.click(screen.getByRole('button', { name: 'loginSettings.create' }))
      await waitFor(() =>
        expect(screen.getByRole('alert')).toHaveTextContent('authSession.tooManyAttempts')
      )
      // What was typed is kept for another try.
      expect(screen.getByLabelText('loginSettings.username')).toHaveValue('morgan')
    })
  })

  describe('with a stored login', () => {
    beforeEach(() => {
      vi.mocked(authAccountApi.get).mockResolvedValue(stored)
    })

    it('needs the current password and something to change', async () => {
      renderCard()
      await screen.findByText('loginSettings.protected')
      const save = screen.getByRole('button', { name: 'loginSettings.save' })
      expect(screen.getByLabelText('loginSettings.username')).toHaveValue('morgan')
      expect(save).toBeDisabled()

      type('loginSettings.currentPassword', 'a long enough passphrase')
      expect(save).toBeDisabled()

      type('loginSettings.username', 'riley')
      expect(save).toBeEnabled()
    })

    it('sends only what changed', async () => {
      changeLogin.mockResolvedValue({ ok: true })
      renderCard()
      await screen.findByText('loginSettings.protected')
      type('loginSettings.currentPassword', 'a long enough passphrase')
      type('loginSettings.newPassword', 'another fine passphrase')
      type('loginSettings.confirmPassword', 'another fine passphrase')

      fireEvent.click(screen.getByRole('button', { name: 'loginSettings.save' }))

      await waitFor(() =>
        expect(changeLogin).toHaveBeenCalledWith('a long enough passphrase', {
          newUsername: undefined,
          newPassword: 'another fine passphrase',
        })
      )
      await waitFor(() => expect(toast.success).toHaveBeenCalledWith('loginSettings.changed'))
      expect(screen.getByLabelText('loginSettings.currentPassword')).toHaveValue('')
    })

    it('shows a wrong current password and the server’s own reason for a refusal', async () => {
      changeLogin.mockResolvedValueOnce({ ok: false, status: 401 })
      changeLogin.mockResolvedValueOnce({
        ok: false,
        status: 400,
        detail: 'The password must differ from the username.',
      })
      renderCard()
      await screen.findByText('loginSettings.protected')
      type('loginSettings.currentPassword', 'wrong')
      type('loginSettings.username', 'riley')

      fireEvent.click(screen.getByRole('button', { name: 'loginSettings.save' }))
      expect(await screen.findByRole('alert')).toHaveTextContent(
        'loginSettings.currentPasswordWrong'
      )

      fireEvent.click(screen.getByRole('button', { name: 'loginSettings.save' }))
      await waitFor(() =>
        expect(screen.getByRole('alert')).toHaveTextContent(
          'The password must differ from the username.'
        )
      )
    })
  })

  it('is read-only when the login comes from the configuration', async () => {
    vi.mocked(authAccountApi.get).mockResolvedValue({
      ...stored,
      source: 'environment',
      username: null,
      can_change: false,
    })
    renderCard()

    expect(await screen.findByText('loginSettings.fromConfiguration')).toBeInTheDocument()
    // Nothing to change; signing out everywhere still works.
    expect(screen.getAllByRole('button').map((b) => b.textContent)).toEqual([
      'loginSettings.signOutEverywhere',
    ])
    expect(screen.queryByLabelText('loginSettings.currentPassword')).not.toBeInTheDocument()
  })

  it('signs out everywhere after confirmation', async () => {
    vi.mocked(authAccountApi.get).mockResolvedValue(stored)
    const signOutEverywhere = vi.fn().mockResolvedValue(true)
    useAuthStore.setState({ signOutEverywhere })
    renderCard()

    fireEvent.click(await screen.findByRole('button', { name: 'loginSettings.signOutEverywhere' }))
    expect(signOutEverywhere).not.toHaveBeenCalled()
    const buttons = await screen.findAllByRole('button', { name: 'loginSettings.signOutEverywhere' })
    fireEvent.click(buttons[buttons.length - 1])

    await waitFor(() => expect(signOutEverywhere).toHaveBeenCalledTimes(1))
  })

  it('says so when signing out everywhere fails', async () => {
    vi.mocked(authAccountApi.get).mockResolvedValue(stored)
    useAuthStore.setState({ signOutEverywhere: vi.fn().mockResolvedValue(false) })
    renderCard()

    fireEvent.click(await screen.findByRole('button', { name: 'loginSettings.signOutEverywhere' }))
    const buttons = await screen.findAllByRole('button', { name: 'loginSettings.signOutEverywhere' })
    fireEvent.click(buttons[buttons.length - 1])

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith('loginSettings.signOutEverywhereFailed')
    )
  })

  it('says so when the settings cannot be loaded', async () => {
    vi.mocked(authAccountApi.get).mockRejectedValue(new Error('offline'))
    renderCard()

    expect(await screen.findByRole('alert')).toHaveTextContent('loginSettings.loadFailed')
  })
})
