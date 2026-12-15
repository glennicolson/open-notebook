import axios from 'axios'
import { create } from 'zustand'
import { persist } from 'zustand/middleware'
import apiClient from '@/lib/api/client'
import { getApiUrl } from '@/lib/config'
import { createPasskey, PasskeyError, PasskeyErrorKind } from '@/lib/webauthn'

// Placeholder stored while the server has no password set.
const AUTH_NOT_REQUIRED_TOKEN = 'not-required'

// Version of the persisted `auth-storage` entry (see `migrate` below).
const AUTH_STORAGE_VERSION = 1

/** Outcome of creating or changing the login (POST /auth/setup, PUT /auth/account). */
export interface LoginChangeResult {
  ok: boolean
  /** HTTP status of a refusal; 0 when the server could not be reached. */
  status?: number
  /** The server's own explanation, when it gave one. */
  detail?: string
  retryAfterSeconds?: number
}

/**
 * The step between a right password and a session, for a login with passkeys
 * (POST /auth/login answered with `second_step`). Lives in memory only.
 */
export interface SecondStep {
  token: string
  /** When the token stops working (ms since epoch). */
  expiresAt: number
  /** What to hand to the browser; null when no passkey belongs to this address. */
  passkeyOptions: Record<string, unknown> | null
  /** The addresses the login's passkeys work at. */
  passkeyOrigins: string[]
  /** The account also takes a code from an authenticator app. */
  totp?: boolean
}

/** What a sign-in answered: a session, or one more step first. */
export type SignInOutcome = 'signed-in' | 'second-step' | 'failed'

/** The answer of POST /auth/login, /auth/setup-account and /auth/oidc/callback. */
interface LoginStartData {
  token?: unknown
  second_step?: {
    token?: unknown
    expires_in?: unknown
    passkey_options?: Record<string, unknown> | null
    passkey_origins?: unknown
    totp?: unknown
  } | null
}

/** The second step announced by a sign-in answer, if there is one. */
export function secondStepFrom(data: LoginStartData | undefined): SecondStep | null {
  const step = data?.second_step
  if (!step || typeof step.token !== 'string' || !step.token) return null
  const seconds = Number(step.expires_in)
  return {
    token: step.token,
    expiresAt: Date.now() + (Number.isFinite(seconds) && seconds > 0 ? seconds : 300) * 1000,
    passkeyOptions: step.passkey_options ?? null,
    passkeyOrigins: Array.isArray(step.passkey_origins)
      ? step.passkey_origins.filter((o): o is string => typeof o === 'string')
      : [],
    totp: step.totp === true,
  }
}

/** The answer of POST /auth/totp/setup: shown once, while the app is added. */
export interface TotpSetup {
  setup_token: string
  secret: string
  otpauth_uri: string
  qr_svg: string
}

export interface PasskeyChangeResult extends LoginChangeResult {
  /** Shown once: after the first passkey, or when new codes were asked for. */
  recoveryCodes?: string[]
  /** The browser's side failed (prompt closed, already registered, …). */
  passkeyError?: PasskeyErrorKind
}

