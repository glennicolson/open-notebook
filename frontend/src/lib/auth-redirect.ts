const REDIRECT_KEY = 'redirectAfterLogin'
const DEFAULT_PATH = '/notebooks'

/**
 * Where to go once the user is let in: the page they asked for before being
 * sent to /login (the dashboard layout stores it), or the notebook list.
 *
 * Reads the stored path once and clears it. Only paths on this site are
 * honoured, so a tampered value cannot send the user elsewhere.
 */
export function consumeRedirectAfterLogin(): string {
  if (typeof window === 'undefined') return DEFAULT_PATH
  const stored = window.sessionStorage.getItem(REDIRECT_KEY)
  window.sessionStorage.removeItem(REDIRECT_KEY)
  if (
    !stored ||
    !stored.startsWith('/') ||
    stored.startsWith('//') ||
    stored.startsWith('/\\') ||
    stored.startsWith('/login')
  ) {
    return DEFAULT_PATH
  }
  return stored
}
