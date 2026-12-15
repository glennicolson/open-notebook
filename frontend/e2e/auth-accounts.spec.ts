import { test, expect, type Page } from '@playwright/test'
import { Api } from './support/api'
import { API_URL, unique } from './support/stack'

/**
 * Journey m: user accounts (ADR-028/029). Runs against the database login the
 * `auth-stored` journey created, which is the first admin; the `auth-accounts`
 * project runs after `auth-stored` and before the login is removed (see
 * scripts/e2e-stack.sh run).
 *
 * a) The admin creates an account in Settings > Users and shares one notebook
 *    with it; the person opens the setup link, chooses a password, signs in
 *    and sees that notebook only.
 * b) An access key made on the Account page works as a bearer token against
 *    the API, and stops working once revoked.
 *
 * Test values only: no real credentials.
 */
const ADMIN_USERNAME = process.env.E2E_ACCOUNTS_ADMIN || 'e2e-keeper'
const ADMIN_PASSWORD = process.env.E2E_ACCOUNTS_ADMIN_PASSWORD || 'e2e second passphrase'
const READER_PASSWORD = 'e2e reader passphrase'

async function adminToken(request: import('@playwright/test').APIRequestContext): Promise<string | null> {
  const status = await (await request.get(`${API_URL}/api/auth/status`)).json()
  if (!status.auth_enabled || !status.username_required) return null
  const login = await request.post(`${API_URL}/api/auth/login`, {
    data: { username: ADMIN_USERNAME, password: ADMIN_PASSWORD },
  })
  if (!login.ok()) return null
  const body = await login.json()
  // A passkey or authenticator app on the admin login: not this journey.
  if (!body.token || body.second_step) return null
  const account = await (
    await request.get(`${API_URL}/api/auth/account`, { headers: { Authorization: `Bearer ${body.token}` } })
  ).json()
  return account.source === 'database' && account.role === 'admin' ? body.token : null
}

async function signIn(page: Page, username: string, password: string) {
  await page.goto('/login')
  await page.getByRole('textbox', { name: 'Username' }).fill(username)
  await page.getByRole('textbox', { name: 'Password' }).fill(password)
  await page.getByRole('button', { name: 'Sign In' }).click()
  await expect(page).toHaveURL(/\/notebooks/)
}

