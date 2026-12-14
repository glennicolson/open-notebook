import { test, expect } from './support/fixtures'
import { unique } from './support/stack'

/**
 * Journey c: the Ask and Search page. Text search and vector search both find
 * the source, and Ask answers from it with a verified citation.
 */
test('ask and search: text search, vector search and Ask find the source', async ({
  page,
  api,
}) => {
  const marker = unique('Quillon').replace(' ', '')
  const notebookName = unique('Search')
  const notebook = await api.createNotebook(notebookName)
  const sourceTitle = unique('Glacier survey')
  const sourceId = await api.createTextSource(
    notebook.id,
    sourceTitle,
    `The ${marker} glacier retreats eleven metres every summer. ` +
      'Surveyors plant bamboo stakes along its tongue each spring.'
  )

  await page.goto('/search')
  await page.getByRole('tab', { name: 'Search', exact: true }).click()
  const panel = page.getByRole('tabpanel', { name: 'Search' })

  // Limit the search to this test's notebook: the database is shared with
  // the other journeys and with earlier runs.
  const scope = panel.getByTestId('notebook-scope')
  await scope.getByRole('button', { name: /Notebooks/ }).click()
  await scope.getByText(notebookName, { exact: true }).click()
  await expect(scope.getByText('1 selected')).toBeVisible()

  await test.step('text search returns the source', async () => {
    await panel.getByPlaceholder('Enter search query...').fill(marker)
    await panel.getByRole('button', { name: 'Search knowledge base' }).click()
    await expect(panel.getByRole('heading', { name: '1 result found' })).toBeVisible()
    await expect(panel.getByRole('button', { name: sourceTitle })).toBeVisible()
    const found = await api.post('/search', {
      query: marker,
      type: 'text',
      limit: 10,
      notebook_ids: [notebook.id],
    })
    expect(found.results.map((r: { parent_id: string }) => r.parent_id)).toContain(sourceId)
  })

  await test.step('vector search returns the source', async () => {
    await panel.getByRole('radio', { name: 'Vector Search' }).click()
    await panel
      .getByPlaceholder('Enter search query...')
      .fill(`${marker} glacier retreats eleven metres`)
    await panel.getByRole('button', { name: 'Search knowledge base' }).click()
    await expect(panel.getByText('Vector Search').last()).toBeVisible()
    await expect(panel.getByRole('button', { name: sourceTitle })).toBeVisible()
    await panel.getByRole('button', { name: 'Matches (1)' }).click()
    await expect(panel.getByText(/retreats eleven metres every summer/).first()).toBeVisible()
    const found = await api.post('/search', {
      query: `${marker} glacier retreats eleven metres`,
      type: 'vector',
      limit: 10,
      notebook_ids: [notebook.id],
    })
    expect(found.results[0].parent_id).toBe(sourceId)
    expect(found.results[0].similarity).toBeGreaterThan(0.5)
  })

  await test.step('Ask answers from the source and cites it', async () => {
    await page.getByRole('tab', { name: 'Ask (beta)' }).click()
    const ask = page.getByRole('tabpanel', { name: 'Ask (beta)' })
    const askScope = ask.getByTestId('notebook-scope')
    await askScope.getByRole('button', { name: /Notebooks/ }).click()
    await askScope.getByText(notebookName, { exact: true }).click()
    await ask
      .getByPlaceholder('Enter your question...')
      .fill(`How many metres does the ${marker} glacier retreat every summer?`)
    await ask.getByRole('button', { name: 'Ask', exact: true }).click()
    const answer = ask.getByRole('region', { name: 'Ask Response' })
    await expect(answer.getByText(/glacier retreats eleven metres every summer/)).toBeVisible()
    await expect(
      answer.getByRole('button', { name: /Verified: the cited passage supports this statement/ })
    ).toBeVisible()
  })
})
