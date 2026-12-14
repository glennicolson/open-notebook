import { readFile } from 'node:fs/promises'
import { test, expect } from '@playwright/test'
import { Api } from './support/api'
import { API_URL, AUTH_PASSWORD, unique } from './support/stack'
import { readZip } from './support/zip'

/**
 * Journey j: signing in. Runs against an API started with
 * OPEN_NOTEBOOK_PASSWORD (the `auth` project; scripts/e2e-stack.sh run does
 * the restart). The app asks for the password, locks out after five wrong
 * ones and says for how long, lets the right one in, keeps a session token
 * (never the password) in the browser, downloads still work, a private
 * podcast feed needs no sign-in, and signing out ends the session on the
 * server too.
 */
test('sign in, lockout, session token, downloads and sign out', async ({
  page,
  request,
  playwright,
}) => {
  const status = await (await request.get(`${API_URL}/api/auth/status`)).json()
  test.skip(!status.auth_enabled, 'the API runs without a password: use scripts/e2e-stack.sh run')

  // Set-up through the API, with a session of its own.
  const login = await request.post(`${API_URL}/api/auth/login`, {
    data: { password: AUTH_PASSWORD },
  })
  expect(login.status()).toBe(200)
  const setupToken: string = (await login.json()).token
  const api = new Api(request, setupToken)
  const marker = unique('j').replace(' ', '')
  const name = unique('Private')
  const notebook = await api.createNotebook(name)
  await api.createTextSource(notebook.id, `Ledger ${marker}`, `The ledger ${marker} is kept in the safe.`)
  const deepLink = `/notebooks/${encodeURIComponent(notebook.id)}`
  // Someone who is not signed in: no token, no cookies.
  const stranger = await playwright.request.newContext()

  await test.step('nothing is served without signing in', async () => {
    expect((await stranger.get(`${API_URL}/api/notebooks`)).status()).toBe(401)
    expect(
      (await stranger.get(`${API_URL}/api/notebooks/${encodeURIComponent(notebook.id)}/export`)).status()
    ).toBe(401)
    await page.goto(deepLink)
    await expect(page).toHaveURL(/\/login/)
    await expect(page.getByText('Enter your password to access the application')).toBeVisible()
    await expect(page.getByText(name)).toBeHidden()
  })

  const password = page.getByRole('textbox', { name: 'Password' })
  const signIn = page.getByRole('button', { name: 'Sign In' })

  await test.step('five wrong passwords lock the client out, for a stated time', async () => {
    for (let attempt = 1; attempt <= 4; attempt++) {
      await password.fill(`wrong-${attempt}-${marker}`)
      await signIn.click()
      await expect(page.getByText('Invalid password. Please try again.')).toBeVisible()
      await expect(signIn).toBeEnabled()
    }
    await password.fill(`wrong-5-${marker}`)
    await signIn.click()
    const lockout = page.getByText(/Too many failed sign-in attempts\. Try again in \d+ s\./)
    await expect(lockout).toBeVisible()
    // The time is the server's (4 s in this stack), not a made-up default.
    const seconds = Number((await lockout.innerText()).match(/in (\d+) s/)![1])
    expect(seconds).toBeGreaterThan(0)
    expect(seconds).toBeLessThanOrEqual(4)

    // During the lockout the right password is refused too.
    await password.fill(AUTH_PASSWORD)
    await signIn.click()
    await expect(lockout).toBeVisible()
    await expect(page).toHaveURL(/\/login/)
    const refused = await stranger.post(`${API_URL}/api/auth/login`, {
      data: { password: AUTH_PASSWORD },
    })
    expect(refused.status()).toBe(429)
    expect(Number(refused.headers()['retry-after'])).toBeGreaterThan(0)
  })

  let token = ''

  await test.step('the right password signs in and opens the page that was asked for', async () => {
    await page.waitForTimeout(4_500)
    await password.fill(AUTH_PASSWORD)
    await signIn.click()
    await expect(page.getByRole('button', { name, exact: true })).toBeVisible()
    await expect(page).toHaveURL(new RegExp(`/notebooks/${encodeURIComponent(notebook.id)}`))
    await expect(page.getByRole('heading', { name: `Ledger ${marker}` })).toBeVisible()
  })

  await test.step('the browser keeps a session token, not the password', async () => {
    const stored = await page.evaluate(() => ({
      local: JSON.stringify(Object.entries(localStorage)),
      session: JSON.stringify(Object.entries(sessionStorage)),
      auth: localStorage.getItem('auth-storage'),
    }))
    token = JSON.parse(stored.auth!).state.token
    expect(token).toMatch(/^ons_[A-Za-z0-9_-]{20,}$/)
    expect(token).not.toBe(AUTH_PASSWORD)
    expect(stored.local).not.toContain(AUTH_PASSWORD)
    expect(stored.session).not.toContain(AUTH_PASSWORD)
    expect(JSON.stringify(await page.context().cookies())).not.toContain(AUTH_PASSWORD)

    const withToken = await stranger.get(`${API_URL}/api/notebooks`, {
      headers: { Authorization: `Bearer ${token}` },
    })
    expect(withToken.status()).toBe(200)
    const forged = await stranger.get(`${API_URL}/api/notebooks`, {
      headers: { Authorization: `Bearer ${token.slice(0, -4)}AAAA` },
    })
    expect(forged.status()).toBe(401)
  })

  await test.step('a download works while signed in', async () => {
    await page.getByRole('button', { name: 'Actions' }).first().click()
    const [download] = await Promise.all([
      page.waitForEvent('download'),
      page.getByRole('menuitem', { name: 'Export notebook' }).click(),
    ])
    const bundle = readZip(await readFile(await download.path()))
    expect(bundle.size).toBeGreaterThan(0)
    const text = [...bundle.values()].map((data) => data.toString('utf8')).join('\n')
    expect(text).toContain(`The ledger ${marker} is kept in the safe.`)
  })

  await test.step('a private podcast feed needs no sign-in, and opens nothing else', async () => {
    const feed = await api.post('/podcasts/feeds', { notebook_id: notebook.id })
    try {
      const response = await stranger.get(feed.url)
      expect(response.status()).toBe(200)
      expect(response.headers()['content-type']).toContain('application/rss+xml')
      expect(await response.text()).toContain(`${name} · Open Notebook`)
      // The token in the link is no API credential.
      const feedToken = feed.url.split('/').pop()!.replace('.xml', '')
      const asBearer = await stranger.get(`${API_URL}/api/notebooks`, {
        headers: { Authorization: `Bearer ${feedToken}` },
      })
      expect(asBearer.status()).toBe(401)
      expect((await stranger.get(`${API_URL}/api/podcasts/feeds`)).status()).toBe(401)
    } finally {
      await api.send('DELETE', `/podcasts/feeds/${encodeURIComponent(feed.id)}`)
    }
  })

  await test.step('signing out ends the session in the browser and on the server', async () => {
    await page.getByRole('button', { name: 'Sign Out' }).click()
    await expect(page).toHaveURL(/\/login/)
    await expect(password).toBeVisible()
    const auth = await page.evaluate(() => localStorage.getItem('auth-storage'))
    expect(JSON.parse(auth!).state).toMatchObject({ token: null, isAuthenticated: false })
    const afterSignOut = await stranger.get(`${API_URL}/api/notebooks`, {
      headers: { Authorization: `Bearer ${token}` },
    })
    expect(afterSignOut.status()).toBe(401)

    await page.goto(deepLink)
    await expect(page).toHaveURL(/\/login/)
    await expect(page.getByText(name)).toBeHidden()
  })

  await stranger.dispose()
})