interface AuthState {
  isAuthenticated: boolean
  token: string | null
  isLoading: boolean
  error: string | null
  /** Seconds to wait after too many failed sign-ins (HTTP 429); null otherwise. */
  retryAfterSeconds: number | null
  lastAuthCheck: number | null
  isCheckingAuth: boolean
  hasHydrated: boolean
  authRequired: boolean | null
  /** The server also asks for a username (OPEN_NOTEBOOK_USERNAME is set). */
  usernameRequired: boolean
  /** Single sign-on is offered on the sign-in page. */
  ssoAvailable: boolean
  /** The provider's name for its button, when the admin gave one. */
  ssoName: string | null
  /** Set while the password was accepted and the passkey is still owed. */
  secondStep: SecondStep | null
  setHasHydrated: (state: boolean) => void
  checkAuthRequired: () => Promise<boolean>
  login: (password: string, username?: string) => Promise<boolean>
  /** Creates the login (stored as a hash on the server) and signs in with it. */
  setupLogin: (username: string, password: string, setupCode: string) => Promise<LoginChangeResult>
  /** Changes the username or password; this browser gets a new session. */
  changeLogin: (
    currentPassword: string,
    changes: { newUsername?: string; newPassword?: string }
  ) => Promise<LoginChangeResult>
  /** Finishes signing in with the passkey's answer (see `getPasskey`). */
  finishWithPasskey: (credential: Record<string, unknown>) => Promise<LoginChangeResult>
  /** Finishes signing in with a one-time recovery code. */
  finishWithRecoveryCode: (code: string) => Promise<LoginChangeResult>
  /** Finishes signing in with a code from the authenticator app. */
  finishWithTotp: (code: string) => Promise<LoginChangeResult>
  /** Chooses the password of an account an admin created, with its setup code. */
  setupAccount: (
    username: string,
    setupCode: string,
    password: string
  ) => Promise<LoginChangeResult & { outcome?: SignInOutcome }>
  /** Exchanges the provider's answer for a session (single sign-on). */
  finishOidc: (code: string, state: string) => Promise<LoginChangeResult & { outcome?: SignInOutcome }>
  /** Starts adding an authenticator app; needs the current password. */
  startTotp: (currentPassword: string) => Promise<LoginChangeResult & { setup?: TotpSetup }>
  /** Confirms the app with its first code; may answer recovery codes once. */
  enableTotp: (setupToken: string, code: string) => Promise<PasskeyChangeResult>
  /** Removes the authenticator app; this browser gets a new session. */
  disableTotp: (currentPassword: string) => Promise<LoginChangeResult>
  /** Back to the password form. */
  cancelSecondStep: (error?: string | null) => void
  /** Registers a passkey on this device for the address the page is open at. */
  addPasskey: (currentPassword: string, name: string) => Promise<PasskeyChangeResult>
  /** Removes a passkey; every device is signed out, this one gets a new session. */
  removePasskey: (id: string, currentPassword: string) => Promise<LoginChangeResult>
  /** Replaces the recovery codes; the old ones stop working. */
  newRecoveryCodes: (currentPassword: string) => Promise<PasskeyChangeResult>
  logout: () => void
  /** Ends every session, this one included. Returns whether the server did. */
  signOutEverywhere: () => Promise<boolean>
  checkAuth: () => Promise<boolean>
}

// Raw fetch, like login(): these requests carry a password, a refusal must be
// shown in the form (the axios interceptor would sign the user out on 401),
// and nothing typed here is ever stored.
async function sendSecret<T extends object>(
  method: 'POST' | 'PUT',
  path: string,
  body: Record<string, unknown>,
  token?: string | null
): Promise<LoginChangeResult & { data?: T }> {
  try {
    const apiUrl = await getApiUrl()
    const headers: Record<string, string> = { 'Content-Type': 'application/json' }
    if (token && token !== AUTH_NOT_REQUIRED_TOKEN) {
      headers['Authorization'] = `Bearer ${token}`
    }
    const response = await fetch(`${apiUrl}${path}`, {
      method,
      headers,
      body: JSON.stringify(body),
    })
    const data: { detail?: unknown } = await response.json().catch(() => ({}))
    if (response.ok) {
      return { ok: true, data: data as T }
    }
    const result: LoginChangeResult = {
      ok: false,
      status: response.status,
      detail: typeof data.detail === 'string' ? data.detail : undefined,
    }
    if (response.status === 429) {
      const retryAfter = Number(response.headers.get('Retry-After'))
      result.retryAfterSeconds =
        Number.isFinite(retryAfter) && retryAfter > 0 ? Math.ceil(retryAfter) : 30
    }
    return result
  } catch (error) {
    console.error('Network error while saving the login:', error)
    return { ok: false, status: 0 }
  }
}

