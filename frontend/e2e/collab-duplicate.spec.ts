import { test, expect } from './support/fixtures'
import { unique } from './support/stack'

/**
 * Duplicate a notebook (ADR-044): the copy opens as a new notebook with its
 * own sources and notes, and the original is untouched. Works with or without
 * a login, so it runs in the first phase of scripts/e2e-stack.sh.
 *
 * Then folders: a folder made in the sidebar, the notebook dragged onto it,
 * and the folder filter and breadcrumb on the notebooks page.
 */
test('duplicate a notebook and file it in a folder', async ({ page, api }) => {
  const name = unique('Copy source')
  const notebook = await api.createNotebook(name, 'Field notes about tide pools')
  await api.post('/notes', {
    title: 'Tide table',
    content: 'High water at dawn.',
    notebook_id: notebook.id,
  })

  await test.step('duplicate from the notebook header', async () => {
    await page.goto(`/notebooks/${encodeURIComponent(notebook.id)}`)
    await page.getByRole('main').getByRole('button', { name: 'Actions' }).first().click()
    await page.getByRole('menuitem', { name: 'Duplicate', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: 'Make a copy' })
    await expect(dialog.getByLabel('Include chats')).toBeChecked()
    await dialog.getByLabel('Name of the copy').fill(`${name} copy`)
    await dialog.getByRole('button', { name: 'Make copy' }).click()
    await expect(page).not.toHaveURL(new RegExp(encodeURIComponent(notebook.id)))
    await expect(page.getByText(`${name} copy`).first()).toBeVisible()
    await expect(page.getByText('Tide table')).toBeVisible()
  })

  await test.step('the copy is separate from the original', async () => {
    const copy = await api.notebookByName(`${name} copy`)
    expect(copy.id).not.toBe(notebook.id)
    const originalNotes = await api.get(`/notes?notebook_id=${encodeURIComponent(notebook.id)}`)
    const copyNotes = await api.get(`/notes?notebook_id=${encodeURIComponent(copy.id)}`)
    expect(originalNotes).toHaveLength(1)
    expect(copyNotes).toHaveLength(1)
    expect(copyNotes[0].id).not.toBe(originalNotes[0].id)
  })

  const folderName = unique('Shore')

  await test.step('make a folder in the sidebar and drag the notebook onto it', async () => {
    await page.goto('/notebooks')
    await page.getByRole('button', { name: 'New folder' }).click()
    await page.getByLabel('Folder name').fill(folderName)
    await page.getByLabel('Folder name').press('Enter')
    const folder = page.getByRole('group', { name: 'Folders' }).getByText(folderName)
    await expect(folder).toBeVisible()
    await page.getByRole('link', { name, exact: true }).dragTo(folder)
    await expect(page.getByText(`Moved to ${folderName}`)).toBeVisible()
  })

  await test.step('the folder link filters the list and shows a breadcrumb', async () => {
    await page.getByRole('group', { name: 'Folders' }).getByRole('link', { name: folderName }).click()
    await expect(page).toHaveURL(/\?folder=/)
    const crumbs = page.getByRole('navigation', { name: 'Folder path' })
    await expect(crumbs.getByText(folderName)).toBeVisible()
    await expect(page.getByRole('link', { name, exact: true })).toBeVisible()
    await expect(page.getByRole('link', { name: `${name} copy`, exact: true })).toHaveCount(0)
  })
})
