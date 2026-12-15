import { test, expect, type APIRequestContext, type Browser, type Page } from '@playwright/test'
import { API_URL, unique } from './support/stack'

/**
 * Real-time co-editing of a note (ADR-043).
 *
 * Two people with editor rights open the same note in two browsers. Each
 * one's typing appears in the other's editor, the other's cursor carries
 * their name, and the merged text is what the note holds afterwards.
 *
 * Needs the database login (accounts) of the `auth-stored` journey as admin,
 * like `auth-accounts`: run it through scripts/e2e-stack.sh. Test values only.
 */
const ADMIN_USERNAME = process.env.E2E_ACCOUNTS_ADMIN || 'e2e-keeper'
const ADMIN_PASSWORD = process.env.E2E_ACCOUNTS_ADMIN_PASSWORD || 'e2e second passphrase'
const EDITOR_PASSWORD = 'e2e co-editor passphrase'

async function adminToken(request: APIRequestContext): Promise<string | null> {
  const status = await (await request.get(`${API_URL}/api/auth/status`)).json()
  if (!status.auth_enabled || !status.username_required) return null
  const login = await request.post(`${API_URL}/api/auth/login`, {
    data: { username: ADMIN_USERNAME, password: ADMIN_PASSWORD },
  })
  if (!login.ok()) return null
  const body = await login.json()
  return body.token && !body.second_step ? body.token : null
}

interface Row {
  id: string
  content?: string
  setup_code?: string
  user?: { id: string }
}

async function call<T = Row>(
  request: APIRequestContext,
  token: string,
  method: 'GET' | 'POST' | 'PUT',
  path: string,
  data?: unknown
): Promise<T> {
  const response = await request.fetch(`${API_URL}/api${path}`, {
    method,
    data,
    headers: { Authorization: `Bearer ${token}` },
  })
  expect(response.ok(), `${method} ${path}: ${await response.text()}`).toBeTruthy()
  return response.json()
}

async function makeEditor(
  request: APIRequestContext,
  token: string,
  username: string,
  displayName: string
): Promise<string> {
  const created = await call(request, token, 'POST', '/users', {
    username,
    role: 'editor',
    display_name: displayName,
  })
  const setup = await request.post(`${API_URL}/api/auth/setup-account`, {
    data: { username, setup_code: created.setup_code, password: EDITOR_PASSWORD },
  })
  expect(setup.ok()).toBeTruthy()
  return created.user!.id
}

async function signedInPage(browser: Browser, username: string): Promise<Page> {
  const context = await browser.newContext()
  const page = await context.newPage()
  await page.goto('/login')
  await page.getByRole('textbox', { name: 'Username' }).fill(username)
  await page.getByRole('textbox', { name: 'Password' }).fill(EDITOR_PASSWORD)
  await page.getByRole('button', { name: 'Sign In' }).click()
  await expect(page).toHaveURL(/\/notebooks/)
  return page
}

async function openNote(page: Page, notebookId: string, noteId: string) {
  await page.goto(
    `/notebooks/${encodeURIComponent(notebookId)}?modal=note&id=${encodeURIComponent(noteId)}`
  )
  const editor = page.getByTestId('coediting-editor')
  await expect(editor).toBeVisible()
  return editor
}

test.describe('co-editing a note', () => {
  let token: string

  test.beforeEach(async ({ request }) => {
    const found = await adminToken(request)
    test.skip(!found, 'needs the database login of auth-stored as admin: use scripts/e2e-stack.sh run')
    token = found!
  })

  test('two people edit the same note and see each other live', async ({ browser, request }) => {
    const suffix = Date.now().toString(36)
    const ada = `e2e-ada-${suffix}`
    const ben = `e2e-ben-${suffix}`
    const adaId = await makeEditor(request, token, ada, 'Ada Example')
    const benId = await makeEditor(request, token, ben, 'Ben Example')

    const notebook = await call(request, token, 'POST', '/notebooks', {
      name: unique('Co-editing'),
      description: '',
    })
    for (const userId of [adaId, benId]) {
      await call(request, token, 'PUT', `/notebooks/${encodeURIComponent(notebook.id)}/shares`, {
        user_id: userId,
        role: 'editor',
      })
    }
    const note = await call(request, token, 'POST', '/notes', {
      title: 'Shared plan',
      content: 'Agenda',
      note_type: 'human',
      notebook_id: notebook.id,
    })

    const adaPage = await signedInPage(browser, ada)
    const benPage = await signedInPage(browser, ben)
    const adaEditor = await openNote(adaPage, notebook.id, note.id)
    const benEditor = await openNote(benPage, notebook.id, note.id)

    await test.step('each sees the other in the note and the notebook', async () => {
      await expect(adaPage.getByTestId('coediting-peers').getByLabel('Ben Example')).toBeVisible()
      await expect(benPage.getByTestId('coediting-peers').getByLabel('Ada Example')).toBeVisible()
    })

    await test.step("Ada's typing appears in Ben's editor", async () => {
      await adaEditor.click()
      await adaPage.keyboard.press('ControlOrMeta+End')
      await adaPage.keyboard.type(' from Ada')
      await expect(benEditor).toContainText('Agenda from Ada')
    })

    await test.step("Ben's cursor carries his name in Ada's editor", async () => {
      await benEditor.click()
      await benPage.keyboard.press('ControlOrMeta+End')
      await benPage.keyboard.type(' and Ben')
      await expect(adaEditor).toContainText('Agenda from Ada and Ben')
      await expect(adaPage.locator('.cm-ySelectionInfo', { hasText: 'Ben Example' })).toBeAttached()
    })

    await test.step('both type at once and nothing is lost', async () => {
      await Promise.all([
        adaPage.keyboard.type(' A1'),
        benPage.keyboard.type(' B1'),
      ])
      for (const editor of [adaEditor, benEditor]) {
        await expect(editor).toContainText('A1')
        await expect(editor).toContainText('B1')
      }
    })

    await test.step('the merged text is saved to the note', async () => {
      await expect
        .poll(async () => (await call(request, token, 'GET', `/notes/${encodeURIComponent(note.id)}`)).content, {
          timeout: 15_000,
        })
        .toContain('A1')
      const saved = await call(request, token, 'GET', `/notes/${encodeURIComponent(note.id)}`)
      expect(saved.content).toContain('B1')
      expect(saved.content).toContain('from Ada')
    })

    await adaPage.context().close()
    await benPage.context().close()
  })
})
