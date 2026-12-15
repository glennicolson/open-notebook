import { createHash } from 'node:crypto'
import { readFile } from 'node:fs/promises'
import { test, expect, openNotebook } from './support/fixtures'
import { unique } from './support/stack'
import { readTarGz, readZip } from './support/zip'

/**
 * Journey g: getting data out and back in. A backup is made and downloaded
 * from Settings and holds the whole database; a notebook is exported as a
 * bundle and imported again as a new notebook with the same content,
 * including what Studio generated from it.
 */
test('backup download, and a notebook exported and imported again', async ({ page, api }) => {
  const marker = unique('g').replace(' ', '')
  const name = unique('Portable')
  const notebook = await api.createNotebook(name)
  await api.createTextSource(
    notebook.id,
    `Lighthouse ${marker}`,
    `The lighthouse ${marker} was first lit in 1874. Its lamp burned whale oil until 1902.`
  )
  await api.createTextSource(
    notebook.id,
    `Keepers ${marker}`,
    `The keepers ${marker} rotated every three months. The rock had no fresh water.`
  )
  for (const type_id of ['mind_map', 'flashcards']) {
    const artifact = await api.post('/artifacts', { notebook_id: notebook.id, type_id })
    await expect
      .poll(async () => (await api.get(`/artifacts/${encodeURIComponent(artifact.id)}`)).status)
      .toBe('completed')
  }
  const cards = await api.get(`/study/cards?notebook_id=${encodeURIComponent(notebook.id)}`)
  expect(cards.length).toBeGreaterThan(0)

  await test.step('a backup is created in Settings and downloaded', async () => {
    const label = marker.toLowerCase()
    await page.goto('/settings/backup')
    await page.getByRole('textbox', { name: 'Label (optional)' }).fill(label)
    await page.getByRole('button', { name: 'Create backup' }).click()
    const entry = page.getByRole('listitem').filter({ hasText: `-${label}.tar.gz` })
    // The backup is a background job: it waits its turn behind whatever the
    // earlier journeys left in the worker's queue.
    await expect(entry).toBeVisible({ timeout: 60_000 })
    await expect(entry).toContainText(/Notebooks: \d+ · Sources: \d+/)

    const [download] = await Promise.all([
      page.waitForEvent('download'),
      entry.getByRole('button', { name: 'Download' }).click(),
    ])
    expect(download.suggestedFilename()).toMatch(
      new RegExp(`^open-notebook-backup-\\d{8}T\\d{6}Z-${label}\\.tar\\.gz$`)
    )
    const files = readTarGz(await readFile(await download.path()))
    expect(files[0].name).toBe('manifest.json')
    const manifest = JSON.parse(files[0].data.toString('utf8'))
    expect(manifest).toMatchObject({ format: 'open-notebook-backup', label })
    // Everything the features added is in the dump, not just the core tables.
    for (const table of [
      'notebook', 'source', 'note', 'chat_session', 'generated_artifact', 'flashcard',
      'flashcard_review', 'watcher', 'briefing', 'podcast_feed', 'tag', 'usage_event',
    ]) {
      expect(manifest.database.tables, `table ${table} in the backup`).toHaveProperty(table)
    }
    expect(manifest.database.tables.generated_artifact).toBeGreaterThanOrEqual(2)
    const dump = files.find((file) => file.name === manifest.database.export_path)!
    expect(createHash('sha256').update(dump.data).digest('hex')).toBe(manifest.database.sha256)
    const sql = dump.data.toString('utf8')
    expect(sql).toContain(name)
    expect(sql).toContain(`The lighthouse ${marker} was first lit in 1874.`)

    const listed = await api.get('/backup')
    const mine = listed.find((b: { label: string }) => b.label === label)
    expect(mine).toMatchObject({ name: download.suggestedFilename(), valid: true })
    await api.send('DELETE', `/backup/${encodeURIComponent(mine.name)}`)
  })

  let bundlePath = ''

  await test.step('the notebook is exported as a bundle', async () => {
    await openNotebook(page, name)
    await page.getByRole('button', { name: 'Actions' }).first().click()
    const [download] = await Promise.all([
      page.waitForEvent('download'),
      page.getByRole('menuitem', { name: 'Export notebook' }).click(),
    ])
    expect(download.suggestedFilename()).toMatch(/\.zip$/)
    bundlePath = await download.path()
    const bundle = readZip(await readFile(bundlePath))
    const manifestName = [...bundle.keys()].find((key) => /(^|\/)(manifest|notebook)\.json$/.test(key))
    expect(manifestName, `bundle entries: ${[...bundle.keys()].join(', ')}`).toBeTruthy()
    const text = [...bundle.values()].map((data) => data.toString('utf8')).join('\n')
    expect(text).toContain(`The lighthouse ${marker} was first lit in 1874.`)
    expect(text).toContain(`The keepers ${marker} rotated every three months.`)
  })

  await test.step('the bundle is imported as a new notebook with the same content', async () => {
    const copyName = `${name} copy`
    await page.goto('/notebooks')
    await page.getByRole('button', { name: 'Import notebook' }).click()
    const dialog = page.getByRole('dialog', { name: 'Import a notebook' })
    await dialog.locator('input[type="file"]').setInputFiles(bundlePath)
    await dialog.getByRole('textbox', { name: 'Notebook name (optional)' }).fill(copyName)
    await dialog.getByRole('button', { name: 'Import', exact: true }).click()
    await expect(page.getByText('Import complete')).toBeVisible()
    await expect(page.getByText(/Sources: 2 · Notes: 0/)).toBeVisible()
    await page.getByRole('button', { name: 'Open notebook' }).click()
    await expect(page.getByRole('button', { name: copyName, exact: true })).toBeVisible()
    await expect(page.getByText(`Lighthouse ${marker}`)).toBeVisible()
    await expect(page.getByText(`Keepers ${marker}`)).toBeVisible()

    const copy = await api.notebookByName(copyName)
    expect(copy.id).not.toBe(notebook.id)
    const [original, imported] = await Promise.all([api.sourcesOf(notebook.id), api.sourcesOf(copy.id)])
    expect(imported.length).toBe(original.length)
    expect(imported.map((s) => s.title).sort()).toEqual(original.map((s) => s.title).sort())
    // New records, not links to the old ones.
    expect(imported.map((s) => s.id).filter((id) => original.some((o) => o.id === id))).toEqual([])

    const artifactsOf = async (id: string): Promise<any[]> =>
      api.get(`/artifacts?notebook_id=${encodeURIComponent(id)}`)
    const kinds = (artifacts: any[]) => artifacts.map((a) => `${a.type_name}:${a.type_id}`).sort()
    const copied = await artifactsOf(copy.id)
    expect(kinds(copied)).toEqual(kinds(await artifactsOf(notebook.id)))
    for (const artifact of copied) {
      expect(artifact.status).toBe('completed')
      expect(Number.isNaN(Date.parse(artifact.created)), `created: ${artifact.created}`).toBe(false)
    }
    const copiedCards = await api.get(`/study/cards?notebook_id=${encodeURIComponent(copy.id)}`)
    expect(copiedCards.map((c: { front: string }) => c.front).sort()).toEqual(
      cards.map((c: { front: string }) => c.front).sort()
    )
    // Cards point at the imported sources, not the originals.
    const importedIds = new Set(imported.map((s) => s.id))
    for (const card of copiedCards) {
      if (card.source_id) expect(importedIds.has(card.source_id)).toBe(true)
    }

    await page.getByRole('tab', { name: 'Studio' }).click()
    await expect(page.getByRole('button', { name: /^Mind map/ })).toBeVisible()
  })
})
