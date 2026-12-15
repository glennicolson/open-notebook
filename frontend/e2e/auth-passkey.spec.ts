import fs from 'node:fs'
import path from 'node:path'
import { test, expect, Page } from '@playwright/test'
import { API_URL, DATA_DIR } from './support/stack'

/**
 * Journey m: a passkey as the second step of the stored login. Runs against an
 * API without a login (the `auth-passkey` project; scripts/e2e-stack.sh run
 * removes the previous journey's login first and this one's afterwards), in a
 * browser opened at http://localhost:<port>, with Chromium's virtual
 * authenticator standing in for Touch ID.
 *
 * The login is created over the API with the setup code; the passkey is added
 * in Settings; signing in then takes the password and the passkey, or the
 * password and a recovery code; removing the passkey switches the step off.
 */
const USERNAME = 'e2e-keeper'
const PASSWORD = 'e2e third passphrase'
const CODE_FILE = path.join(DATA_DIR, 'login-setup-code')

async function signIn(page: Page) {
  await page.getByRole('textbox', { name: 'Username' }).fill(USERNAME)
  await page.getByRole('textbox', { name: 'Password' }).fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign In' }).click()
}

test('add a passkey, sign in with it and with a recovery code, remove it', async ({
  page,
  request,
  playwright,
  baseURL,
}) => {
  const status = await (await request.get(`${API_URL}/api/auth/status`)).json()
  test.skip(
    status.auth_enabled || !status.setup_available,
    'the API already has a login: use scripts/e2e-stack.sh run'
  )
  const origin = new URL(baseURL!).origin
  expect(origin).toContain('//localhost')

  const stranger = await playwright.request.newContext()
  const passwordAlone = async () =>
    (
      await stranger.post(`${API_URL}/api/auth/login`, {
        data: { username: USERNAME, password: PASSWORD },
        headers: { Origin: origin },
      })
    ).json()

  await test.step('create the login', async () => {
    const setupCode = fs.readFileSync(CODE_FILE, 'utf8').trim()
    const created = await request.post(`${API_URL}/api/auth/setup`, {
      data: { username: USERNAME, password: PASSWORD, setup_code: setupCode },
    })
    expect(created.status()).toBe(200)
    expect((await passwordAlone()).token).toBeTruthy()
  })

  // Chromium's own software authenticator: answers at once, like a touch.
  const cdp = await page.context().newCDPSession(page)
  await cdp.send('WebAuthn.enable')
  const { authenticatorId } = await cdp.send('WebAuthn.addVirtualAuthenticator', {
    options: {
      protocol: 'ctap2',
      transport: 'internal',
      hasResidentKey: true,
      hasUserVerification: true,
      isUserVerified: true,
      automaticPresenceSimulation: true,
    },
  })

  await test.step('without a passkey, the password signs in', async () => {
    await page.goto('/login')
    await signIn(page)
    await expect(page).toHaveURL(/\/notebooks/)
  })

  const elsewhere: string = (await passwordAlone()).token
  let recoveryCodes: string[] = []

  await test.step('adding a passkey needs the current password', async () => {
    await page.goto('/settings/account')
    await expect(page.getByText('No passkey yet. The password alone signs in.')).toBeVisible()
    await expect(page.getByText(`The passkey will work at ${origin} only.`, { exact: false })).toBeVisible()

    await page.getByRole('button', { name: 'Add a passkey' }).click()
    await expect(page.getByText('Enter the current password first.')).toBeVisible()

    await page.locator('input[name="passkey-current-password"]').fill('not the password')
    await page.getByRole('button', { name: 'Add a passkey' }).click()
    await expect(page.getByText('The current password is not correct.')).toBeVisible()
    const credentials = await cdp.send('WebAuthn.getCredentials', { authenticatorId })
    expect(credentials.credentials).toHaveLength(0)
  })

  await test.step('the first passkey switches the second step on and shows the codes once', async () => {
    await page.locator('input[name="passkey-current-password"]').fill(PASSWORD)
    await page.getByLabel('Name', { exact: true }).fill('E2E laptop')
    await page.getByRole('button', { name: 'Add a passkey' }).click()

    const codes = page.getByTestId('recovery-codes')
    await expect(codes).toBeVisible()
    recoveryCodes = (await codes.getByRole('listitem').allInnerTexts()).map((code) => code.trim())
    expect(recoveryCodes).toHaveLength(10)
    for (const code of recoveryCodes) {
      expect(code).toMatch(/^[a-z2-9]{4}(-[a-z2-9]{4}){3}$/)
    }
    await page.getByRole('button', { name: 'I have saved them' }).click()
    await expect(codes).toBeHidden()

    await expect(
      page.getByText('Signing in needs the password and one of these passkeys.')
    ).toBeVisible()
    await expect(page.getByText('E2E laptop')).toBeVisible()
    await expect(page.getByText(`Works at ${origin}`, { exact: false })).toBeVisible()
    await expect(page.getByTestId('recovery-codes-left')).toHaveText('Unused recovery codes: 10')
    const credentials = await cdp.send('WebAuthn.getCredentials', { authenticatorId })
    expect(credentials.credentials).toHaveLength(1)

    // Sessions opened with the password alone are over; this browser has a new one.
    const other = await stranger.get(`${API_URL}/api/notebooks`, {
      headers: { Authorization: `Bearer ${elsewhere}` },
    })
    expect(other.status()).toBe(401)
    await page.goto('/notebooks')
    await expect(page.getByRole('button', { name: 'Sign Out' })).toBeVisible()
  })

  await test.step('nothing secret is kept in the browser', async () => {
    const stored = await page.evaluate(() =>
      JSON.stringify([Object.entries(localStorage), Object.entries(sessionStorage)])
    )
    for (const secret of [PASSWORD, ...recoveryCodes]) {
      expect(stored).not.toContain(secret)
    }
  })

  await test.step('the password alone no longer opens anything', async () => {
    const answer = await passwordAlone()
    expect(answer.token).toBeNull()
    expect(answer.second_step.passkey_origins).toEqual([origin])
    expect(answer.second_step.passkey_options.rpId).toBe('localhost')
    const withStepToken = await stranger.get(`${API_URL}/api/notebooks`, {
      headers: { Authorization: `Bearer ${answer.second_step.token}` },
    })
    expect(withStepToken.status()).toBe(401)
    // A guess at the second step is refused.
    const guess = await stranger.post(`${API_URL}/api/auth/login/recovery`, {
      data: { second_step_token: answer.second_step.token, code: 'aaaa-bbbb-cccc-dddd' },
    })
    expect(guess.status()).toBe(401)
  })

  await test.step('signing in takes the password and the passkey', async () => {
    await page.getByRole('button', { name: 'Sign Out' }).click()
    await expect(page).toHaveURL(/\/login/)
    await signIn(page)
    // The virtual authenticator answers by itself.
    await expect(page).toHaveURL(/\/notebooks/)
    await expect(page.getByRole('button', { name: 'Sign Out' })).toBeVisible()
    const credentials = await cdp.send('WebAuthn.getCredentials', { authenticatorId })
    expect(credentials.credentials[0].signCount).toBeGreaterThan(0)
  })

  await test.step('without the passkey at hand, a recovery code signs in once', async () => {
    await page.getByRole('button', { name: 'Sign Out' }).click()
    await expect(page).toHaveURL(/\/login/)
    // The authenticator is there but nobody touches it.
    await cdp.send('WebAuthn.setAutomaticPresenceSimulation', { authenticatorId, enabled: false })
    await signIn(page)
    await expect(page.getByText('One more step')).toBeVisible()
    await expect(page).toHaveURL(/\/login/)

    await page.getByRole('button', { name: 'Use a recovery code instead' }).click()
    await page.getByLabel('Recovery code').fill('aaaa-bbbb-cccc-dddd')
    await page.getByRole('button', { name: 'Sign in with code' }).click()
    await expect(page.getByText('The recovery code is not correct.')).toBeVisible()

    await page.getByLabel('Recovery code').fill(recoveryCodes[0].toUpperCase())
    await page.getByRole('button', { name: 'Sign in with code' }).click()
    await expect(page).toHaveURL(/\/notebooks/)
    await cdp.send('WebAuthn.setAutomaticPresenceSimulation', { authenticatorId, enabled: true })

    // Used up: the same code is refused the next time.
    const answer = await passwordAlone()
    const reused = await stranger.post(`${API_URL}/api/auth/login/recovery`, {
      data: { second_step_token: answer.second_step.token, code: recoveryCodes[0] },
    })
    expect(reused.status()).toBe(401)
    await page.goto('/settings/account')
    await expect(page.getByTestId('recovery-codes-left')).toHaveText('Unused recovery codes: 9')
  })

  await test.step('at another address the page says where the passkey works', async () => {
    const other = await page.context().browser()!.newContext()
    const visitor = await other.newPage()
    await visitor.goto(origin.replace('//localhost', '//127.0.0.1') + '/login')
    await signIn(visitor)
    await expect(
      visitor.getByText(`No passkey is registered for this address. Open the app at ${origin}`, {
        exact: false,
      })
    ).toBeVisible()
    await expect(visitor.getByLabel('Recovery code')).toBeVisible()
    await expect(visitor.getByRole('button', { name: 'Use passkey' })).toHaveCount(0)
    await other.close()
  })

  await test.step('removing the last passkey switches the second step off', async () => {
    await page.locator('input[name="passkey-current-password"]').fill(PASSWORD)
    await page.getByRole('button', { name: 'Remove: E2E laptop' }).click()
    const dialog = page.getByRole('alertdialog')
    await expect(dialog.getByText('The password alone will sign in again.', { exact: false })).toBeVisible()
    await dialog.getByRole('button', { name: 'Remove' }).click()

    await expect(page.getByText('No passkey yet. The password alone signs in.')).toBeVisible()
    await expect(page.getByText('E2E laptop')).toHaveCount(0)
    expect((await passwordAlone()).token).toBeTruthy()
    // Still signed in here, with the session the removal handed back.
    await page.goto('/notebooks')
    await expect(page.getByRole('button', { name: 'Sign Out' })).toBeVisible()
  })

  await stranger.dispose()
})
