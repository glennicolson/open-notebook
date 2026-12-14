import path from 'node:path'

/** Where the stack started by scripts/e2e-stack.sh listens. */
export const BASE_URL = process.env.E2E_BASE_URL || 'http://127.0.0.1:3068'
export const API_URL = process.env.E2E_API_URL || 'http://127.0.0.1:5068'
export const FAKE_URL = process.env.E2E_FAKE_URL || 'http://127.0.0.1:5069'
/** Where the stack script keeps its state; the defaults match scripts/e2e-stack.sh. */
const E2E_DIR = process.env.E2E_DIR || path.resolve(__dirname, '..', '..', '..', '.e2e')
/** Folder the API may watch (OPEN_NOTEBOOK_WATCH_DIRS); set by the stack script. */
export const WATCH_DIR = process.env.E2E_WATCH_DIR || path.join(E2E_DIR, 'watch')
/** ./data of the API and worker; set by the stack script. */
export const DATA_DIR = process.env.E2E_DATA_DIR || path.join(E2E_DIR, 'run', 'data')
/** Password the `auth` project's API is started with. */
export const AUTH_PASSWORD = process.env.E2E_AUTH_PASSWORD || 'e2e-correct-horse'
/** Username of the `auth-username` project (scripts/e2e-stack.sh sets it on the API). */
export const AUTH_USERNAME = process.env.E2E_AUTH_USERNAME || 'e2e-owner'

/** A name no other test (or earlier run against the same database) uses. */
export function unique(prefix: string): string {
  return `${prefix} ${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`
}
/** Names of the podcast profiles tests/e2e_support/configure_stack.py creates. */
export const EPISODE_PROFILE = 'e2e_episode'
export const SPEAKER_PROFILE = 'e2e_narrator'
