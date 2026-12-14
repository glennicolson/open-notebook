import { test, expect } from './support/fixtures'
import { unique } from './support/stack'

/**
 * Journey a: a fresh install without a password. The app opens straight on the
 * notebook list, a notebook and a text source are created through the UI, and
 * the worker processes and embeds the source.
 */
test('first run: create a notebook and a text source that gets embedded', async ({ page, api }) => {
  const notebookName = unique('First run')
  const sourceTitle = unique('Kestrel Point notes')

  await test.step('the app opens without a login', async () => {
    await page.goto('/')
    await expect(page).toHaveURL(/\/notebooks$/)
    await expect(page.getByRole('heading', { name: 'Notebooks', level: 1 })).toBeVisible()
    const status = await api.get('/auth/status')
    expect(status.auth_enabled).toBe(false)
  })

  await test.step('a live worker is reported', async () => {
    const health = await api.get('/health/detailed')
    expect(health.status).toBe('ok')
    expect(health.worker.alive).toBe(true)
  })

  await test.step('create a notebook', async () => {
    // An empty list offers the button twice: in the header and in the empty
    // state. On a database that already has notebooks only the first exists.
    await page.getByRole('button', { name: 'New Notebook' }).first().click()
    const dialog = page.getByRole('dialog', { name: 'Create New Notebook' })
    await dialog.getByLabel('Name *').fill(notebookName)
    await dialog.getByLabel('Description').fill('Lighthouses of the northern coast')
    await dialog.getByRole('button', { name: 'Create New Notebook' }).click()
    await expect(dialog).toBeHidden()
    await expect(page.getByRole('link', { name: notebookName, exact: true })).toBeVisible()
  })

  const notebook = await api.notebookByName(notebookName)

  await test.step('add a text source', async () => {
    await page.getByRole('link', { name: notebookName, exact: true }).click()
    await page.getByRole('button', { name: 'Add Source' }).click()
    await page.getByRole('menuitem', { name: 'Add Source', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Add New Source' })
    await dialog.getByRole('tab', { name: 'Enter Text' }).click()
    await dialog
      .getByLabel('Text Content *')
      .fill(
        // The title makes the text unique: identical content is reported
        // as a possible duplicate of an earlier run's source.
        `${sourceTitle}. The Kestrel Point lighthouse was completed in 1874 by the engineer Mara Voss. ` +
          'Its lantern burns colza oil and is visible for nineteen nautical miles. ' +
          'The keeper logs the barometer every six hours during the storm season.'
      )
    await dialog.getByLabel('Title *').fill(sourceTitle)
    await dialog.getByRole('button', { name: 'Done' }).click()
    await expect(dialog).toBeHidden()
    await expect(page.getByRole('heading', { name: sourceTitle })).toBeVisible()
  })

  await test.step('the worker processes and embeds it', async () => {
    let sourceId = ''
    await expect
      .poll(async () => {
        const sources = await api.sourcesOf(notebook.id)
        sourceId = sources[0]?.id ?? ''
        return sources.length
      })
      .toBe(1)
    await api.waitForSourceEmbedded(sourceId)
    const status = await api.get(`/sources/${encodeURIComponent(sourceId)}/status`)
    expect(status.status).toBe('completed')
    const source = await api.get(`/sources/${encodeURIComponent(sourceId)}`)
    expect(source.full_text).toContain('nineteen nautical miles')
    expect(source.embedded_chunks).toBeGreaterThan(0)
  })
})

/**
 * A bookmark or a shared link on an instance without a password: the first
 * visit of a browser went through /login and always ended on the notebook
 * list, whatever page was asked for.
 */
test('first visit to a deep link opens that page', async ({ browser, api }) => {
  const name = unique('Deep link')
  const notebook = await api.createNotebook(name)
  for (const [path, landmark] of [
    ['/usage', 'Usage'],
    [`/notebooks/${encodeURIComponent(notebook.id)}`, name],
  ] as const) {
    // A browser that has never been here: empty storage.
    const context = await browser.newContext()
    const page = await context.newPage()
    await page.goto(path)
    await expect(page).toHaveURL(new RegExp(`${path.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}$`))
    await expect(
      path === '/usage'
        ? page.getByRole('heading', { name: landmark, level: 1 })
        : page.getByRole('button', { name: landmark, exact: true })
    ).toBeVisible()
    await context.close()
  }
})
