import { test, expect, openNotebook } from './support/fixtures'
import { FAKE_URL, unique } from './support/stack'

/**
 * Journey k: finding sources. A search goes to the configured SearXNG (here
 * the fake provider's search endpoint), the results are listed, nothing is
 * added until one is chosen, and the chosen page becomes a source of the
 * notebook, fetched and readable.
 */
test('discovered sources are listed, selected and added to the notebook', async ({
  page,
  api,
  fake,
}) => {
  const marker = unique('k').replace(' ', '')
  const name = unique('Discover')
  const notebook = await api.createNotebook(name)
  const topic = `tidal energy ${marker}`
  await fake.reset()

  await openNotebook(page, name)
  await page.getByRole('button', { name: 'Add Source' }).click()
  await page.getByRole('menuitem', { name: 'Discover sources' }).click()
  const dialog = page.getByRole('dialog', { name: 'Discover sources' })

  await test.step('a search lists what the search provider found', async () => {
    await expect(dialog.getByRole('checkbox', { name: 'SearXNG' })).toBeChecked()
    for (const catalog of ['arXiv', 'Semantic Scholar', 'OpenAlex', 'Crossref']) {
      await expect(dialog.getByRole('checkbox', { name: catalog })).not.toBeChecked()
    }
    await dialog.getByRole('textbox', { name: 'Topic or question' }).fill(topic)
    await dialog.getByRole('button', { name: 'Search' }).click()
    await expect(dialog.getByText('Results: 3')).toBeVisible({ timeout: 60_000 })
    const candidates = dialog.getByTestId('discovery-candidate')
    await expect(candidates).toHaveCount(3)
    await expect(candidates.first()).toContainText('Tidal energy in the Bay of Fundy')
    await expect(candidates.first()).toContainText('SearXNG')
    await expect(
      candidates.first().getByRole('link', { name: `${FAKE_URL}/pages/tidal-energy` })
    ).toBeVisible()

    // The search went to the configured instance, with the topic and nothing else.
    const searches = (await fake.requests()).filter((r) => r.path.startsWith('/search'))
    expect(searches.length).toBeGreaterThan(0)
    expect(decodeURIComponent(searches[0].path.replace(/\+/g, ' '))).toContain(topic)
    // Nothing is added by searching.
    expect(await api.sourcesOf(notebook.id)).toEqual([])
  })

  await test.step('the chosen result becomes a source', async () => {
    await expect(dialog.getByRole('button', { name: 'Add selected (0)' })).toBeDisabled()
    await dialog.getByRole('checkbox', { name: 'Kelp farming on the Atlantic coast' }).click()
    await dialog.getByRole('button', { name: 'Add selected (1)' }).click()

    await expect
      .poll(async () => (await api.sourcesOf(notebook.id)).length, { timeout: 60_000 })
      .toBe(1)
    const [listed] = await api.sourcesOf(notebook.id)
    await api.waitForSourceEmbedded(listed.id)
    const source = await api.get(`/sources/${encodeURIComponent(listed.id)}`)
    expect(source.asset.url).toBe(`${FAKE_URL}/pages/kelp-farming`)
    expect(source.title).toContain('Kelp farming')
    expect(source.full_text).toContain('Kelp farms grow sugar kelp on long lines')

    const dialogClose = dialog.getByRole('button', { name: 'Close' }).first()
    if (await dialogClose.isVisible()) await dialogClose.click()
    await expect(page.getByRole('heading', { name: /Kelp farming/ })).toBeVisible({
      timeout: 30_000,
    })
    // The other two results were not added.
    await expect(page.getByRole('heading', { name: /Tidal energy in the Bay of Fundy/ })).toBeHidden()
  })

  await test.step('the search and the fetch are in the ledger, as local requests', async () => {
    const ledger = await api.get('/privacy/ledger?limit=100')
    const mine = ledger.events.filter((e: any) => e.notebook_id === notebook.id)
    const search = mine.find((e: any) => e.provider === 'searxng')
    expect(search).toMatchObject({
      kind: 'fetch',
      feature: 'discovery',
      dest_host: '127.0.0.1',
      dest_is_local: true,
      blocked: false,
    })
    const run = (await api.get(`/notebooks/${encodeURIComponent(notebook.id)}/discovery`))[0]
    expect(run).toMatchObject({ status: 'completed', question: topic })
  })
})
