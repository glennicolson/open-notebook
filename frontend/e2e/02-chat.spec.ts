import { test, expect, askInChat, openNotebook } from './support/fixtures'
import { unique } from './support/stack'

/**
 * Journey b: notebook chat. The answer streams in, its citation is verified
 * against the source, the citation opens the source at the supporting
 * passage, and the conversation survives a reload (it lives in SurrealDB).
 */
test('chat: streamed answer with a verified citation that opens the passage', async ({
  page,
  api,
}) => {
  const notebookName = unique('Chat')
  const marker = unique('Halden')
  const notebook = await api.createNotebook(notebookName)
  const passage = `The ${marker} observatory keeps its mirror at four degrees Celsius.`
  const sourceId = await api.createTextSource(
    notebook.id,
    unique('Observatory log'),
    `The ${marker} observatory opened in 1931 on a basalt ridge. ${passage} ` +
      'Visitors may only enter the dome after sunset.'
  )
  const question = `What temperature is the ${marker} mirror kept at?`

  await openNotebook(page, notebookName)

  await test.step('the answer streams in', async () => {
    const streamed = page.waitForResponse(
      (response) => response.url().includes('/api/chat/execute/stream') && response.ok()
    )
    await askInChat(page, question)
    const response = await streamed
    expect(response.headers()['content-type']).toContain('text/event-stream')
    await expect(page.getByText(passage)).toBeVisible()
  })

  await test.step('the citation is verified as supported', async () => {
    await expect(
      page.getByRole('button', { name: /Verified: the cited passage supports this statement/ })
    ).toBeVisible()
    await expect(page.getByTestId('citation-summary')).toContainText(
      '1 of 1 cited statements verified'
    )
  })

  await test.step('the conversation and its verification are stored', async () => {
    const sessions = await api.get(`/chat/sessions?notebook_id=${encodeURIComponent(notebook.id)}`)
    expect(sessions).toHaveLength(1)
    const session = await api.get(`/chat/sessions/${encodeURIComponent(sessions[0].id)}`)
    const contents = session.messages.map((m: { content: string }) => m.content)
    expect(contents[0]).toBe(question)
    expect(contents[1]).toContain(`[${sourceId}]`)
    const stored = await api.get(
      `/citations/verifications?session_id=${encodeURIComponent(sessions[0].id)}`
    )
    expect(stored).toHaveLength(1)
    expect(stored[0].result.summary.supported).toBe(1)
  })

  await test.step('clicking the citation opens the source at the passage', async () => {
    await page
      .getByRole('button', { name: /Verified: the cited passage supports this statement/ })
      .click()
    const dialog = page.getByRole('dialog')
    await expect(dialog).toBeVisible()
    const mark = dialog.locator('mark')
    await expect(mark.first()).toBeVisible()
    await expect(mark.first()).toContainText('four degrees Celsius')
    await page.keyboard.press('Escape')
    await expect(dialog).toBeHidden()
  })

  await test.step('the history survives a reload', async () => {
    await page.reload()
    await expect(page.getByText(question, { exact: true })).toBeVisible()
    await expect(page.getByText(passage)).toBeVisible()
    await expect(
      page.getByRole('button', { name: /Verified: the cited passage supports this statement/ })
    ).toBeVisible()
  })
})
