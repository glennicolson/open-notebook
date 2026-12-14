import axios from 'axios'
import { create } from 'zustand'
import { persist } from 'zustand/middleware'
import apiClient from '@/lib/api/client'
import { getApiUrl } from '@/lib/config'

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
  logout: () => void
  checkAuth: () => Promise<boolean>
}

// Raw fetch, like login(): these requests carry a password, a refusal must be
// shown in the form (the axios interceptor would sign the user out on 401),
// and nothing typed here is ever stored.
async function sendCredentials(
  method: 'POST' | 'PUT',
  path: string,
  body: Record<string, string>,
  token?: string | null
): Promise<LoginChangeResult & { token?: string }> {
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
    const data: { token?: unknown; detail?: unknown } = await response.json().catch(() => ({}))
    if (response.ok && typeof data.token === 'string' && data.token) {
      return { ok: true, token: data.token }
    }
    const result: LoginChangeResult = {
      ok: false,
      status: response.ok ? 500 : response.status,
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

      setHasHydrated: (state: boolean) => {
        set({ hasHydrated: state })
      },

      checkAuthRequired: async () => {
        try {
          const response = await apiClient.get<{ auth_enabled?: boolean; username_required?: boolean }>('/auth/status', {
            headers: { 'Cache-Control': 'no-store' },
          })

          const required = response.data.auth_enabled || false
          set({
            authRequired: required,
            usernameRequired: required && response.data.username_required === true,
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
        set({ isLoading: true, error: null, retryAfterSeconds: null })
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
            const data: { token?: unknown } = await response.json()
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