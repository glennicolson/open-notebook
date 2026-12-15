import { defineConfig, devices } from '@playwright/test'

/**
 * End-to-end suite: drives the real stack (Next.js -> FastAPI -> worker ->
 * SurrealDB) with a deterministic fake AI provider.
 *
 * The stack is started by `scripts/e2e-stack.sh`; `npm run e2e` runs that
 * script, which brings the stack up, runs the `main` project, restarts the API
 * with a password, runs the `auth` project and tears everything down. To work
 * on a test, start the stack once (`../scripts/e2e-stack.sh up`) and run
 * `npx playwright test --project=main` against it.
 *
 * See docs/7-DEVELOPMENT/testing.md#end-to-end-tests.
 */
const baseURL = process.env.E2E_BASE_URL || 'http://127.0.0.1:3068'

export default defineConfig({
  testDir: './e2e',
  outputDir: './test-results',
  // The journeys share one stack and one database, and several of them change
  // global settings (local-only mode, default models): run them in order.
  fullyParallel: false,
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  timeout: 120_000,
  expect: { timeout: 20_000 },
  reporter: process.env.CI
    ? [['list'], ['html', { open: 'never' }], ['github']]
    : [['list'], ['html', { open: 'never' }]],
  use: {
    baseURL,
    locale: 'en-US',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    acceptDownloads: true,
  },
  projects: [
    {
      // Everything that runs without a password.
      name: 'main',
      testIgnore: [
        /auth(-username|-stored|-passkey|-accounts)?\.spec\.ts/,
        /collab-(comments|coediting|gallery)\.spec\.ts/,
      ],
      use: { ...devices['Desktop Chrome'] },
    },
    {
      // The login journey: needs the API started with OPEN_NOTEBOOK_PASSWORD.
      name: 'auth',
      testMatch: /\/auth\.spec\.ts/,
      use: { ...devices['Desktop Chrome'] },
    },
    {
      // Signing in with a username as well: the API also has OPEN_NOTEBOOK_USERNAME.
      name: 'auth-username',
      testMatch: /auth-username\.spec\.ts/,
      use: { ...devices['Desktop Chrome'] },
    },
    {
      // The login kept in the database: no password in the API's configuration.
      name: 'auth-stored',
      testMatch: /auth-stored\.spec\.ts/,
      use: { ...devices['Desktop Chrome'] },
    },
    {
      // User accounts, sharing and access keys: the database login of
      // auth-stored is the first admin, so this runs right after it. The
      // collab specs (comments, co-editing, gallery) need two accounts too.
      name: 'auth-accounts',
      testMatch: /(auth-accounts|collab-(comments|coediting|gallery))\.spec\.ts/,
      use: { ...devices['Desktop Chrome'] },
    },
    {
      // Passkeys as the second step of the stored login, with Chromium's
      // virtual authenticator. Opened at `localhost`: a passkey cannot belong
      // to an IP address.
      name: 'auth-passkey',
      testMatch: /auth-passkey\.spec\.ts/,
      use: { ...devices['Desktop Chrome'], baseURL: baseURL.replace('//127.0.0.1', '//localhost') },
    },
  ],
})
