import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { toast } from 'sonner'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { TotpCard, svgDataUri } from './TotpCard'
import type { LoginAccountInfo } from '@/lib/api/accounts'
import { useAuthStore } from '@/lib/stores/auth-store'

vi.mock('sonner', () => ({
  toast: { error: vi.fn(), success: vi.fn() },
}))

const account: LoginAccountInfo = {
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

const QR = '<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0h1v1H0z"/></svg>'
const setup = { setup_token: 'setup-token', secret: 'TESTSECRETBASE32', otpauth_uri: 'otpauth://totp/x', qr_svg: QR }

const startTotp = vi.fn()
const enableTotp = vi.fn()
const disableTotp = vi.fn()

function renderCard(overrides: Partial<LoginAccountInfo> = {}) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <TotpCard account={{ ...account, ...overrides }} />
    </QueryClientProvider>
  )
}

function type(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } })
}

describe('TotpCard', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    useAuthStore.setState({ startTotp, enableTotp, disableTotp })
  })

  it('sets up an authenticator app and shows the recovery codes once', async () => {
    startTotp.mockResolvedValue({ ok: true, setup })
    enableTotp.mockResolvedValue({ ok: true, recoveryCodes: ['aaaa-bbbb-cccc-dddd'] })
    renderCard()

    fireEvent.click(screen.getByRole('button', { name: 'accounts.totpSetUp' }))
    type('accounts.currentPassword', 'test passphrase')
    fireEvent.click(screen.getByRole('button', { name: 'accounts.continue' }))
    await waitFor(() => expect(startTotp).toHaveBeenCalledWith('test passphrase'))

    // The QR code is an image from a data URI, never markup in the page.
    const qr = await screen.findByAltText('accounts.totpQrAlt')
    expect(qr).toHaveAttribute('src', svgDataUri(QR))
    expect(qr.getAttribute('src')).toMatch(/^data:image\/svg\+xml;base64,/)
    expect(document.querySelector('[role="dialog"] svg path[d="M0 0h1v1H0z"]')).toBeNull()
    expect(screen.getByDisplayValue('TESTSECRETBASE32')).toBeInTheDocument()

    type('accounts.totpCodeLabel', ' 123456 ')
    fireEvent.click(screen.getByRole('button', { name: 'accounts.totpConfirm' }))
    await waitFor(() => expect(enableTotp).toHaveBeenCalledWith('setup-token', '123456'))

    const codes = await screen.findByTestId('recovery-codes')
    expect(within(codes).getByText('aaaa-bbbb-cccc-dddd')).toBeInTheDocument()
    expect(toast.success).toHaveBeenCalledWith('accounts.totpEnabled')
  })

  it('shows a wrong password and stays on the first step', async () => {
    startTotp.mockResolvedValue({ ok: false, status: 401 })
    renderCard()
    fireEvent.click(screen.getByRole('button', { name: 'accounts.totpSetUp' }))
    type('accounts.currentPassword', 'wrong passphrase')
    fireEvent.click(screen.getByRole('button', { name: 'accounts.continue' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('loginSettings.currentPasswordWrong')
    expect(screen.queryByAltText('accounts.totpQrAlt')).toBeNull()
  })

  it('says so when the code is wrong', async () => {
    startTotp.mockResolvedValue({ ok: true, setup })
    enableTotp.mockResolvedValue({ ok: false, status: 400 })
    renderCard()
    fireEvent.click(screen.getByRole('button', { name: 'accounts.totpSetUp' }))
    type('accounts.currentPassword', 'test passphrase')
    fireEvent.click(screen.getByRole('button', { name: 'accounts.continue' }))
    await screen.findByAltText('accounts.totpQrAlt')
    type('accounts.totpCodeLabel', '000000')
    fireEvent.click(screen.getByRole('button', { name: 'accounts.totpConfirm' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('accounts.totpCodeWrong')
  })

  it('removes the authenticator app with the password', async () => {
    disableTotp.mockResolvedValue({ ok: true })
    renderCard({ totp_enabled: true })
    expect(screen.getByText('accounts.totpOn')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'accounts.totpRemove' }))
    type('accounts.currentPassword', 'test passphrase')
    const dialog = await screen.findByRole('dialog')
    fireEvent.click(within(dialog).getByRole('button', { name: 'accounts.totpRemove' }))
    await waitFor(() => expect(disableTotp).toHaveBeenCalledWith('test passphrase'))
    expect(toast.success).toHaveBeenCalledWith('accounts.totpDisabled')
  })

  it('encodes non-ASCII SVG text', () => {
    const uri = svgDataUri('<svg><title>é</title></svg>')
    const decoded = new TextDecoder().decode(
      Uint8Array.from(atob(uri.split(',')[1]), (c) => c.charCodeAt(0))
    )
    expect(decoded).toBe('<svg><title>é</title></svg>')
  })
})
