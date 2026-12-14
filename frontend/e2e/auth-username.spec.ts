import { test, expect } from '@playwright/test'
import { API_URL, AUTH_PASSWORD, AUTH_USERNAME } from './support/stack'

/**
 * Journey k: signing in with a username and a password. Runs against an API
 * started with OPEN_NOTEBOOK_PASSWORD and OPEN_NOTEBOOK_USERNAME (the
 * `auth-username` project; scripts/e2e-stack.sh run does the restart). The
 * login page asks for both, the password alone is not enough anywhere, a wrong
 * half is refused without saying which, and the browser keeps neither.
 */
test('sign in with a username and a password', async ({ page, request, playwright }) => {
  const status = await (await request.get(`${API_URL}/api/auth/status`)).json()
  test.skip(
    !status.username_required,
    'the API runs without a username: use scripts/e2e-stack.sh run'
  )
  // The public status says a username is needed, never what it is.
  expect(JSON.stringify(status)).not.toContain(AUTH_USERNAME)
  const stranger = await playwright.request.newContext()

  await test.step('the password alone opens nothing', async () => {
    const login = await stranger.post(`${API_URL}/api/auth/login`, {
      data: { password: AUTH_PASSWORD },
    })
    expect(login.status()).toBe(401)
    expect(await login.json()).toEqual({ detail: 'Invalid username or password' })
    // Nor as a bearer token, the older way for scripts.
    const bearer = await stranger.get(`${API_URL}/api/notebooks`, {
      headers: { Authorization: `Bearer ${AUTH_PASSWORD}` },
    })
    expect(bearer.status()).toBe(401)
  })

  await page.goto('/notebooks')
  await expect(page).toHaveURL(/\/login/)
  await expect(
    page.getByText('Enter your username and password to access the application')
  ).toBeVisible()
  const username = page.getByRole('textbox', { name: 'Username' })
  const password = page.getByRole('textbox', { name: 'Password' })
  const signIn = page.getByRole('button', { name: 'Sign In' })

  await test.step('both fields are needed to submit', async () => {
    await password.fill(AUTH_PASSWORD)
    await expect(signIn).toBeDisabled()
    await username.fill('someone-else')
    await expect(signIn).toBeEnabled()
  })

  await test.step('a wrong username with the right password is refused, without saying which', async () => {
    await signIn.click()
    await expect(page.getByText('Invalid username or password. Please try again.')).toBeVisible()
    await expect(page).toHaveURL(/\/login/)
  })

  await test.step('the right pair signs in; the username ignores case', async () => {
    await username.fill(AUTH_USERNAME.toUpperCase())
    await password.fill(AUTH_PASSWORD)
    await signIn.click()
    await expect(page).toHaveURL(/\/notebooks/)
    await expect(page.getByRole('button', { name: 'Sign Out' })).toBeVisible()
  })

  await test.step('the browser keeps a session token, not the username or the password', async () => {
    const stored = await page.evaluate(() => ({
      local: JSON.stringify(Object.entries(localStorage)),
      session: JSON.stringify(Object.entries(sessionStorage)),
      auth: localStorage.getItem('auth-storage'),
    }))
    const token: string = JSON.parse(stored.auth!).state.token
    expect(token).toMatch(/^ons_[A-Za-z0-9_-]{20,}$/)
    for (const secret of [AUTH_PASSWORD, AUTH_USERNAME, AUTH_USERNAME.toUpperCase()]) {
      expect(stored.local).not.toContain(secret)
      expect(stored.session).not.toContain(secret)
    }
    const withToken = await stranger.get(`${API_URL}/api/notebooks`, {
      headers: { Authorization: `Bearer ${token}` },
    })
    expect(withToken.status()).toBe(200)
  })

  await test.step('signing out asks for both again', async () => {
    await page.getByRole('button', { name: 'Sign Out' }).click()
    await expect(page).toHaveURL(/\/login/)
    await expect(username).toBeVisible()
    await expect(password).toBeVisible()
  })

  await stranger.dispose()
})
