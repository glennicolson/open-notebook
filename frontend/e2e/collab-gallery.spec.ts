import { test, expect, type APIRequestContext, type Page } from '@playwright/test'
import { Api } from './support/api'
import { API_URL, unique } from './support/stack'

/**
 * The gallery (ADR-044). Needs the database login that the `auth-stored`
 * journey leaves behind, like `collab-comments`: run it in that phase of
 * scripts/e2e-stack.sh. Without it the test is skipped.
 *
 * An editor features a notebook; another editor finds it in the Gallery and
 * copies it into their own notebooks; a viewer is told why they cannot copy.
 * The editor publishes it; the public page stays off until the admin turns it
 * on, then lists the entry without a login; hiding it takes it off again.
 *
 * Test values only: no real credentials.
 */
const ADMIN_USERNAME = process.env.E2E_ACCOUNTS_ADMIN || 'e2e-keeper'
const ADMIN_PASSWORD = process.env.E2E_ACCOUNTS_ADMIN_PASSWORD || 'e2e second passphrase'
const PASSWORD = 'e2e gallery passphrase'

async function adminToken(request: APIRequestContext): Promise<string | null> {
  const status = await (await request.get(`${API_URL}/api/auth/status`)).json()
  if (!status.auth_enabled || !status.username_required) return null
  const login = await request.post(`${API_URL}/api/auth/login`, {
    data: { username: ADMIN_USERNAME, password: ADMIN_PASSWORD },
  })
  if (!login.ok()) return null
  const body = await login.json()
  if (!body.token || body.second_step) return null
  const account = await (
    await request.get(`${API_URL}/api/auth/account`, { headers: { Authorization: `Bearer ${body.token}` } })
  ).json()
  return account.source === 'database' && account.role === 'admin' ? body.token : null
}

async function makePerson(
  api: Api,
  request: APIRequestContext,
  username: string,
  role: 'editor' | 'viewer'
): Promise<void> {
  const created = await api.post('/users', { username, display_name: username, role })
  const setup = await request.post(`${API_URL}/api/auth/setup-account`, {
    data: { username, setup_code: created.setup_code, password: PASSWORD },
  })
  expect(setup.ok(), await setup.text()).toBeTruthy()
}

async function tokenFor(request: APIRequestContext, username: string): Promise<string> {
  const login = await request.post(`${API_URL}/api/auth/login`, { data: { username, password: PASSWORD } })
  return (await login.json()).token
}

async function signIn(page: Page, username: string) {
  await page.goto('/login')
  await page.getByRole('textbox', { name: 'Username' }).fill(username)
  await page.getByRole('textbox', { name: 'Password' }).fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign In' }).click()
  await expect(page).toHaveURL(/\/notebooks/)
}

test.describe('gallery', () => {
  let token: string

  test.beforeEach(async ({ request }) => {
    const found = await adminToken(request)
    test.skip(!found, 'needs the database login of auth-stored as admin: use scripts/e2e-stack.sh run')
    token = found!
  })

  test('feature, copy, publish and curate', async ({ browser, request }) => {
    const admin = new Api(request, token)
    const suffix = Date.now().toString(36)
    const owner = `e2e-curator-${suffix}`
    const copier = `e2e-copier-${suffix}`
    const reader = `e2e-looker-${suffix}`
    await makePerson(admin, request, owner, 'editor')
    await makePerson(admin, request, copier, 'editor')
    await makePerson(admin, request, reader, 'viewer')

    const ownerApi = new Api(request, await tokenFor(request, owner))
    const name = unique('Gallery notebook')
    const notebook = await ownerApi.createNotebook(name, 'Shared with everyone')
    await ownerApi.post('/notes', { title: 'Overview', content: 'Start here.', notebook_id: notebook.id })

    const ownerPage = await (await browser.newContext()).newPage()
    await signIn(ownerPage, owner)

    await test.step('the owner features the notebook', async () => {
      await ownerPage.goto(`/notebooks/${encodeURIComponent(notebook.id)}`)
      await ownerPage.getByRole('main').getByRole('button', { name: 'Actions' }).first().click()
      await ownerPage.getByRole('menuitem', { name: 'Gallery', exact: true }).click()
      const dialog = ownerPage.getByRole('dialog', { name: 'Gallery' })
      await dialog.getByRole('checkbox', { name: 'Feature for everyone signed in' }).click()
      await expect(dialog.getByRole('checkbox', { name: 'Feature for everyone signed in' })).toBeChecked()
    })

    await test.step('another editor copies it into their own notebooks', async () => {
      const page = await (await browser.newContext()).newPage()
      await signIn(page, copier)
      await page.goto('/gallery')
      await expect(page.getByText(name).first()).toBeVisible()
      await page.getByRole('button', { name: 'Copy to my notebooks' }).first().click()
      const dialog = page.getByRole('dialog', { name: 'Make a copy' })
      await expect(dialog.getByText('Chats are personal and stay with the owner.')).toBeVisible()
      await dialog.getByRole('button', { name: 'Make copy' }).click()
      await expect(page).toHaveURL(/\/notebooks\/notebook/)
      await expect(page.getByText('Overview')).toBeVisible()
    })

    await test.step('a viewer reads it but is told why they cannot copy', async () => {
      const page = await (await browser.newContext()).newPage()
      await signIn(page, reader)
      await page.goto('/gallery')
      await expect(page.getByText(/can read notebooks but not create them/).first()).toBeVisible()
      await expect(page.getByRole('button', { name: 'Copy to my notebooks' }).first()).toBeDisabled()
    })

    let galleryLink = ''
    await test.step('the owner publishes it; the public page is still off', async () => {
      const dialog = ownerPage.getByRole('dialog', { name: 'Gallery' })
      await dialog.getByRole('button', { name: 'Publish' }).click()
      await dialog.getByLabel('Title').fill(`${name} (public)`)
      await dialog.getByRole('button', { name: 'Publish' }).click()
      galleryLink = await dialog.getByRole('textbox', { name: 'Gallery link' }).inputValue()
      expect(galleryLink).toContain('/shared/onl_')
      const response = await request.get(`${API_URL}/api/gallery/public`)
      expect(response.status()).toBe(404)
    })

    await test.step('the admin turns the public page on; anyone sees the entry', async () => {
      await admin.put('/admin/gallery/settings', { public_enabled: true })
      const anonymous = await (await browser.newContext()).newPage()
      await anonymous.goto('/public-gallery')
      await expect(anonymous.getByText(`${name} (public)`)).toBeVisible()
    })

    await test.step('hiding the entry takes it off the public page', async () => {
      const listed = await admin.get('/admin/gallery')
      const entry = listed.entries.find((e: { title: string }) => e.title === `${name} (public)`)
      const hidden = await admin.raw('PATCH', `/admin/gallery/entries/${encodeURIComponent(entry.id)}`, {
        hidden: true,
      })
      expect(hidden.ok()).toBeTruthy()
      const page = await (await request.get(`${API_URL}/api/gallery/public`)).json()
      expect(page.entries.map((e: { title: string }) => e.title)).not.toContain(`${name} (public)`)
      await admin.put('/admin/gallery/settings', { public_enabled: false })
    })
  })
})