test.describe('user accounts', () => {
  let token: string

  test.beforeEach(async ({ request }) => {
    const found = await adminToken(request)
    test.skip(!found, 'needs the database login of auth-stored as admin: use scripts/e2e-stack.sh run')
    token = found!
  })

  test('an admin adds a person, who sees only what was shared', async ({ page, browser, request }) => {
    const api = new Api(request, token)
    const suffix = Date.now().toString(36)
    const username = `e2e-reader-${suffix}`
    const shared = await api.createNotebook(unique('Shared with reader'))
    const hidden = await api.createNotebook(unique('Admin only'))

    await signIn(page, ADMIN_USERNAME, ADMIN_PASSWORD)

    let setupUrl = ''
    await test.step('the admin creates the account and gets a setup link', async () => {
      await page.getByRole('link', { name: 'Settings', exact: true }).click()
      await page.getByRole('link', { name: 'Users', exact: true }).click()
      await expect(page).toHaveURL(/\/settings\/users/)
      await page.getByRole('button', { name: 'New user' }).click()
      const dialog = page.getByRole('dialog')
      await dialog.getByLabel('Username').fill(username)
      await dialog.getByLabel('Display name').fill('E2E Reader')
      await dialog.getByLabel('Role').selectOption('viewer')
      await dialog.getByRole('button', { name: 'Create user' }).click()

      await expect(dialog.getByText(`${username} was created`)).toBeVisible()
      // The button beside it is labelled "Copy: Setup link".
      setupUrl = await dialog.getByRole('textbox', { name: 'Setup link' }).inputValue()
      expect(setupUrl).toContain('/setup-account?')
      expect(setupUrl).toContain(`username=${username}`)
      await dialog.getByRole('button', { name: 'Done' }).click()
      await expect(page.getByRole('cell', { name: /E2E Reader/ })).toBeVisible()
      await expect(page.getByText('Setup pending')).toBeVisible()
    })

    await test.step('the admin shares one notebook with them', async () => {
      await page.goto(`/notebooks/${encodeURIComponent(shared.id)}`)
      await page.getByRole('button', { name: 'Share', exact: true }).click()
      const dialog = page.getByRole('dialog', { name: 'Share notebook' })
      await dialog.getByLabel('Person').selectOption({ label: `E2E Reader (${username})` })
      await dialog.getByLabel('Role', { exact: true }).selectOption('viewer')
      await dialog.getByRole('button', { name: 'Share', exact: true }).click()
      await expect(dialog.getByRole('listitem').filter({ hasText: 'E2E Reader' })).toBeVisible()
    })

    const reader = await browser.newContext()
    const readerPage = await reader.newPage()

    await test.step('the person chooses a password with the setup link and is signed in', async () => {
      await readerPage.goto(setupUrl)
      await expect(readerPage.getByRole('heading', { name: 'Set up your account' })).toBeVisible()
      await expect(readerPage.getByLabel('Username')).toHaveValue(username)
      await readerPage.getByLabel('New password').fill(READER_PASSWORD)
      await readerPage.getByLabel('Repeat password').fill(READER_PASSWORD)
      await readerPage.getByRole('button', { name: 'Save password and sign in' }).click()
      await expect(readerPage).toHaveURL(/\/notebooks/)
    })

    await test.step('they see the shared notebook and nothing else', async () => {
      await expect(readerPage.getByText(shared.name)).toBeVisible()
      await expect(readerPage.getByText(hidden.name)).toHaveCount(0)
      // A viewer is offered nothing to create.
      await expect(readerPage.getByRole('button', { name: 'Create' })).toHaveCount(0)
    })

    await test.step('the setup link works once', async () => {
      const again = await request.post(`${API_URL}/api/auth/setup-account`, {
        data: { username, setup_code: new URL(setupUrl).searchParams.get('code'), password: 'another passphrase' },
      })
      expect(again.ok()).toBe(false)
    })

    await test.step('signing in again works with the chosen password', async () => {
      await reader.clearCookies()
      await readerPage.evaluate(() => localStorage.clear())
      await signIn(readerPage, username, READER_PASSWORD)
      await expect(readerPage.getByText(shared.name)).toBeVisible()
    })

    await reader.close()
  })

  test('an access key made in the app works as a bearer token', async ({ page, playwright }) => {
    const keyName = `e2e agent ${Date.now().toString(36)}`
    const outsider = await playwright.request.newContext()
    await signIn(page, ADMIN_USERNAME, ADMIN_PASSWORD)

    let accessKey = ''
    await test.step('the key is shown once, with how to use it', async () => {
      await page.getByRole('link', { name: 'Settings', exact: true }).click()
      await page.getByRole('link', { name: 'Account', exact: true }).click()
      await expect(page).toHaveURL(/\/settings\/account/)
      await page.getByRole('button', { name: 'New access key' }).click()
      const dialog = page.getByRole('dialog', { name: 'New access key' })
      await dialog.getByLabel('Name').fill(keyName)
      await dialog.getByLabel('Current password').fill(ADMIN_PASSWORD)
      await dialog.getByRole('button', { name: 'Create key' }).click()

      const shown = page.getByRole('dialog', { name: 'Copy the key now' })
      await expect(shown.getByText(/bearer token in the Authorization header/)).toBeVisible()
      accessKey = await shown.getByRole('textbox', { name: keyName }).inputValue()
      expect(accessKey).toMatch(/^onk_[A-Za-z0-9_-]{40,}$/)
      await shown.getByRole('button', { name: 'I have copied it' }).click()
      await expect(page.getByText(keyName)).toBeVisible()
      // The list shows a hint, never the key.
      expect(await page.content()).not.toContain(accessKey)
    })

    await test.step('the API takes it as a bearer token', async () => {
      expect((await outsider.get(`${API_URL}/api/notebooks`)).status()).toBe(401)
      const listed = await outsider.get(`${API_URL}/api/notebooks`, {
        headers: { Authorization: `Bearer ${accessKey}` },
      })
      expect(listed.status()).toBe(200)
      expect(Array.isArray(await listed.json())).toBe(true)
      // A key cannot mint more keys.
      const mint = await outsider.get(`${API_URL}/api/access-keys`, {
        headers: { Authorization: `Bearer ${accessKey}` },
      })
      expect(mint.status()).toBe(403)
    })

    await test.step('revoking it stops it at once', async () => {
      await page.getByRole('button', { name: `Revoke: ${keyName}` }).click()
      await page.getByRole('alertdialog').getByRole('button', { name: 'Revoke' }).click()
      await expect(page.getByText(keyName)).toHaveCount(0)
      const after = await outsider.get(`${API_URL}/api/notebooks`, {
        headers: { Authorization: `Bearer ${accessKey}` },
      })
      expect(after.status()).toBe(401)
    })

    await outsider.dispose()
  })
})
