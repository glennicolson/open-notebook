import { test, expect, type APIRequestContext, type Page } from '@playwright/test'
import { Api } from './support/api'
import { API_URL, unique } from './support/stack'

/**
 * Comments with a mention (collab batch). Needs the database login that the
 * `auth-stored` journey leaves behind, like `auth-accounts`: run it in that
 * phase of scripts/e2e-stack.sh. Without it the test is skipped.
 *
 * An editor opens a note in a notebook shared with a viewer, comments on it
 * and mentions the viewer. The viewer sees the bell count, opens the
 * notification (which opens the thread) and replies; the editor is told
 * about the reply.
 *
 * Test values only: no real credentials.
 */
const ADMIN_USERNAME = process.env.E2E_ACCOUNTS_ADMIN || 'e2e-keeper'
const ADMIN_PASSWORD = process.env.E2E_ACCOUNTS_ADMIN_PASSWORD || 'e2e second passphrase'
const PASSWORD = 'e2e comment passphrase'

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

/** A person with a password, made through the admin API. */
async function makePerson(
  api: Api,
  request: APIRequestContext,
  username: string,
  displayName: string,
  role: 'editor' | 'viewer'
): Promise<string> {
  const created = await api.post('/users', { username, display_name: displayName, role })
  const setup = await request.post(`${API_URL}/api/auth/setup-account`, {
    data: { username, setup_code: created.setup_code, password: PASSWORD },
  })
  expect(setup.ok(), await setup.text()).toBeTruthy()
  return created.user.id
}

async function signIn(page: Page, username: string) {
  await page.goto('/login')
  await page.getByRole('textbox', { name: 'Username' }).fill(username)
  await page.getByRole('textbox', { name: 'Password' }).fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign In' }).click()
  await expect(page).toHaveURL(/\/notebooks/)
}

async function tokenFor(request: APIRequestContext, username: string): Promise<string> {
  const login = await request.post(`${API_URL}/api/auth/login`, { data: { username, password: PASSWORD } })
  return (await login.json()).token
}

test.describe('comments', () => {
  let token: string

  test.beforeEach(async ({ request }) => {
    const found = await adminToken(request)
    test.skip(!found, 'needs the database login of auth-stored as admin: use scripts/e2e-stack.sh run')
    token = found!
  })

  test('a mention reaches the bell and the reply goes back', async ({ browser, request }) => {
    const admin = new Api(request, token)
    const suffix = Date.now().toString(36)
    const writer = `e2e-writer-${suffix}`
    const reader = `e2e-commenter-${suffix}`
    await makePerson(admin, request, writer, 'E2E Writer', 'editor')
    const readerId = await makePerson(admin, request, reader, 'E2E Commenter', 'viewer')

    const writerApi = new Api(request, await tokenFor(request, writer))
    const notebook = await writerApi.createNotebook(unique('Commented notebook'))
    const noteTitle = unique('Draft plan')
    await writerApi.post('/notes', {
      title: noteTitle,
      content: 'The plan, for review.',
      notebook_id: notebook.id,
    })
    await writerApi.put(`/notebooks/${encodeURIComponent(notebook.id)}/shares`, {
      user_id: readerId,
      role: 'viewer',
    })

    const writerContext = await browser.newContext()
    const writerPage = await writerContext.newPage()
    await signIn(writerPage, writer)

    await test.step('the writer comments on the note and mentions the reader', async () => {
      await writerPage.goto(`/notebooks/${encodeURIComponent(notebook.id)}`)
      await writerPage.getByText(noteTitle).first().click()
      await writerPage.getByRole('button', { name: 'Comments', exact: true }).click()
      const dialog = writerPage.getByRole('dialog', { name: 'Comments' })
      const box = dialog.getByLabel('Add a comment… Type @ to mention someone')
      await box.fill('Could you check this, @e2e-comm')
      await dialog.getByRole('option', { name: /E2E Commenter/ }).click()
      await expect(box).toHaveValue(`Could you check this, @${reader} `)
      await dialog.getByRole('button', { name: 'Comment', exact: true }).click()
      await expect(dialog.getByTestId('comment-thread')).toContainText(`@${reader}`)
    })

    const readerContext = await browser.newContext()
    const readerPage = await readerContext.newPage()
    await signIn(readerPage, reader)

    await test.step('the reader sees the bell and opens the thread', async () => {
      const bell = readerPage.getByTestId('notification-bell')
      await expect(readerPage.getByTestId('notification-count')).toHaveText('1', { timeout: 45_000 })
      await bell.click()
      const item = readerPage.getByTestId('notification-item').first()
      await expect(item).toContainText('E2E Writer mentioned you in')
      await item.click()
      await expect(readerPage).toHaveURL(/\?comment=/)
      await expect(readerPage.getByRole('dialog', { name: 'Comments in this notebook' })).toBeVisible()
    })

    await test.step('the reader, a viewer, replies', async () => {
      const dialog = readerPage.getByRole('dialog', { name: 'Comments in this notebook' })
      await dialog.getByRole('button', { name: 'Reply', exact: true }).click()
      await dialog.getByLabel('Reply… Type @ to mention someone').fill('Looks good to me.')
      await dialog.getByRole('button', { name: 'Reply', exact: true }).click()
      await expect(dialog.getByText('Looks good to me.')).toBeVisible()
      await expect(readerPage.getByTestId('notification-count')).toHaveCount(0)
    })

    await test.step('the writer is told about the reply', async () => {
      // The reply's text is on screen (in the box) before the server has it.
      await expect
        .poll(async () => (await writerApi.get('/notifications')).notifications[0])
        .toMatchObject({ kind: 'reply', actor_name: 'E2E Commenter' })
    })

    await writerContext.close()
    await readerContext.close()
  })
})
