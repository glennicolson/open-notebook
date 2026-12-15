import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'

const login = vi.fn()
const authState = {
  error: null as string | null,
  retryAfterSeconds: null as number | null,
  usernameRequired: false,
}

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn() }),
}))

vi.mock('@/lib/config', () => ({
  getConfig: vi.fn(async () => ({ apiUrl: 'http://api.test', version: '1.0.0', buildTime: '' })),
}))

vi.mock('@/lib/hooks/use-auth', () => ({
  useAuth: () => ({ login, isLoading: false, error: authState.error }),
}))

vi.mock('@/lib/stores/auth-store', () => ({
  useAuthStore: () => ({
    authRequired: true,
    usernameRequired: authState.usernameRequired,
    checkAuthRequired: vi.fn(),
    hasHydrated: true,
    isAuthenticated: false,
    retryAfterSeconds: authState.retryAfterSeconds,
  }),
}))

// The global mock returns the bare key; this one also shows the interpolation
// values so the lockout time can be asserted.
vi.mock('@/lib/hooks/use-translation', () => ({
  useTranslation: () => ({
    t: (key: string, options?: Record<string, unknown>) =>
      options ? `${key} ${JSON.stringify(options)}` : key,
    language: 'en-US',
  }),
}))

import { LoginForm } from './LoginForm'

describe('LoginForm', () => {
  beforeEach(() => {
    login.mockReset()
    authState.error = null
    authState.retryAfterSeconds = null
    authState.usernameRequired = false
  })

  it('submits the typed password', async () => {
    render(<LoginForm />)

    fireEvent.change(screen.getByPlaceholderText('auth.passwordPlaceholder'), {
      target: { value: 'secret' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'auth.signIn' }))

    await waitFor(() => expect(login).toHaveBeenCalledWith('secret', undefined))
    // No username on this server: no field for one.
    expect(screen.queryByPlaceholderText('authSession.usernamePlaceholder')).toBeNull()
  })

  it('asks for a username when the server requires one, and sends it trimmed', async () => {
    authState.usernameRequired = true
    render(<LoginForm />)

    expect(screen.getByText('authSession.loginDescWithUsername')).toBeInTheDocument()
    const username = screen.getByPlaceholderText('authSession.usernamePlaceholder')
    expect(username).toHaveAttribute('autocomplete', 'username')
    expect(screen.getByPlaceholderText('auth.passwordPlaceholder')).toHaveAttribute(
      'autocomplete',
      'current-password'
    )

    // The password alone is not enough to submit.
    fireEvent.change(screen.getByPlaceholderText('auth.passwordPlaceholder'), {
      target: { value: 'secret' },
    })
    expect(screen.getByRole('button', { name: 'auth.signIn' })).toBeDisabled()

    fireEvent.change(username, { target: { value: '  robin ' } })
    fireEvent.click(screen.getByRole('button', { name: 'auth.signIn' }))

    await waitFor(() => expect(login).toHaveBeenCalledWith('secret', 'robin'))
  })

  it('shows the error from the store', () => {
    authState.error = 'Invalid password. Please try again.'

    render(<LoginForm />)

    expect(screen.getByRole('alert')).toHaveTextContent('Invalid password. Please try again.')
  })

  it('shows a translated lockout message with the wait time', () => {
    authState.error = 'Too many failed attempts. Please try again later.'
    authState.retryAfterSeconds = 42

    render(<LoginForm />)

    expect(screen.getByRole('alert')).toHaveTextContent(
      'authSession.tooManyAttempts {"seconds":42}'
    )
  })
})
