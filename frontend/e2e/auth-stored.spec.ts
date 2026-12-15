import fs from 'node:fs'
import path from 'node:path'
import { test, expect } from '@playwright/test'
import { API_URL, DATA_DIR } from './support/stack'

/**
 * Journey l: the login kept in the database. Runs against an API started
 * without OPEN_NOTEBOOK_PASSWORD (the `auth-stored` project; scripts/e2e-stack.sh
 * run does the restart and removes the login afterwards). The app starts open,
 * the login is created in Settings with the one-time setup code from the data
 * folder, and from then on the app asks for it. The password is changed in
 * Settings and the old one stops working.
 */
const USERNAME = 'e2e-keeper'
const FIRST_PASSWORD = 'e2e first passphrase'
const SECOND_PASSWORD = 'e2e second passphrase'
const CODE_FILE = path.join(DATA_DIR, 'login-setup-code')

test('create the login in Settings, then change its password', async ({ page, request, playwright }) => {
  const status = await (await request.get(`${API_URL}/api/auth/status`)).json()
  test.skip(
    status.auth_enabled || !status.setup_available,
    'the API already has a login: use scripts/e2e-stack.sh run'
  )
  const stranger = await playwright.request.newContext()
  const signIn = (password: string) =>
    stranger.post(`${API_URL}/api/auth/login`, { data: { username: USERNAME, password } })

  await page.goto('/settings/account')
  await expect(
    page.getByText('No login is set. Anyone who can reach this app can open it.')
  ).toBeVisible()
  // The page says where the code is; the code itself is only in that file.
  await expect(page.getByText(CODE_FILE)).toBeVisible()
  const setupCode = fs.readFileSync(CODE_FILE, 'utf8').trim()
  expect(setupCode.length).toBeGreaterThanOrEqual(20)
  expect(fs.statSync(CODE_FILE).mode & 0o777).toBe(0o600)
  expect(await page.content()).not.toContain(setupCode)

  await test.step('reaching the page is not enough: the setup code is needed', async () => {
    const guess = await stranger.post(`${API_URL}/api/auth/setup`, {
      data: { username: 'intruder', password: FIRST_PASSWORD, setup_code: 'a-guess' },
    })
    expect(guess.status()).toBe(401)
    expect((await (await stranger.get(`${API_URL}/api/auth/status`)).json()).auth_enabled).toBe(false)
  })

  await test.step('a short password is refused before anything is sent', async () => {
    await page.getByLabel('Username', { exact: true }).fill(USERNAME)
    await page.getByLabel('Password', { exact: true }).fill('short')
    await page.getByLabel('Repeat password').fill('short')
    await page.getByLabel('Setup code').fill(setupCode)
    await page.getByRole('button', { name: 'Create login' }).click()
    await expect(page.getByText('The password needs at least 10 characters.')).toBeVisible()
  })

  await test.step('creating the login protects the app and keeps this browser signed in', async () => {
    await page.getByLabel('Password', { exact: true }).fill(FIRST_PASSWORD)
    await page.getByLabel('Repeat password').fill(FIRST_PASSWORD)
    await page.getByRole('button', { name: 'Create login' }).click()
    await expect(page.getByText(`A login is required. Username: ${USERNAME}`)).toBeVisible()

    expect((await stranger.get(`${API_URL}/api/notebooks`)).status()).toBe(401)
    // The code is used up, and a second login cannot be created.
    expect(fs.existsSync(CODE_FILE)).toBe(false)
    const again = await stranger.post(`${API_URL}/api/auth/setup`, {
      data: { username: 'intruder', password: FIRST_PASSWORD, setup_code: setupCode },
    })
    expect(again.status()).toBe(409)

    await page.goto('/notebooks')
    await expect(page).toHaveURL(/\/notebooks/)
    await expect(page.getByRole('button', { name: 'Sign Out' })).toBeVisible()
  })

  await test.step('the browser keeps a session token and nothing that was typed', async () => {
    const stored = await page.evaluate(() => ({
      local: JSON.stringify(Object.entries(localStorage)),
      session: JSON.stringify(Object.entries(sessionStorage)),
      auth: localStorage.getItem('auth-storage'),
    }))
    expect(JSON.parse(stored.auth!).state.token).toMatch(/^ons_[A-Za-z0-9_-]{20,}$/)
    for (const secret of [FIRST_PASSWORD, USERNAME, setupCode]) {
      expect(stored.local).not.toContain(secret)
      expect(stored.session).not.toContain(secret)
    }
  })

  await test.step('the password alone is not a token for scripts', async () => {
    const bearer = await stranger.get(`${API_URL}/api/notebooks`, {
      headers: { Authorization: `Bearer ${FIRST_PASSWORD}` },
    })
    expect(bearer.status()).toBe(401)
    expect((await signIn(FIRST_PASSWORD)).status()).toBe(200)
  })

  const elsewhere: string = (await (await signIn(FIRST_PASSWORD)).json()).token

  await test.step('changing the password needs the current one', async () => {
    await page.goto('/settings/account')
    await expect(page.getByLabel('Username', { exact: true })).toHaveValue(USERNAME)
    await page.locator('input[name="current-password"]').fill('not the password')
    await page.getByLabel('New password').fill(SECOND_PASSWORD)
    await page.getByLabel('Repeat password').fill(SECOND_PASSWORD)
    await page.getByRole('button', { name: 'Save changes' }).click()
    await expect(page.getByText('The current password is not correct.')).toBeVisible()
    // Still signed in, and nothing changed.
    await expect(page).toHaveURL(/\/settings/)
    expect((await signIn(FIRST_PASSWORD)).status()).toBe(200)
  })

  await test.step('the new password replaces the old one and signs other devices out', async () => {
    await page.locator('input[name="current-password"]').fill(FIRST_PASSWORD)
    await page.getByRole('button', { name: 'Save changes' }).click()
    await expect(page.getByText('Login changed. Other devices were signed out.')).toBeVisible()

    expect((await signIn(FIRST_PASSWORD)).status()).toBe(401)
    expect((await signIn(SECOND_PASSWORD)).status()).toBe(200)
    const other = await stranger.get(`${API_URL}/api/notebooks`, {
      headers: { Authorization: `Bearer ${elsewhere}` },
    })
    expect(other.status()).toBe(401)

    // This browser got a new session with the change.
    await page.goto('/notebooks')
    await expect(page).toHaveURL(/\/notebooks/)
    await expect(page.getByRole('button', { name: 'Sign Out' })).toBeVisible()
  })

  await test.step('after signing out, the login page asks for both', async () => {
    await page.getByRole('button', { name: 'Sign Out' }).click()
    await expect(page).toHaveURL(/\/login/)
    await page.getByRole('textbox', { name: 'Username' }).fill(USERNAME.toUpperCase())
    await page.getByRole('textbox', { name: 'Password' }).fill(SECOND_PASSWORD)
    await page.getByRole('button', { name: 'Sign In' }).click()
    await expect(page).toHaveURL(/\/notebooks/)
  })

  await stranger.dispose()
})