/** `sendSecret` for the requests that are answered with a session token. */
async function sendCredentials(
  method: 'POST' | 'PUT',
  path: string,
  body: Record<string, unknown>,
  token?: string | null
): Promise<LoginChangeResult & { token?: string }> {
  const { data, ...result } = await sendSecret<{ token?: unknown }>(method, path, body, token)
  if (!result.ok) return result
  if (typeof data?.token === 'string' && data.token) {
    return { ok: true, token: data.token }
  }
  return { ok: false, status: 500 }
}

/**
 * Takes the answer of a sign-in that may need a second step: stores the
 * session, or the step the login form shows next.
 */
function beginSession(
  data: LoginStartData | undefined,
  set: (partial: Partial<AuthState>) => void
): SignInOutcome {
  const secondStep = secondStepFrom(data)
  if (secondStep) {
    set({ secondStep, isAuthenticated: false, token: null, error: null, isLoading: false })
    return 'second-step'
  }
  if (typeof data?.token === 'string' && data.token) {
    set({
      isAuthenticated: true,
      token: data.token,
      authRequired: true,
      secondStep: null,
      lastAuthCheck: Date.now(),
      error: null,
      retryAfterSeconds: null,
    })
    return 'signed-in'
  }
  return 'failed'
}

export const useAuthStore = create<AuthState>()(
  persist(
    (set, get) => ({
      isAuthenticated: false,
      token: null,
      isLoading: false,
      error: null,
      retryAfterSeconds: null,
      lastAuthCheck: null,
      isCheckingAuth: false,
      hasHydrated: false,
      authRequired: null,
      usernameRequired: false,
      ssoAvailable: false,
      ssoName: null,
      secondStep: null,

      setHasHydrated: (state: boolean) => {
        set({ hasHydrated: state })
      },

      checkAuthRequired: async () => {
        try {
          const response = await apiClient.get<{
            auth_enabled?: boolean
            username_required?: boolean
            sso_available?: boolean
            sso_name?: string | null
          }>('/auth/status', {
            headers: { 'Cache-Control': 'no-store' },
          })

          const required = response.data.auth_enabled || false
          set({
            authRequired: required,
            usernameRequired: required && response.data.username_required === true,
            ssoAvailable: required && response.data.sso_available === true,
            ssoName: typeof response.data.sso_name === 'string' && response.data.sso_name ? response.data.sso_name : null,
          })

          // If auth is not required, mark as authenticated
          if (!required) {
            set({ isAuthenticated: true, token: AUTH_NOT_REQUIRED_TOKEN })
          }

          return required
        } catch (error) {
          console.error('Failed to check auth status:', error)

          // If it's a network error, set a more helpful error message
          if (axios.isAxiosError(error) && !error.response) {
            set({
              error: 'Unable to connect to server. Please check if the API is running.',
              authRequired: null  // Don't assume auth is required if we can't connect
            })
          } else {
            // For other errors, default to requiring auth to be safe
            set({ authRequired: true })
          }

          // Re-throw the error so the UI can handle it
          throw error
        }
      },

      login: async (password: string, username?: string) => {
        set({ isLoading: true, error: null, retryAfterSeconds: null, secondStep: null })
        try {
          const apiUrl = await getApiUrl()

          // Deliberately raw fetch (not apiClient): the interceptors must not
          // attach a stored token or hard-redirect on 401. The password is
          // exchanged for a session token here and is never stored.
          const response = await fetch(`${apiUrl}/api/auth/login`, {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json'
            },
            // The username is sent only when the server asks for one.
            body: JSON.stringify(username ? { username, password } : { password })
          })

          if (response.ok) {
            const data: LoginStartData = await response.json()
            const secondStep = secondStepFrom(data)
            if (secondStep) {
              // The password was right, and the login has a second step: no
              // session yet. LoginForm shows the second step from this.
              set({
                secondStep,
                isLoading: false,
                isAuthenticated: false,
                token: null,
                error: null,
              })
              return false
            }
            if (typeof data.token !== 'string' || !data.token) {
              set({
                error: 'Server error. Please try again later.',
                isLoading: false,
                isAuthenticated: false,
                token: null
              })
              return false
            }
            set({
              isAuthenticated: true,
              token: data.token,
              isLoading: false,
              lastAuthCheck: Date.now(),
              error: null
            })
            return true
          } else {
            let errorMessage = 'Authentication failed'
            let retryAfterSeconds: number | null = null
            if (response.status === 401) {
              errorMessage = get().usernameRequired
                ? 'Invalid username or password. Please try again.'
                : 'Invalid password. Please try again.'
            } else if (response.status === 403) {
              errorMessage = 'Access denied. Please check your credentials.'
            } else if (response.status === 429) {
              const retryAfter = Number(response.headers.get('Retry-After'))
              retryAfterSeconds =
                Number.isFinite(retryAfter) && retryAfter > 0 ? Math.ceil(retryAfter) : 30
              // LoginForm shows a translated message from retryAfterSeconds.
              errorMessage = 'Too many failed attempts. Please try again later.'
            } else if (response.status >= 500) {
              errorMessage = 'Server error. Please try again later.'
            } else {
              errorMessage = `Authentication failed (${response.status})`
            }

            set({
              error: errorMessage,
              retryAfterSeconds,
              isLoading: false,
              isAuthenticated: false,
              token: null
            })
            return false
          }
        } catch (error) {
          console.error('Network error during auth:', error)
          let errorMessage = 'Authentication failed'

          if (error instanceof TypeError && error.message.includes('Failed to fetch')) {
            errorMessage = 'Unable to connect to server. Please check if the API is running.'
          } else if (error instanceof Error) {
            errorMessage = `Network error: ${error.message}`
          } else {
            errorMessage = 'An unexpected error occurred during authentication'
          }

          set({
            error: errorMessage,
            isLoading: false,
            isAuthenticated: false,
            token: null
          })
          return false
        }
      },

      setupLogin: async (username, password, setupCode) => {
        const { token, ...result } = await sendCredentials('POST', '/api/auth/setup', {
          username,
          password,
          setup_code: setupCode,
        })
        if (result.ok && token) {
          set({
            isAuthenticated: true,
            token,
            authRequired: true,
            usernameRequired: true,
            lastAuthCheck: Date.now(),
            error: null,
          })
        }
        return result
      },

      changeLogin: async (currentPassword, changes) => {
        const body: Record<string, string> = { current_password: currentPassword }
        if (changes.newUsername) body.new_username = changes.newUsername
        if (changes.newPassword) body.new_password = changes.newPassword
        const { token, ...result } = await sendCredentials(
          'PUT',
          '/api/auth/account',
          body,
          get().token
        )
        if (result.ok && token) {
          // Every session was signed out on the server; this is the new one.
          set({ isAuthenticated: true, token, lastAuthCheck: Date.now(), error: null })
        }
        return result
      },

      finishWithPasskey: async (credential) => {
        const step = get().secondStep
        if (!step) return { ok: false, status: 401 }
        const { token, ...result } = await sendCredentials('POST', '/api/auth/login/passkey', {
          second_step_token: step.token,
          credential,
        })
        if (result.ok && token) {
          set({
            isAuthenticated: true,
            token,
            secondStep: null,
            lastAuthCheck: Date.now(),
            error: null,
            retryAfterSeconds: null,
          })
        }
        return result
      },

      finishWithRecoveryCode: async (code) => {
        const step = get().secondStep
        if (!step) return { ok: false, status: 401 }
        const { token, ...result } = await sendCredentials('POST', '/api/auth/login/recovery', {
          second_step_token: step.token,
          code,
        })
        if (result.ok && token) {
          set({
            isAuthenticated: true,
            token,
            secondStep: null,
            lastAuthCheck: Date.now(),
            error: null,
            retryAfterSeconds: null,
          })
        }
        return result
      },

      finishWithTotp: async (code) => {
        const step = get().secondStep
        if (!step) return { ok: false, status: 401 }
        const { token, ...result } = await sendCredentials('POST', '/api/auth/login/totp', {
          second_step_token: step.token,
          code,
        })
        if (result.ok && token) {
          set({
            isAuthenticated: true,
            token,
            secondStep: null,
            lastAuthCheck: Date.now(),
            error: null,
            retryAfterSeconds: null,
          })
        }
        return result
      },

      setupAccount: async (username, setupCode, password) => {
        const { data, ...result } = await sendSecret<LoginStartData>('POST', '/api/auth/setup-account', {
          username,
          setup_code: setupCode,
          password,
        })
        if (!result.ok) return result
        return { ok: true, outcome: beginSession(data, set) }
      },

      finishOidc: async (code, state) => {
        const { data, ...result } = await sendSecret<LoginStartData>('POST', '/api/auth/oidc/callback', {
          code,
          state,
        })
        if (!result.ok) return result
        return { ok: true, outcome: beginSession(data, set) }
      },

      startTotp: async (currentPassword) => {
        const { data, ...result } = await sendSecret<TotpSetup>(
          'POST',
          '/api/auth/totp/setup',
          { current_password: currentPassword },
          get().token
        )
        if (!result.ok) return result
        if (!data?.setup_token || typeof data.qr_svg !== 'string') return { ok: false, status: 500 }
        return { ok: true, setup: data }
      },

      enableTotp: async (setupToken, code) => {
        const { data, ...result } = await sendSecret<{
          recovery_codes?: string[] | null
          session?: { token?: string } | null
        }>('POST', '/api/auth/totp/enable', { setup_token: setupToken, code }, get().token)
        if (!result.ok) return result
        // Like the first passkey: sessions opened with the password alone end,
        // and the answer carries this browser's new one.
        if (data?.session?.token) {
          set({ isAuthenticated: true, token: data.session.token, lastAuthCheck: Date.now() })
        }
        return { ok: true, recoveryCodes: data?.recovery_codes ?? undefined }
      },

      disableTotp: async (currentPassword) => {
        const { token, ...result } = await sendCredentials(
          'POST',
          '/api/auth/totp/disable',
          { current_password: currentPassword },
          get().token
        )
        if (result.ok && token) {
          set({ isAuthenticated: true, token, lastAuthCheck: Date.now(), error: null })
        }
        return result
      },

      cancelSecondStep: (error = null) => {
        set({ secondStep: null, error, retryAfterSeconds: null, isLoading: false })
      },

      addPasskey: async (currentPassword, name) => {
        const started = await sendSecret<{
          registration_token?: string
          options?: Record<string, unknown>
        }>('POST', '/api/auth/passkeys/options', { current_password: currentPassword }, get().token)
        if (!started.ok) return started
        if (!started.data?.registration_token || !started.data.options) {
          return { ok: false, status: 500 }
        }

        let credential: Record<string, unknown>
        try {
          credential = await createPasskey(started.data.options)
        } catch (error) {
          const kind = error instanceof PasskeyError ? error.kind : 'failed'
          return { ok: false, passkeyError: kind }
        }

        const { data, ...result } = await sendSecret<{
          recovery_codes?: string[] | null
          session?: { token?: string } | null
        }>(
          'POST',
          '/api/auth/passkeys',
          { registration_token: started.data.registration_token, credential, name },
          get().token
        )
        if (!result.ok) return result
        // The first passkey ends every session opened with the password alone,
        // this one included: the answer carries its replacement.
        if (data?.session?.token) {
          set({ isAuthenticated: true, token: data.session.token, lastAuthCheck: Date.now() })
        }
        return { ok: true, recoveryCodes: data?.recovery_codes ?? undefined }
      },

      removePasskey: async (id, currentPassword) => {
        const { token, ...result } = await sendCredentials(
          'POST',
          `/api/auth/passkeys/${encodeURIComponent(id)}/remove`,
          { current_password: currentPassword },
          get().token
        )
        if (result.ok && token) {
          set({ isAuthenticated: true, token, lastAuthCheck: Date.now(), error: null })
        }
        return result
      },

      newRecoveryCodes: async (currentPassword) => {
        const { data, ...result } = await sendSecret<{ recovery_codes?: string[] }>(
          'POST',
          '/api/auth/recovery-codes',
          { current_password: currentPassword },
          get().token
        )
        if (!result.ok) return result
        if (!Array.isArray(data?.recovery_codes)) return { ok: false, status: 500 }
        return { ok: true, recoveryCodes: data.recovery_codes }
      },

      logout: () => {
        const { token, authRequired } = get()
        set({
          isAuthenticated: false,
          token: null,
          error: null,
          retryAfterSeconds: null
        })

        // Revoke the session on the server. Best effort and in the background:
        // signing out locally must not wait for (or fail with) the network.
        if (token && authRequired !== false && token !== AUTH_NOT_REQUIRED_TOKEN) {
          void (async () => {
            try {
              const apiUrl = await getApiUrl()
              await fetch(`${apiUrl}/api/auth/logout`, {
                method: 'POST',
                headers: { 'Authorization': `Bearer ${token}` }
              })
            } catch (error) {
              console.error('Failed to revoke the session:', error)
            }
          })()
        }
      },
      
      signOutEverywhere: async () => {
        const { token } = get()
        try {
          const apiUrl = await getApiUrl()
          // Raw fetch: the session ends with this request, and the axios
          // interceptor would hard-redirect on the 401s that follow.
          const headers: Record<string, string> = {}
          if (token && token !== AUTH_NOT_REQUIRED_TOKEN) {
            headers['Authorization'] = `Bearer ${token}`
          }
          const response = await fetch(`${apiUrl}/api/auth/sessions/revoke-all`, {
            method: 'POST',
            headers,
          })
          if (!response.ok) return false
        } catch (error) {
          console.error('Failed to sign out everywhere:', error)
          return false
        }
        set({ isAuthenticated: false, token: null, error: null, retryAfterSeconds: null })
        return true
      },

      checkAuth: async () => {
        const state = get()
        const { token, lastAuthCheck, isCheckingAuth, isAuthenticated } = state

        // If already checking, return current auth state
        if (isCheckingAuth) {
          return isAuthenticated
        }

        // If no token, not authenticated
        if (!token) {
          return false
        }

        // If we checked recently (within 30 seconds) and are authenticated, skip
        const now = Date.now()
        if (isAuthenticated && lastAuthCheck && (now - lastAuthCheck) < 30000) {
          return true
        }

        set({ isCheckingAuth: true })

        try {
          const apiUrl = await getApiUrl()

          // Deliberately raw fetch (not apiClient): a 401 here must update
          // store state, not trigger the interceptor's storage-clear/redirect.
          const response = await fetch(`${apiUrl}/api/notebooks`, {
            method: 'GET',
            headers: {
              'Authorization': `Bearer ${token}`,
              'Content-Type': 'application/json'
            }
          })
          
          if (response.ok) {
            set({ 
              isAuthenticated: true, 
              lastAuthCheck: now,
              isCheckingAuth: false 
            })
            return true
          } else {
            set({
              isAuthenticated: false,
              token: null,
              lastAuthCheck: null,
              isCheckingAuth: false
            })
            return false
          }
        } catch (error) {
          console.error('checkAuth error:', error)
          set({ 
            isAuthenticated: false, 
            token: null,
            lastAuthCheck: null,
            isCheckingAuth: false 
          })
          return false
        }
      }
    }),
    {
      name: 'auth-storage',
      version: AUTH_STORAGE_VERSION,
      // Before version 1 the stored token was the password itself. Drop it so
      // the password leaves localStorage; the user signs in once more and
      // gets a session token.
      migrate: (persisted, version) => {
        if (version < AUTH_STORAGE_VERSION) {
          return { token: null, isAuthenticated: false }
        }
        return persisted as Pick<AuthState, 'token' | 'isAuthenticated'>
      },
      partialize: (state) => ({
        token: state.token,
        isAuthenticated: state.isAuthenticated
      }),
      onRehydrateStorage: () => (state) => {
        state?.setHasHydrated(true)
      }
    }
  )
)