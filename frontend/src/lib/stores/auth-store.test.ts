import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('@/lib/config', () => ({
  getApiUrl: vi.fn(async () => 'http://api.test'),
}))

vi.mock('@/lib/api/client', () => ({
  default: { get: vi.fn() },
}))

import { useAuthStore } from './auth-store'

const PASSWORD = 'correct horse battery staple'
const SESSION_TOKEN = 'ons_abcdefghijklmnopqrstuvwxyz'

const fetchMock = vi.fn()

function jsonResponse(status: number, body: unknown, headers: Record<string, string> = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  })
}

function storedAuth(): string {
  return window.localStorage.getItem('auth-storage') ?? ''
}

beforeEach(() => {
  window.localStorage.clear()
  fetchMock.mockReset()
  vi.stubGlobal('fetch', fetchMock)
  useAuthStore.setState({
    isAuthenticated: false,
    token: null,
    isLoading: false,
    error: null,
    retryAfterSeconds: null,
    lastAuthCheck: null,
    isCheckingAuth: false,
    authRequired: true,
    usernameRequired: false,
  })
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('auth store: login', () => {
  it('exchanges the password for a session token and stores only the token', async () => {
    fetchMock.mockResolvedValue(
      jsonResponse(200, { token: SESSION_TOKEN, token_type: 'bearer', expires_in: 604800 })
    )

    await expect(useAuthStore.getState().login(PASSWORD)).resolves.toBe(true)

    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://api.test/api/auth/login')
    expect(init.method).toBe('POST')
    expect(JSON.parse(init.body)).toEqual({ password: PASSWORD })
    // The password travels in the body, never as a bearer token.
    expect(init.headers.Authorization).toBeUndefined()

    expect(useAuthStore.getState().token).toBe(SESSION_TOKEN)
    expect(useAuthStore.getState().isAuthenticated).toBe(true)
    expect(storedAuth()).toContain(SESSION_TOKEN)
    expect(storedAuth()).not.toContain(PASSWORD)
  })

  it('reports a wrong password without storing anything', async () => {
    fetchMock.mockResolvedValue(jsonResponse(401, { detail: 'Invalid password' }))

    await expect(useAuthStore.getState().login('nope')).resolves.toBe(false)

    const state = useAuthStore.getState()
    expect(state.isAuthenticated).toBe(false)
    expect(state.token).toBeNull()
    expect(state.error).toBe('Invalid password. Please try again.')
    expect(state.retryAfterSeconds).toBeNull()
    expect(storedAuth()).not.toContain('nope')
  })

  it('sends the username with the password when one is given', async () => {
    useAuthStore.setState({ usernameRequired: true })
    fetchMock.mockResolvedValue(
      jsonResponse(200, { token: SESSION_TOKEN, token_type: 'bearer', expires_in: 604800 })
    )

    await expect(useAuthStore.getState().login(PASSWORD, 'glen')).resolves.toBe(true)

    const [, init] = fetchMock.mock.calls[0]
    expect(JSON.parse(init.body)).toEqual({ username: 'glen', password: PASSWORD })
    // Neither is kept in the browser: only the session token.
    expect(storedAuth()).not.toContain(PASSWORD)
    expect(storedAuth()).not.toContain('glen')
  })

  it('does not say which of the two was wrong', async () => {
    useAuthStore.setState({ usernameRequired: true })
    fetchMock.mockResolvedValue(jsonResponse(401, { detail: 'Invalid username or password' }))

    await expect(useAuthStore.getState().login('nope', 'glen')).resolves.toBe(false)

    expect(useAuthStore.getState().error).toBe('Invalid username or password. Please try again.')
  })

  it('exposes the lockout time on 429', async () => {
    fetchMock.mockResolvedValue(
      jsonResponse(429, { detail: 'Too many failed attempts.' }, { 'Retry-After': '42' })
    )

    await expect(useAuthStore.getState().login(PASSWORD)).resolves.toBe(false)

    expect(useAuthStore.getState().retryAfterSeconds).toBe(42)
    expect(useAuthStore.getState().error).toBeTruthy()
  })

  it('falls back to a default wait when 429 carries no Retry-After', async () => {
    fetchMock.mockResolvedValue(jsonResponse(429, { detail: 'Too many failed attempts.' }))

    await useAuthStore.getState().login(PASSWORD)

    expect(useAuthStore.getState().retryAfterSeconds).toBe(30)
  })

  it('clears a previous lockout when the next attempt starts', async () => {
    useAuthStore.setState({ retryAfterSeconds: 42, error: 'locked' })
    fetchMock.mockResolvedValue(jsonResponse(200, { token: SESSION_TOKEN }))

    await useAuthStore.getState().login(PASSWORD)

    expect(useAuthStore.getState().retryAfterSeconds).toBeNull()
    expect(useAuthStore.getState().error).toBeNull()
  })

  it('treats a success response without a token as a failure', async () => {
    fetchMock.mockResolvedValue(jsonResponse(200, {}))

    await expect(useAuthStore.getState().login(PASSWORD)).resolves.toBe(false)

    expect(useAuthStore.getState().isAuthenticated).toBe(false)
    expect(useAuthStore.getState().token).toBeNull()
  })

  it('reports a network failure', async () => {
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {})
    fetchMock.mockRejectedValue(new TypeError('Failed to fetch'))

    await expect(useAuthStore.getState().login(PASSWORD)).resolves.toBe(false)

    expect(useAuthStore.getState().error).toContain('Unable to connect to server')
    consoleError.mockRestore()
  })
})

describe('auth store: logout', () => {
  it('clears local state at once and revokes the session on the server', async () => {
    useAuthStore.setState({ token: SESSION_TOKEN, isAuthenticated: true })
    fetchMock.mockResolvedValue(jsonResponse(200, { revoked: true }))

    useAuthStore.getState().logout()

    expect(useAuthStore.getState().token).toBeNull()
    expect(useAuthStore.getState().isAuthenticated).toBe(false)
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1))
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://api.test/api/auth/logout')
    expect(init.method).toBe('POST')
    expect(init.headers.Authorization).toBe(`Bearer ${SESSION_TOKEN}`)
  })

  it('still signs out locally when the revoke request fails', async () => {
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {})
    useAuthStore.setState({ token: SESSION_TOKEN, isAuthenticated: true })
    fetchMock.mockRejectedValue(new TypeError('Failed to fetch'))

    useAuthStore.getState().logout()

    await vi.waitFor(() => expect(consoleError).toHaveBeenCalled())
    expect(useAuthStore.getState().token).toBeNull()
    consoleError.mockRestore()
  })

  it('sends nothing when the server has no password', async () => {
    useAuthStore.setState({ token: 'not-required', isAuthenticated: true, authRequired: false })

    useAuthStore.getState().logout()
    await Promise.resolve()

    expect(fetchMock).not.toHaveBeenCalled()
  })
})

describe('auth store: stored password from older versions', () => {
  it('drops a version-0 entry, which held the password as the token', async () => {
    window.localStorage.setItem(
      'auth-storage',
      JSON.stringify({ state: { token: PASSWORD, isAuthenticated: true }, version: 0 })
    )

    await useAuthStore.persist.rehydrate()

    expect(useAuthStore.getState().token).toBeNull()
    expect(useAuthStore.getState().isAuthenticated).toBe(false)
    expect(storedAuth()).not.toContain(PASSWORD)
  })

  it('keeps a current entry', async () => {
    window.localStorage.setItem(
      'auth-storage',
      JSON.stringify({ state: { token: SESSION_TOKEN, isAuthenticated: true }, version: 1 })
    )

    await useAuthStore.persist.rehydrate()

    expect(useAuthStore.getState().token).toBe(SESSION_TOKEN)
    expect(useAuthStore.getState().isAuthenticated).toBe(true)
  })
})
