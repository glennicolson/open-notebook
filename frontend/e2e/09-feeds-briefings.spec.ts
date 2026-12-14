import { mkdir, rm, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { test, expect, openNotebook } from './support/fixtures'
import { WATCH_DIR, unique } from './support/stack'

/**
 * Journey i: a notebook that fills itself. A folder on the server is watched,
 * a Markdown file dropped into it becomes a source on the next check, and a
 * briefing run writes a note about what was added.
 */
test('a watched folder adds sources, and a briefing writes a note', async ({ page, api }) => {
  const marker = unique('i').replace(' ', '')
  const name = unique('Living')
  const notebook = await api.createNotebook(name)
  const folder = path.join(WATCH_DIR, marker)
  await mkdir(folder, { recursive: true })
  await writeFile(
    path.join(folder, `first-${marker}.md`),
    `# Tide log ${marker}\n\nThe spring tide ${marker} reached six metres at the harbour mouth.\n`
  )

  try {
    await openNotebook(page, name)
    await page.getByRole('button', { name: 'Add Source' }).click()
    await page.getByRole('menuitem', { name: 'Feeds & briefings' }).click()
    const dialog = page.getByRole('dialog', { name: 'Feeds & briefings' })

    await test.step('a folder outside the allowed ones is refused', async () => {
      await dialog.getByRole('button', { name: 'Add feed' }).click()
      await dialog.getByRole('combobox', { name: 'Type' }).click()
      await page.getByRole('option', { name: 'Folder on the server' }).click()
      await dialog.getByRole('textbox', { name: 'Name' }).fill(`Outside ${marker}`)
      await dialog.getByRole('textbox', { name: 'Folder' }).fill(path.dirname(WATCH_DIR))
      await dialog.getByRole('button', { name: 'Add feed' }).click()
      await expect(page.getByText(/not inside|not allowed|OPEN_NOTEBOOK_WATCH_DIRS/i).first()).toBeVisible()
      expect(await api.get(`/notebooks/${encodeURIComponent(notebook.id)}/watchers`)).toEqual([])
    })

    const row = dialog.getByTestId('watcher-row').filter({ hasText: `Drop folder ${marker}` })

    await test.step('the folder is added as a feed and checked', async () => {
      await dialog.getByRole('textbox', { name: 'Name' }).fill(`Drop folder ${marker}`)
      await dialog.getByRole('textbox', { name: 'Folder' }).fill(folder)
      await dialog.getByRole('button', { name: 'Add feed' }).click()
      await expect(row).toBeVisible()
      await expect(row).toContainText(folder)

      // "Its first check starts shortly": the file that was already there.
      await expect
        .poll(async () => (await api.sourcesOf(notebook.id)).map((s) => s.title), { timeout: 60_000 })
        .toEqual([`first-${marker}`])
    })

    await test.step('"Run now" picks up a file dropped since', async () => {
      await writeFile(
        path.join(folder, `second-${marker}.md`),
        `# Dredging ${marker}\n\nThe dredger Marlin ${marker} clears the channel every spring.\n`
      )
      await row.getByRole('button', { name: 'Run now' }).click()
      await expect(page.getByText('The check was started.').first()).toBeVisible()
      await expect
        .poll(async () => (await api.sourcesOf(notebook.id)).map((s) => s.title).sort(), {
          timeout: 60_000,
        })
        .toEqual([`first-${marker}`, `second-${marker}`])
      await expect(row).toContainText('Sources added: 2', { timeout: 30_000 })

      const [watcher] = await api.get(`/notebooks/${encodeURIComponent(notebook.id)}/watchers`)
      expect(watcher).toMatchObject({ kind: 'folder', paused: false, last_error: null })
      // The same file is not added twice by another check.
      await api.post(`/watchers/${encodeURIComponent(watcher.id)}/run`, {})
      await page.waitForTimeout(3_000)
      expect((await api.sourcesOf(notebook.id)).length).toBe(2)
    })

    await test.step('a briefing run writes a note about what was added', async () => {
      await dialog.getByRole('tab', { name: 'Briefing' }).click()
      await dialog.getByRole('button', { name: 'Run now' }).click()
      await expect(
        page.getByText('The briefing is being written. It will appear in the notes.').first()
      ).toBeVisible()
      const notes = () => api.get(`/notes?notebook_id=${encodeURIComponent(notebook.id)}`)
      await expect.poll(async () => (await notes()).length, { timeout: 60_000 }).toBe(1)
      const [listed] = await notes()
      const note = await api.get(`/notes/${encodeURIComponent(listed.id)}`)
      expect(note).toMatchObject({ note_type: 'ai' })
      expect(note.title).toMatch(/^Briefing - \d{4}-\d{2}-\d{2}$/)
      // "Run now" on a notebook that never had a briefing covers what it holds.
      expect(note.content).toContain(`first-${marker}`)
      expect(note.content).toContain(`second-${marker}`)
      const briefing = await api.get(`/notebooks/${encodeURIComponent(notebook.id)}/briefing`)
      expect(briefing).toMatchObject({ last_status: 'ok', last_note_id: note.id, last_error: null })

      await dialog.getByRole('button', { name: 'Close' }).first().click()
      await expect(dialog).toBeHidden()
      await expect(page.getByText(note.title).first()).toBeVisible()
      await expect(page.getByRole('heading', { name: `first-${marker}` })).toBeVisible()
      await expect(page.getByRole('heading', { name: `second-${marker}` })).toBeVisible()

      const briefingCalls = (await api.usageEvents('feature=briefing&limit=50')).filter(
        (event) => event.notebook_id === notebook.id
      )
      expect(briefingCalls.length).toBeGreaterThan(0)
    })
  } finally {
    await rm(folder, { recursive: true, force: true })
  }
})
