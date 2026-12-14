import { readFile } from 'node:fs/promises'

import { Page } from '@playwright/test'

import { test, expect, openNotebook } from './support/fixtures'
import { unique } from './support/stack'
import { isSqlite, readZip } from './support/zip'

async function generate(page: Page, typeTitle: string): Promise<void> {
  await page.getByRole('button', { name: 'Generate' }).click()
  await page.getByRole('menuitem', { name: new RegExp(`^${typeTitle}`) }).click()
  const dialog = page.getByRole('dialog', { name: new RegExp(typeTitle) })
  await dialog.getByRole('button', { name: 'Generate' }).click()
  await expect(dialog).toBeHidden()
}

/**
 * Journey d: Studio and study mode. A mind map and a flashcard deck are
 * generated from a notebook's source and render; the cards show up in Study,
 * one review moves a card out of the queue, and the deck exports as CSV and
 * as an Anki package.
 */
test('studio and study: generate artifacts, review a card, export the deck', async ({
  page,
  api,
}) => {
  const notebookName = unique('Studio')
  const notebook = await api.createNotebook(notebookName)
  const marker = unique('Varn').replace(' ', '')
  const sourceId = await api.createTextSource(
    notebook.id,
    unique('Canal history'),
    `The ${marker} canal was dug in 1802 to carry slate from the quarries. ` +
      'Its nine locks lift barges forty metres over six kilometres. ' +
      'In 1955 the canal closed to freight and became a nature reserve. ' +
      'Otters returned to the canal in 1998 after the water was cleaned.'
  )

  await openNotebook(page, notebookName)
  await page.getByRole('tab', { name: 'Studio' }).click()

  await test.step('a mind map is generated and drawn', async () => {
    await generate(page, 'Mind map')
    const item = page.getByRole('button', { name: /^Mind map/ })
    await expect(item).toBeVisible()
    await expect(item).not.toContainText('Generating', { timeout: 60_000 })
    await expect(item).not.toContainText('Failed')
    await item.click()
    const viewer = page.getByRole('dialog')
    await expect(viewer.getByTestId('mermaid-diagram').locator('svg')).toBeVisible()
    await expect(viewer.getByTestId('mermaid-diagram')).toContainText('Topic 1')
    await page.keyboard.press('Escape')
    await expect(viewer).toBeHidden()
  })

  await test.step('a flashcard deck is generated and shown', async () => {
    await generate(page, 'Flashcards')
    const item = page.getByRole('button', { name: /^Flashcards/ })
    await expect(item).toBeVisible()
    await expect(item).not.toContainText('Generating', { timeout: 60_000 })
    await expect(item).not.toContainText('Failed')
    await item.click()
    const viewer = page.getByRole('dialog')
    await expect(viewer.getByText(`The ${marker} canal was dug in 1802`).first()).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(viewer).toBeHidden()
  })

  await test.step('both artifacts and the cards are stored', async () => {
    const artifacts = await api.get(`/artifacts?notebook_id=${encodeURIComponent(notebook.id)}`)
    expect(artifacts.map((a: { status: string }) => a.status)).toEqual(['completed', 'completed'])
    const cards = await api.get(`/study/cards?notebook_id=${encodeURIComponent(notebook.id)}`)
    expect(cards).toHaveLength(3)
    expect(cards[0].source_id).toBe(sourceId)
  })

  await page.goto('/study')
  const row = page.getByRole('row', { name: new RegExp(notebookName) })

  await test.step('the cards wait in the study queue', async () => {
    await expect(row.getByRole('cell').nth(1)).toHaveText('3')
    const summary = await api.get(`/study/summary`)
    const mine = summary.notebooks.find((n: { notebook_id: string }) => n.notebook_id === notebook.id)
    expect(mine).toMatchObject({ new: 3, total: 3 })
  })

  await test.step('reviewing a card as "Good" takes it out of the queue', async () => {
    await row.getByRole('button', { name: 'Study', exact: true }).click()
    await expect(page.getByTestId('session-progress')).toContainText('1')
    await expect(page.getByTestId('card-front')).toContainText('What do the sources say about')
    await page.getByRole('button', { name: /Show answer/ }).click()
    await expect(page.getByTestId('card-back')).toBeVisible()
    await page.getByRole('button', { name: /^Good/ }).click()
    await expect
      .poll(async () => {
        const queue = await api.get(`/study/queue?notebook_id=${encodeURIComponent(notebook.id)}`)
        return queue.length
      })
      .toBe(2)
    await page.getByRole('button', { name: 'End session' }).click()
    await expect(row.getByRole('cell').nth(1)).toHaveText('2')
    const summary = await api.get('/study/summary')
    expect(summary.reviewed_today).toBeGreaterThanOrEqual(1)
  })

  await test.step('the deck exports as CSV', async () => {
    await row.getByRole('button', { name: 'Export deck' }).click()
    const download = page.waitForEvent('download')
    await page.getByRole('menuitem', { name: 'Spreadsheet (.csv)' }).click()
    const file = await download
    expect(file.suggestedFilename()).toMatch(/\.csv$/)
    const csv = (await readFile(await file.path())).toString('utf8')
    expect(csv).toContain('What do the sources say about')
    expect(csv).toContain(`The ${marker} canal was dug in 1802`)
  })

  await test.step('the deck exports as an Anki package', async () => {
    await row.getByRole('button', { name: 'Export deck' }).click()
    const download = page.waitForEvent('download')
    await page.getByRole('menuitem', { name: 'Anki deck (.apkg)' }).click()
    const file = await download
    expect(file.suggestedFilename()).toMatch(/\.apkg$/)
    const entries = readZip(await readFile(await file.path()))
    const collection = entries.get('collection.anki2') ?? entries.get('collection.anki21')
    expect(collection, `entries: ${[...entries.keys()].join(', ')}`).toBeTruthy()
    expect(isSqlite(collection!)).toBe(true)
    expect(collection!.includes(Buffer.from(`${marker} canal was dug in 1802`))).toBe(true)
  })
})
