import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'

const push = vi.fn()
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push }),
}))

vi.mock('@/lib/hooks/use-translation', () => ({
  useTranslation: () => ({
    t: (key: string, options?: Record<string, unknown>) =>
      options ? `${key} ${JSON.stringify(options)}` : key,
    language: 'en-US',
  }),
}))

const webauthn = vi.hoisted(() => ({
  getPasskey: vi.fn(),
  passkeysSupported: vi.fn(() => true),
}))
vi.mock('@/lib/webauthn', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/webauthn')>()),
  ...webauthn,
}))

import { PasskeyError } from '@/lib/webauthn'
import { SecondStep, useAuthStore } from '@/lib/stores/auth-store'
import { SecondStepForm } from './SecondStepForm'

const finishWithPasskey = vi.fn()
const finishWithRecoveryCode = vi.fn()
const finishWithTotp = vi.fn()

function step(overrides: Partial<SecondStep> = {}): SecondStep {
  return {
    token: 'onc_step',
    expiresAt: Date.now() + 300_000,
    passkeyOptions: { challenge: 'BAUG' },
    passkeyOrigins: ['https://notebook.example.com'],
    ...overrides,
  }
}

describe('SecondStepForm', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    webauthn.passkeysSupported.mockReturnValue(true)
    useAuthStore.setState({
      secondStep: step(),
      finishWithPasskey,
      finishWithRecoveryCode,
      finishWithTotp,
      error: null,
    })
  })

  it('asks for the passkey straight away and signs in with its answer', async () => {
    webauthn.getPasskey.mockResolvedValue({ id: 'CgsM' })
    finishWithPasskey.mockResolvedValue({ ok: true })

    render(<SecondStepForm />)

    await waitFor(() => expect(finishWithPasskey).toHaveBeenCalledWith({ id: 'CgsM' }))
    expect(webauthn.getPasskey).toHaveBeenCalledTimes(1)
    expect(webauthn.getPasskey).toHaveBeenCalledWith({ challenge: 'BAUG' }, expect.any(AbortSignal))
    await waitFor(() => expect(push).toHaveBeenCalled())
  })

  it('offers another try when the prompt was closed', async () => {
    webauthn.getPasskey.mockRejectedValueOnce(new PasskeyError('cancelled'))

    render(<SecondStepForm />)

    expect(await screen.findByRole('alert')).toHaveTextContent('passkeys.cancelled')
    expect(finishWithPasskey).not.toHaveBeenCalled()
    // The step is still open: the button is the second try.
    expect(useAuthStore.getState().secondStep).not.toBeNull()

    webauthn.getPasskey.mockResolvedValueOnce({ id: 'CgsM' })
    finishWithPasskey.mockResolvedValue({ ok: true })
    fireEvent.click(screen.getByRole('button', { name: 'passkeys.usePasskey' }))
    await waitFor(() => expect(finishWithPasskey).toHaveBeenCalled())
  })

  it('returns to the password when the server refuses the passkey', async () => {
    webauthn.getPasskey.mockResolvedValue({ id: 'CgsM' })
    finishWithPasskey.mockResolvedValue({ ok: false, status: 401 })

    render(<SecondStepForm />)

    await waitFor(() => expect(useAuthStore.getState().secondStep).toBeNull())
    expect(useAuthStore.getState().error).toBe('passkeys.refused')
    expect(push).not.toHaveBeenCalled()
  })

  it('signs in with a recovery code and forgives a typo', async () => {
    webauthn.getPasskey.mockRejectedValue(new PasskeyError('cancelled'))
    render(<SecondStepForm />)
    await screen.findByRole('alert')

    fireEvent.click(screen.getByRole('button', { name: 'passkeys.useRecoveryCode' }))
    const input = screen.getByLabelText('passkeys.recoveryCodeLabel')

    finishWithRecoveryCode.mockResolvedValueOnce({ ok: false, status: 401 })
    fireEvent.change(input, { target: { value: ' aaaa-bbbb-cccc-dddd ' } })
    fireEvent.click(screen.getByRole('button', { name: 'passkeys.signInWithCode' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('passkeys.codeWrong')
    expect(finishWithRecoveryCode).toHaveBeenCalledWith('aaaa-bbbb-cccc-dddd')
    expect(useAuthStore.getState().secondStep).not.toBeNull()

    finishWithRecoveryCode.mockResolvedValueOnce({ ok: true })
    fireEvent.click(screen.getByRole('button', { name: 'passkeys.signInWithCode' }))
    await waitFor(() => expect(push).toHaveBeenCalled())
  })

  it('lets the recovery code be chosen while the passkey prompt is still open', async () => {
    let signal: AbortSignal | undefined
    webauthn.getPasskey.mockImplementation(
      (_options: unknown, given?: AbortSignal) =>
        new Promise((_resolve, reject) => {
          signal = given
          given?.addEventListener('abort', () => reject(new PasskeyError('cancelled')))
        })
    )
    render(<SecondStepForm />)
    await waitFor(() => expect(webauthn.getPasskey).toHaveBeenCalled())

    fireEvent.click(screen.getByRole('button', { name: 'passkeys.useRecoveryCode' }))

    expect(signal?.aborted).toBe(true)
    expect(screen.getByLabelText('passkeys.recoveryCodeLabel')).not.toBeDisabled()
    // Closing the prompt on purpose is not an error.
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull())
  })

  it('returns to the password after too many wrong codes', async () => {
    useAuthStore.setState({ secondStep: step({ passkeyOptions: null }) })
    finishWithRecoveryCode.mockResolvedValue({ ok: false, status: 429, retryAfterSeconds: 45 })
    render(<SecondStepForm />)

    fireEvent.change(screen.getByLabelText('passkeys.recoveryCodeLabel'), { target: { value: 'x' } })
    fireEvent.click(screen.getByRole('button', { name: 'passkeys.signInWithCode' }))

    await waitFor(() => expect(useAuthStore.getState().secondStep).toBeNull())
    expect(useAuthStore.getState().error).toBe('authSession.tooManyAttempts {"seconds":45}')
  })

  it('names the address to use when no passkey belongs to this one', () => {
    useAuthStore.setState({ secondStep: step({ passkeyOptions: null }) })
    render(<SecondStepForm />)

    expect(
      screen.getByText('passkeys.notHere {"origins":"https://notebook.example.com"}')
    ).toBeInTheDocument()
    expect(webauthn.getPasskey).not.toHaveBeenCalled()
    // Only the recovery code is on offer.
    expect(screen.getByLabelText('passkeys.recoveryCodeLabel')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'passkeys.usePasskey' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'passkeys.backToPasskey' })).toBeNull()
  })

  it('says so where the browser cannot use passkeys', () => {
    webauthn.passkeysSupported.mockReturnValue(false)
    render(<SecondStepForm />)
    expect(screen.getByText('passkeys.unsupported')).toBeInTheDocument()
    expect(webauthn.getPasskey).not.toHaveBeenCalled()
    expect(screen.getByLabelText('passkeys.recoveryCodeLabel')).toBeInTheDocument()
  })

  it('does not send an answer for a step that has run out', async () => {
    useAuthStore.setState({ secondStep: step({ expiresAt: Date.now() - 1, passkeyOptions: null }) })
    render(<SecondStepForm />)

    fireEvent.change(screen.getByLabelText('passkeys.recoveryCodeLabel'), { target: { value: 'x' } })
    fireEvent.click(screen.getByRole('button', { name: 'passkeys.signInWithCode' }))

    await waitFor(() => expect(useAuthStore.getState().secondStep).toBeNull())
    expect(useAuthStore.getState().error).toBe('passkeys.expired')
    expect(finishWithRecoveryCode).not.toHaveBeenCalled()
  })

  it('starts again on request', () => {
    useAuthStore.setState({ secondStep: step({ passkeyOptions: null }) })
    render(<SecondStepForm />)
    fireEvent.click(screen.getByRole('button', { name: 'passkeys.startOver' }))
    expect(useAuthStore.getState().secondStep).toBeNull()
  })

  describe('with an authenticator app', () => {
    it('asks for its code when there is no passkey, and forgives a typo', async () => {
      useAuthStore.setState({ secondStep: step({ passkeyOptions: null, totp: true }) })
      render(<SecondStepForm />)

      expect(screen.getByText('accounts.totpStepDesc')).toBeInTheDocument()
      expect(webauthn.getPasskey).not.toHaveBeenCalled()
      const input = screen.getByLabelText('accounts.totpCodeLabel')
      expect(input).toHaveAttribute('inputmode', 'numeric')

      finishWithTotp.mockResolvedValueOnce({ ok: false, status: 401 })
      fireEvent.change(input, { target: { value: ' 123456 ' } })
      fireEvent.click(screen.getByRole('button', { name: 'passkeys.signInWithCode' }))
      expect(await screen.findByRole('alert')).toHaveTextContent('accounts.totpCodeWrong')
      expect(finishWithTotp).toHaveBeenCalledWith('123456')
      expect(finishWithRecoveryCode).not.toHaveBeenCalled()

      finishWithTotp.mockResolvedValueOnce({ ok: true })
      fireEvent.click(screen.getByRole('button', { name: 'passkeys.signInWithCode' }))
      await waitFor(() => expect(push).toHaveBeenCalled())
    })

    it('can switch from the passkey to the code', async () => {
      webauthn.getPasskey.mockReturnValue(new Promise(() => undefined))
      useAuthStore.setState({ secondStep: step({ totp: true }) })
      render(<SecondStepForm />)

      fireEvent.click(await screen.findByRole('button', { name: 'accounts.useTotpCode' }))
      expect(screen.getByLabelText('accounts.totpCodeLabel')).toBeInTheDocument()
    })

    it('can fall back to a recovery code', () => {
      useAuthStore.setState({ secondStep: step({ passkeyOptions: null, totp: true }) })
      render(<SecondStepForm />)

      fireEvent.click(screen.getByRole('button', { name: 'passkeys.useRecoveryCode' }))
      expect(screen.getByLabelText('passkeys.recoveryCodeLabel')).toBeInTheDocument()
      fireEvent.click(screen.getByRole('button', { name: 'accounts.useTotpCode' }))
      expect(screen.getByLabelText('accounts.totpCodeLabel')).toBeInTheDocument()
    })
  })
})
