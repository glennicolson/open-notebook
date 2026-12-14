import { test, expect, openNotebook } from './support/fixtures'
import { unique } from './support/stack'

/**
 * Journey e: organising and working across notebooks. A notebook is tagged and
 * found by its tag; a library chat over two notebooks answers from the second
 * one, with a citation that is verified and opens the passage; then notebook B
 * is merged into A and everything B had ends up in A.
 */
test('tags, library chat across notebooks, and merging a notebook', async ({ page, api }) => {
  const marker = unique('e').replace(' ', '')
  const nameA = unique('Harbour')
  const nameB = unique('Orchard')
  const a = await api.createNotebook(nameA)
  const b = await api.createNotebook(nameB)
  const sourceA = await api.createTextSource(
    a.id,
    `Harbour log ${marker}`,
    `The harbour ${marker} is dredged every spring by the dredger Marlin. ` +
      'Dredging keeps the shipping channel nine metres deep.'
  )
  const sourceB = await api.createTextSource(
    b.id,
    `Orchard notes ${marker}`,
    `The orchard ${marker} grows forty apple varieties on its south slope. ` +
      'The cider press runs every October.'
  )
  // Something generated in B, to see that a merge carries it along.
  const artifact = await api.post('/artifacts', { notebook_id: b.id, type_id: 'mind_map' })
  await expect
    .poll(async () => (await api.get(`/artifacts/${encodeURIComponent(artifact.id)}`)).status)
    .toBe('completed')

  const tag = `shore-${marker}`.toLowerCase()

  await test.step('a notebook is tagged and found by its tag', async () => {
    await openNotebook(page, nameA)
    await page.getByRole('button', { name: 'Actions' }).first().click()
    await page.getByRole('menuitem', { name: 'Edit tags' }).click()
    const dialog = page.getByRole('dialog', { name: 'Edit tags' })
    await dialog.getByRole('textbox', { name: 'Add a tag' }).fill(tag)
    await dialog.getByRole('button', { name: 'Add', exact: true }).click()
    await dialog.getByRole('button', { name: 'Save' }).click()
    await expect(dialog).toBeHidden()

    await page.goto('/notebooks')
    await expect(page.getByRole('link', { name: nameB, exact: true })).toBeVisible()
    await page.getByRole('combobox', { name: 'Filter by tag' }).click()
    await page.getByRole('option', { name: tag }).click()
    await expect(page.getByRole('link', { name: nameA, exact: true })).toBeVisible()
    await expect(page.getByRole('link', { name: nameB, exact: true })).toBeHidden()

    const assignments = await api.get('/tags/assignments?type=notebook')
    expect(assignments[a.id]).toEqual([tag])
    expect(assignments[b.id]).toBeUndefined()
  })

  const question = `How many apple varieties does the orchard ${marker} grow?`
  let sessionId = ''

  await test.step('a library chat over both notebooks answers from the second', async () => {
    await page.goto('/library-chat')
    await page.getByRole('button', { name: 'New chat' }).click()
    const dialog = page.getByRole('dialog', { name: 'New library chat' })
    await dialog.getByRole('textbox', { name: 'Title' }).fill(`Shore ${marker}`)
    await dialog.getByRole('radio', { name: 'Selected notebooks' }).click()
    await dialog.getByRole('checkbox', { name: nameA }).click()
    await dialog.getByRole('checkbox', { name: nameB }).click()
    await dialog.getByRole('button', { name: 'Start chat' }).click()
    await expect(dialog).toBeHidden()
    await expect(page.getByText('Library chat · Notebooks: 2')).toBeVisible()

    await page.getByPlaceholder(/Ask anything about your sources/).fill(question)
    await page.getByRole('button', { name: 'Send message' }).click()
    await expect(
      page.getByText(`The orchard ${marker} grows forty apple varieties on its south slope.`)
    ).toBeVisible()

    const sessions = await api.get('/library-chat/sessions')
    const session = sessions.find((s: { title: string }) => s.title === `Shore ${marker}`)
    expect(session.scope).toMatchObject({ kind: 'notebooks', notebook_ids: [a.id, b.id] })
    sessionId = session.id
    const stored = await api.get(`/library-chat/sessions/${encodeURIComponent(sessionId)}`)
    expect(stored.messages.map((m: { type: string }) => m.type)).toEqual(['human', 'ai'])
    // The answer cites the source that lives in the second notebook only.
    expect(stored.messages[1].content).toContain(`[${sourceB}]`)
    expect(stored.messages[1].content).not.toContain(sourceA)
  })

  await test.step('its citation is verified against the retrieved passage', async () => {
    const chip = page.getByRole('button', { name: /^1 Verified/ })
    await expect(chip).toBeVisible()
    await expect(page.getByTestId('citation-summary')).toHaveText(
      '1 of 1 cited statements verified'
    )
    await expect
      .poll(async () => {
        const stored = await api.get(
          `/citations/verifications?session_id=${encodeURIComponent(sessionId)}`
        )
        return stored.map((v: any) => v.result.summary.supported)
      })
      .toEqual([1])

    await chip.click()
    const viewer = page.getByRole('dialog')
    await expect(viewer.locator('mark')).toContainText('forty apple varieties')
    await page.keyboard.press('Escape')
    await expect(viewer).toBeHidden()
  })

  await test.step('merging B into A moves its sources and what was generated', async () => {
    await openNotebook(page, nameA)
    await page.getByRole('button', { name: 'Actions' }).first().click()
    await page.getByRole('menuitem', { name: /^Merge another notebook/ }).click()
    const dialog = page.getByRole('dialog', { name: 'Merge another notebook into this one' })
    await dialog.getByRole('combobox', { name: 'Notebook to merge in' }).click()
    await page.getByRole('option', { name: nameB }).click()
    await dialog.getByRole('checkbox', { name: 'Delete the other notebook after merging' }).click()
    await dialog.getByRole('button', { name: 'Merge', exact: true }).click()
    await expect(dialog).toBeHidden()

    await expect(page.getByText(`Orchard notes ${marker}`)).toBeVisible()
    await expect(page.getByText(`Harbour log ${marker}`)).toBeVisible()

    const merged = (await api.sourcesOf(a.id)).map((s) => s.id).sort()
    expect(merged).toEqual([sourceA, sourceB].sort())
    expect((await api.raw('GET', `/notebooks/${encodeURIComponent(b.id)}`)).status()).toBe(404)
    const artifacts = await api.get(`/artifacts?notebook_id=${encodeURIComponent(a.id)}`)
    expect(artifacts.map((x: { id: string }) => x.id)).toEqual([artifact.id])

    await page.getByRole('tab', { name: 'Studio' }).click()
    await expect(page.getByRole('button', { name: /^Mind map/ })).toBeVisible()
    await page.goto('/notebooks')
    await expect(page.getByRole('link', { name: nameB, exact: true })).toBeHidden()
  })
})
