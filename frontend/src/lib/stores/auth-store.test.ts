import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('@/lib/config', () => ({
  getApiUrl: vi.fn(async () => 'http://api.test'),
}))

vi.mock('@/lib/api/client', () => ({
  default: { get: vi.fn() },
}))

const createPasskey = vi.hoisted(() => vi.fn())
vi.mock('@/lib/webauthn', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/webauthn')>()),
  createPasskey,
}))

import { PasskeyError } from '@/lib/webauthn'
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
    secondStep: null,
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

    await expect(useAuthStore.getState().login(PASSWORD, 'robin')).resolves.toBe(true)

    const [, init] = fetchMock.mock.calls[0]
    expect(JSON.parse(init.body)).toEqual({ username: 'robin', password: PASSWORD })
    // Neither is kept in the browser: only the session token.
    expect(storedAuth()).not.toContain(PASSWORD)
    expect(storedAuth()).not.toContain('robin')
  })

  it('does not say which of the two was wrong', async () => {
    useAuthStore.setState({ usernameRequired: true })
    fetchMock.mockResolvedValue(jsonResponse(401, { detail: 'Invalid username or password' }))

    await expect(useAuthStore.getState().login('nope', 'robin')).resolves.toBe(false)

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

describe('auth store: creating and changing the login', () => {
  it('creates the login with the setup code and signs in with the new session', async () => {
    useAuthStore.setState({ authRequired: false, token: 'not-required', isAuthenticated: true })
    fetchMock.mockResolvedValue(jsonResponse(200, { token: SESSION_TOKEN }))

    const result = await useAuthStore.getState().setupLogin('morgan', PASSWORD, 'the-code')

    expect(result).toEqual({ ok: true })
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://api.test/api/auth/setup')
    expect(init.method).toBe('POST')
    // The placeholder token of a server without a login is not a credential.
    expect(init.headers).not.toHaveProperty('Authorization')
    expect(JSON.parse(init.body)).toEqual({
      username: 'morgan',
      password: PASSWORD,
      setup_code: 'the-code',
    })
    const state = useAuthStore.getState()
    expect(state.token).toBe(SESSION_TOKEN)
    expect(state.authRequired).toBe(true)
    expect(state.usernameRequired).toBe(true)
    expect(storedAuth()).not.toContain(PASSWORD)
    expect(storedAuth()).not.toContain('morgan')
    expect(storedAuth()).not.toContain('the-code')
  })

  it('reports a wrong setup code without touching the session', async () => {
    useAuthStore.setState({ authRequired: false, token: 'not-required', isAuthenticated: true })
    fetchMock.mockResolvedValue(jsonResponse(401, { detail: 'The setup code is not correct.' }))

    const result = await useAuthStore.getState().setupLogin('morgan', PASSWORD, 'guess')

    expect(result).toEqual({ ok: false, status: 401, detail: 'The setup code is not correct.' })
    expect(useAuthStore.getState().token).toBe('not-required')
    expect(useAuthStore.getState().isAuthenticated).toBe(true)
  })

  it('changes the login with the current session and keeps the new one', async () => {
    useAuthStore.setState({ token: SESSION_TOKEN, isAuthenticated: true })
    fetchMock.mockResolvedValue(jsonResponse(200, { token: 'ons_replacement' }))

    const result = await useAuthStore
      .getState()
      .changeLogin(PASSWORD, { newPassword: 'another fine passphrase' })

    expect(result).toEqual({ ok: true })
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://api.test/api/auth/account')
    expect(init.method).toBe('PUT')
    expect(init.headers.Authorization).toBe(`Bearer ${SESSION_TOKEN}`)
    expect(JSON.parse(init.body)).toEqual({
      current_password: PASSWORD,
      new_password: 'another fine passphrase',
    })
    expect(useAuthStore.getState().token).toBe('ons_replacement')
    expect(storedAuth()).not.toContain('passphrase')
  })

  it('stays signed in when the current password is wrong, and passes the wait on', async () => {
    useAuthStore.setState({ token: SESSION_TOKEN, isAuthenticated: true })
    fetchMock.mockResolvedValueOnce(jsonResponse(401, { detail: 'nope' }))
    fetchMock.mockResolvedValueOnce(jsonResponse(429, { detail: 'slow down' }, { 'Retry-After': '45' }))
    fetchMock.mockRejectedValueOnce(new TypeError('Failed to fetch'))

    const change = () => useAuthStore.getState().changeLogin('wrong', { newUsername: 'riley' })

    expect(await change()).toMatchObject({ ok: false, status: 401 })
    expect(await change()).toMatchObject({ ok: false, status: 429, retryAfterSeconds: 45 })
    expect(await change()).toEqual({ ok: false, status: 0 })
    expect(useAuthStore.getState().token).toBe(SESSION_TOKEN)
    expect(useAuthStore.getState().isAuthenticated).toBe(true)
  })
})

describe('auth store: the passkey step of signing in', () => {
  const STEP = {
    token: 'onc_second_step',
    expires_in: 300,
    passkey_options: { challenge: 'BAUG', rpId: 'notebook.example.com' },
    passkey_origins: ['https://notebook.example.com'],
  }

  async function passwordAccepted() {
    fetchMock.mockResolvedValueOnce(
      jsonResponse(200, { token: null, token_type: 'bearer', second_step: STEP })
    )
    return useAuthStore.getState().login(PASSWORD, 'morgan')
  }

  it('is not signed in after the password alone', async () => {
    const before = Date.now()
    expect(await passwordAccepted()).toBe(false)

    const state = useAuthStore.getState()
    expect(state.isAuthenticated).toBe(false)
    expect(state.token).toBeNull()
    expect(state.error).toBeNull()
    expect(state.secondStep?.token).toBe('onc_second_step')
    expect(state.secondStep?.passkeyOptions).toEqual(STEP.passkey_options)
    expect(state.secondStep?.passkeyOrigins).toEqual(['https://notebook.example.com'])
    expect(state.secondStep?.expiresAt).toBeGreaterThanOrEqual(before + 300_000)
    // Nothing of the half-finished sign-in is kept in the browser.
    expect(storedAuth()).not.toContain('onc_second_step')
  })

  it('signs in with the answer of the passkey', async () => {
    await passwordAccepted()
    fetchMock.mockResolvedValueOnce(jsonResponse(200, { token: SESSION_TOKEN }))

    const result = await useAuthStore.getState().finishWithPasskey({ id: 'CgsM' })

    expect(result).toEqual({ ok: true })
    const [url, init] = fetchMock.mock.calls[1]
    expect(url).toBe('http://api.test/api/auth/login/passkey')
    expect(JSON.parse(init.body)).toEqual({
      second_step_token: 'onc_second_step',
      credential: { id: 'CgsM' },
    })
    const state = useAuthStore.getState()
    expect(state.token).toBe(SESSION_TOKEN)
    expect(state.isAuthenticated).toBe(true)
    expect(state.secondStep).toBeNull()
  })

  it('signs in with a recovery code, and keeps the step open after a typo', async () => {
    await passwordAccepted()
    fetchMock.mockResolvedValueOnce(jsonResponse(401, { detail: 'The recovery code is not correct.' }))

    const typo = await useAuthStore.getState().finishWithRecoveryCode('aaaa-bbbb-cccc-dddd')
    expect(typo.ok).toBe(false)
    expect(typo.status).toBe(401)
    expect(useAuthStore.getState().secondStep).not.toBeNull()

    fetchMock.mockResolvedValueOnce(jsonResponse(200, { token: SESSION_TOKEN }))
    const result = await useAuthStore.getState().finishWithRecoveryCode('abcd-efgh-jkmn-pqrs')
    expect(result).toEqual({ ok: true })
    expect(JSON.parse(fetchMock.mock.calls[2][1].body)).toEqual({
      second_step_token: 'onc_second_step',
      code: 'abcd-efgh-jkmn-pqrs',
    })
    expect(useAuthStore.getState().token).toBe(SESSION_TOKEN)
  })

  it('passes the lockout on', async () => {
    await passwordAccepted()
    fetchMock.mockResolvedValueOnce(jsonResponse(429, { detail: 'slow down' }, { 'Retry-After': '30' }))
    const result = await useAuthStore.getState().finishWithRecoveryCode('nope')
    expect(result).toMatchObject({ ok: false, status: 429, retryAfterSeconds: 30 })
  })

  it('goes back to the password form', async () => {
    await passwordAccepted()
    useAuthStore.getState().cancelSecondStep('too slow')
    expect(useAuthStore.getState().secondStep).toBeNull()
    expect(useAuthStore.getState().error).toBe('too slow')
  })

  it('does nothing without a step to finish', async () => {
    expect(await useAuthStore.getState().finishWithPasskey({})).toEqual({ ok: false, status: 401 })
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('a new attempt forgets the previous step', async () => {
    await passwordAccepted()
    fetchMock.mockResolvedValueOnce(jsonResponse(401, { detail: 'no' }))
    await useAuthStore.getState().login('wrong')
    expect(useAuthStore.getState().secondStep).toBeNull()
  })
})

describe('auth store: managing passkeys', () => {
  beforeEach(() => {
    createPasskey.mockReset()
    useAuthStore.setState({ token: 'ons_old_session', isAuthenticated: true })
  })

  it('registers the first passkey and adopts the new session', async () => {
    fetchMock
      .mockResolvedValueOnce(
        jsonResponse(200, { registration_token: 'onc_reg', options: { challenge: 'BAUG' } })
      )
      .mockResolvedValueOnce(
        jsonResponse(200, {
          passkey: { id: 'p1', name: 'Laptop', origin: 'https://notebook.example.com' },
          recovery_codes: ['abcd-efgh-jkmn-pqrs'],
          session: { token: SESSION_TOKEN },
        })
      )
    createPasskey.mockResolvedValue({ id: 'CgsM' })

    const result = await useAuthStore.getState().addPasskey(PASSWORD, 'Laptop')

    expect(result).toEqual({ ok: true, recoveryCodes: ['abcd-efgh-jkmn-pqrs'] })
    const [optionsUrl, optionsInit] = fetchMock.mock.calls[0]
    expect(optionsUrl).toBe('http://api.test/api/auth/passkeys/options')
    expect(optionsInit.headers.Authorization).toBe('Bearer ons_old_session')
    expect(JSON.parse(optionsInit.body)).toEqual({ current_password: PASSWORD })
    expect(createPasskey).toHaveBeenCalledWith({ challenge: 'BAUG' })
    const [addUrl, addInit] = fetchMock.mock.calls[1]
    expect(addUrl).toBe('http://api.test/api/auth/passkeys')
    // The password proved who is asking once; it is not sent again.
    expect(JSON.parse(addInit.body)).toEqual({
      registration_token: 'onc_reg',
      credential: { id: 'CgsM' },
      name: 'Laptop',
    })
    expect(useAuthStore.getState().token).toBe(SESSION_TOKEN)
    expect(storedAuth()).not.toContain(PASSWORD)
    expect(storedAuth()).not.toContain('abcd-efgh')
  })

  it('keeps the session when another passkey is added', async () => {
    fetchMock
      .mockResolvedValueOnce(jsonResponse(200, { registration_token: 'onc_reg', options: {} }))
      .mockResolvedValueOnce(
        jsonResponse(200, { passkey: { id: 'p2' }, recovery_codes: null, session: null })
      )
    createPasskey.mockResolvedValue({ id: 'x' })

    const result = await useAuthStore.getState().addPasskey(PASSWORD, 'Phone')

    expect(result).toEqual({ ok: true, recoveryCodes: undefined })
    expect(useAuthStore.getState().token).toBe('ons_old_session')
  })

  it('stops at a wrong password, before the browser is asked', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(401, { detail: 'no' }))
    const result = await useAuthStore.getState().addPasskey('wrong', 'Laptop')
    expect(result).toMatchObject({ ok: false, status: 401 })
    expect(createPasskey).not.toHaveBeenCalled()
    expect(useAuthStore.getState().token).toBe('ons_old_session')
  })

  it('reports a closed prompt without calling the server again', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(200, { registration_token: 'onc_reg', options: {} }))
    createPasskey.mockRejectedValue(new PasskeyError('cancelled'))
    const result = await useAuthStore.getState().addPasskey(PASSWORD, 'Laptop')
    expect(result).toEqual({ ok: false, passkeyError: 'cancelled' })
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('removes a passkey and adopts the new session', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(200, { token: SESSION_TOKEN }))
    const result = await useAuthStore.getState().removePasskey('p/1', PASSWORD)
    expect(result).toEqual({ ok: true })
    expect(fetchMock.mock.calls[0][0]).toBe('http://api.test/api/auth/passkeys/p%2F1/remove')
    expect(useAuthStore.getState().token).toBe(SESSION_TOKEN)
  })

  it('returns new recovery codes without storing them', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(200, { recovery_codes: ['wxyz-wxyz-wxyz-wxyz'] }))
    const result = await useAuthStore.getState().newRecoveryCodes(PASSWORD)
    expect(result).toEqual({ ok: true, recoveryCodes: ['wxyz-wxyz-wxyz-wxyz'] })
    expect(fetchMock.mock.calls[0][0]).toBe('http://api.test/api/auth/recovery-codes')
    expect(storedAuth()).not.toContain('wxyz')
  })
})

