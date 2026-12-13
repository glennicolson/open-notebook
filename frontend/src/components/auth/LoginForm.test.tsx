import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'

const login = vi.fn()
const authState = {
  error: null as string | null,
  retryAfterSeconds: null as number | null,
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
  })

  it('submits the typed password', async () => {
    render(<LoginForm />)

    fireEvent.change(screen.getByPlaceholderText('auth.passwordPlaceholder'), {
      target: { value: 'secret' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'auth.signIn' }))

    await waitFor(() => expect(login).toHaveBeenCalledWith('secret'))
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
