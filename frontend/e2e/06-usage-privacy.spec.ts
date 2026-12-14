import { test, expect, openNotebook, askInChat } from './support/fixtures'
import { unique } from './support/stack'

/**
 * Journey f: what was sent where. The Usage page counts the model calls, the
 * Privacy ledger shows the (fake) provider as a local destination, chat keeps
 * working in local-only mode, and a configuration that points at a host
 * outside the machine is refused, with a message that says why, before
 * anything is sent to it.
 */

/** A documentation-only address (RFC 5737): nothing ever answers there. */
const REMOTE_HOST = '192.0.2.1'

/** Ledger entries for requests that actually left for a non-local host. */
function sentOutside(ledger: { events: any[] }): any[] {
  return ledger.events.filter((event) => event.egress && !event.blocked)
}

test.afterEach(async ({ api }) => {
  // Local-only mode is one setting for the whole stack: never leave it on.
  await api.put('/privacy/settings', { local_only_mode: false })
  const credentials = await api.get('/credentials')
  for (const credential of credentials) {
    if (String(credential.base_url || '').includes(REMOTE_HOST)) {
      await api.raw('DELETE', `/credentials/${encodeURIComponent(credential.id)}`)
    }
  }
})

test('usage, the privacy ledger and local-only mode', async ({ page, api, fake }) => {
  const marker = unique('f').replace(' ', '')
  const name = unique('Ledger')
  const notebook = await api.createNotebook(name)
  await api.createTextSource(
    notebook.id,
    `Tide tables ${marker}`,
    `The spring tide ${marker} at the harbour mouth reaches six metres.`
  )

  await test.step('a chat is counted on the Usage page', async () => {
    await openNotebook(page, name)
    await askInChat(page, `How high is the spring tide ${marker}?`)
    await expect(
      page.getByText(`The spring tide ${marker} at the harbour mouth reaches six metres.`).last()
    ).toBeVisible()

    const chatCalls = (await api.usageEvents('feature=chat&limit=200')).filter(
      (event) => event.notebook_id === notebook.id
    )
    expect(chatCalls.length).toBeGreaterThan(0)
    expect(chatCalls[0]).toMatchObject({ kind: 'llm', model: 'fake-chat', success: true })

    await page.goto('/usage')
    await expect(page.getByRole('heading', { name: 'Usage', level: 1 })).toBeVisible()
    const chatRow = page.getByRole('row', { name: /fake-chat Language model/ })
    await expect(chatRow).toBeVisible()
    expect(Number((await chatRow.getByRole('cell').nth(2).innerText()).replace(/,/g, ''))).toBeGreaterThan(0)
    await expect(page.getByRole('row', { name: /fake-embedding Embedding/ })).toBeVisible()
  })

  await test.step('the ledger lists the provider as a local destination', async () => {
    await page.goto('/privacy')
    await expect(page.getByTestId('privacy-summary')).toContainText(
      'nothing was sent outside this machine'
    )
    const host = page.getByRole('row', { name: /^127\.0\.0\.1 Local .*openai-compatible/ })
    await expect(host).toBeVisible()
    await expect(
      page.getByRole('row', { name: /Language model chat openai-compatible fake-chat 127\.0\.0\.1 Local/ }).first()
    ).toBeVisible()

    const ledger = await api.get('/privacy/ledger?limit=200')
    expect(ledger.events.length).toBeGreaterThan(0)
    const mine = ledger.events.filter((e: any) => e.notebook_id === notebook.id)
    expect(mine.length).toBeGreaterThan(0)
    for (const event of mine) {
      expect(event).toMatchObject({ dest_host: '127.0.0.1', dest_is_local: true, blocked: false })
    }
    expect(sentOutside(await api.get('/privacy/ledger?destination=external&limit=200'))).toEqual([])
  })

  await test.step('local-only mode is switched on, and chat still works', async () => {
    await expect(page.getByTestId('local-only-state')).toHaveText('Off')
    await page
      .getByRole('checkbox', { name: /Only use models and services on this machine/ })
      .click()
    // The switch takes effect at once; "Save" is for the recording settings.
    await expect(page.getByTestId('local-only-state')).toHaveText('On')
    await expect(page.getByRole('link', { name: /^Local-only mode is on/ })).toBeVisible()
    await expect.poll(async () => (await api.get('/privacy/status')).local_only).toBe(true)

    await openNotebook(page, name)
    await askInChat(page, `What reaches six metres ${marker}?`)
    await expect(
      page.getByText(`The spring tide ${marker} at the harbour mouth reaches six metres.`)
    ).toHaveCount(2)
  })

  await test.step('a configuration on a remote host is refused, and says why', async () => {
    await fake.reset()
    const configName = `Remote ${marker}`
    await page.goto('/settings/models')
    // The first card is "OpenAI Compatible", the provider the stack uses.
    await page.getByRole('button', { name: 'Add Configuration' }).first().click()
    const dialog = page.getByRole('dialog', { name: 'Add Configuration' })
    await dialog.getByRole('textbox', { name: 'Configuration Name' }).fill(configName)
    await dialog.getByRole('textbox', { name: 'API Key (Optional)' }).fill('e2e-not-a-real-key')
    await dialog.getByRole('textbox', { name: 'Base URL' }).fill(`http://${REMOTE_HOST}/v1`)
    await dialog.getByRole('button', { name: 'Add Configuration' }).click()
    await expect(dialog).toBeHidden()

    const item = page.getByTestId('credential-item').filter({ hasText: configName })
    const started = Date.now()
    await item.getByRole('button', { name: 'Test', exact: true }).click()
    const refusal = page
      .getByText(
        `Local-only mode is on: the connection test for 'openai_compatible' would send data to '${REMOTE_HOST}', which is not a local address.`,
        { exact: false }
      )
      .first()
    await expect(refusal).toBeVisible()
    await expect(refusal).toContainText('turn off local-only mode in Settings → Privacy')
    // Refused, not timed out: a connection attempt to that address hangs for
    // ten seconds before it fails.
    expect(Date.now() - started).toBeLessThan(5_000)

    const credentials = await api.get('/credentials')
    const credential = credentials.find((c: { name: string }) => c.name === configName)
    const viaApi = await api.post(`/credentials/${encodeURIComponent(credential.id)}/test`, {})
    expect(viaApi.success).toBe(false)
    expect(viaApi.message).toContain('Local-only mode is on')

    // The refusal is in the ledger as blocked, with nothing sent.
    await page.goto('/privacy')
    const blocked = page.getByRole('row', { name: new RegExp(`openai_compatible ${REMOTE_HOST.replace(/\./g, '\\.')} External .*Blocked`) })
    await expect(blocked.first()).toBeVisible()
    const ledger = await api.get('/privacy/ledger?limit=50')
    const refused = ledger.events.filter((e: any) => e.dest_host === REMOTE_HOST)
    expect(refused.length).toBeGreaterThanOrEqual(2)
    for (const event of refused) {
      expect(event).toMatchObject({ blocked: true, egress: false, bytes_sent: 0 })
    }
    expect(sentOutside(await api.get('/privacy/ledger?destination=external&limit=200'))).toEqual([])
  })
})