describe('auth store: sign out everywhere', () => {
  it('ends every session on the server, then signs out here', async () => {
    useAuthStore.setState({ isAuthenticated: true, token: SESSION_TOKEN })
    fetchMock.mockResolvedValue(jsonResponse(200, { revoked: 3 }))

    expect(await useAuthStore.getState().signOutEverywhere()).toBe(true)

    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://api.test/api/auth/sessions/revoke-all')
    expect(init.method).toBe('POST')
    expect(init.headers).toEqual({ Authorization: `Bearer ${SESSION_TOKEN}` })
    expect(useAuthStore.getState().isAuthenticated).toBe(false)
    expect(useAuthStore.getState().token).toBeNull()
  })

  it('stays signed in when the server refuses', async () => {
    useAuthStore.setState({ isAuthenticated: true, token: SESSION_TOKEN })
    fetchMock.mockResolvedValue(jsonResponse(503, { detail: 'Session store unavailable' }))

    expect(await useAuthStore.getState().signOutEverywhere()).toBe(false)
    expect(useAuthStore.getState().token).toBe(SESSION_TOKEN)
  })
})

describe('auth store: accounts', () => {
  const STEP = { token: 'onc_second_step', expires_in: 300, passkey_options: null, totp: true }

  it('finishes the second step with an authenticator code', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(200, { token: null, second_step: STEP }))
    await useAuthStore.getState().login(PASSWORD, 'morgan')
    expect(useAuthStore.getState().secondStep?.totp).toBe(true)

    fetchMock.mockResolvedValueOnce(jsonResponse(401, { detail: 'That code is not right.' }))
    expect((await useAuthStore.getState().finishWithTotp('000000')).ok).toBe(false)
    expect(useAuthStore.getState().secondStep).not.toBeNull()

    fetchMock.mockResolvedValueOnce(jsonResponse(200, { token: SESSION_TOKEN }))
    expect(await useAuthStore.getState().finishWithTotp('123456')).toEqual({ ok: true })
    const [url, init] = fetchMock.mock.calls[2]
    expect(url).toBe('http://api.test/api/auth/login/totp')
    expect(JSON.parse(init.body)).toEqual({ second_step_token: 'onc_second_step', code: '123456' })
    expect(useAuthStore.getState().token).toBe(SESSION_TOKEN)
    expect(useAuthStore.getState().secondStep).toBeNull()
  })

  it('needs a step to finish with a code', async () => {
    expect((await useAuthStore.getState().finishWithTotp('123456')).ok).toBe(false)
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('sets up an account with its setup code and signs in', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(200, { token: SESSION_TOKEN }))

    const result = await useAuthStore.getState().setupAccount('robin', 'TEST-SETUP-CODE', PASSWORD)

    expect(result).toEqual({ ok: true, outcome: 'signed-in' })
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://api.test/api/auth/setup-account')
    expect(JSON.parse(init.body)).toEqual({ username: 'robin', setup_code: 'TEST-SETUP-CODE', password: PASSWORD })
    expect(useAuthStore.getState().isAuthenticated).toBe(true)
    expect(storedAuth()).not.toContain(PASSWORD)
  })

  it('reports a wrong setup code', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(401, { detail: 'No.' }))
    const result = await useAuthStore.getState().setupAccount('robin', 'WRONG', PASSWORD)
    expect(result.ok).toBe(false)
    expect(result.status).toBe(401)
    expect(useAuthStore.getState().token).toBeNull()
  })

  it('finishes single sign-on, possibly with a second step', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(200, { token: null, second_step: STEP }))
    const result = await useAuthStore.getState().finishOidc('the-code', 'the-state')
    expect(result).toEqual({ ok: true, outcome: 'second-step' })
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ code: 'the-code', state: 'the-state' })
    expect(fetchMock.mock.calls[0][0]).toBe('http://api.test/api/auth/oidc/callback')
    expect(useAuthStore.getState().token).toBeNull()
  })

  it('starts, enables and removes the authenticator app', async () => {
    useAuthStore.setState({ token: 'ons_old', isAuthenticated: true })
    fetchMock.mockResolvedValueOnce(
      jsonResponse(200, { setup_token: 'st', secret: 'S', otpauth_uri: 'otpauth://x', qr_svg: '<svg/>' })
    )
    const started = await useAuthStore.getState().startTotp(PASSWORD)
    expect(started.ok).toBe(true)
    expect(started.setup?.setup_token).toBe('st')
    expect(fetchMock.mock.calls[0][1].headers.Authorization).toBe('Bearer ons_old')

    fetchMock.mockResolvedValueOnce(
      jsonResponse(200, { recovery_codes: ['aaaa-bbbb'], session: { token: 'ons_new' } })
    )
    expect(await useAuthStore.getState().enableTotp('st', '123456')).toEqual({
      ok: true,
      recoveryCodes: ['aaaa-bbbb'],
    })
    expect(useAuthStore.getState().token).toBe('ons_new')
    expect(storedAuth()).not.toContain('aaaa-bbbb')

    fetchMock.mockResolvedValueOnce(jsonResponse(200, { token: 'ons_newer' }))
    expect((await useAuthStore.getState().disableTotp(PASSWORD)).ok).toBe(true)
    expect(useAuthStore.getState().token).toBe('ons_newer')
  })

  it('treats a setup answer without a QR code as a failure', async () => {
    useAuthStore.setState({ token: 'ons_old', isAuthenticated: true })
    fetchMock.mockResolvedValueOnce(jsonResponse(200, { secret: 'S' }))
    expect((await useAuthStore.getState().startTotp(PASSWORD)).ok).toBe(false)
  })
})
