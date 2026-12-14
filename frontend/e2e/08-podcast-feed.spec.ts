import { test, expect } from './support/fixtures'
import { EPISODE_PROFILE, SPEAKER_PROFILE, unique } from './support/stack'

/**
 * Journey h: listening outside the app. An episode is generated (outline,
 * transcript and speech all from the fake provider), a private feed link is
 * created on the Podcasts page, and a podcast app, which has no password and
 * sends no headers, gets valid RSS from it and can seek in the audio.
 */
test('a generated episode is served through a private podcast feed', async ({
  page,
  api,
  playwright,
}) => {
  const marker = unique('h').replace(' ', '')
  const episodeName = `Harbour report ${marker}`
  const notebook = await api.createNotebook(unique('Podcast'))

  const job = await api.post('/podcasts/generate', {
    episode_profile: EPISODE_PROFILE,
    speaker_profile: SPEAKER_PROFILE,
    episode_name: episodeName,
    content: `The harbour ${marker} is dredged every spring. Dredging keeps the channel deep.`,
    notebook_id: notebook.id,
  })
  await expect
    .poll(async () => (await api.get(`/podcasts/jobs/${encodeURIComponent(job.job_id)}`)).status, {
      timeout: 90_000,
    })
    .toBe('completed')
  const episodes = await api.get('/podcasts/episodes')
  const episode = episodes.find((e: { name: string }) => e.name === episodeName)
  expect(episode.audio_file).toMatch(/\.mp3$/)

  await page.goto('/podcasts')
  await expect(page.getByRole('heading', { name: episodeName })).toBeVisible()

  let feedUrl = ''
  await test.step('a feed link is created on the Podcasts page', async () => {
    await page.getByRole('button', { name: 'Subscribe in a podcast app' }).click()
    const dialog = page.getByRole('dialog', { name: 'Subscribe in a podcast app' })
    await expect(dialog.getByRole('combobox', { name: 'Episodes in this feed' })).toHaveText(
      'All episodes'
    )
    const link = dialog.getByRole('textbox', { name: 'Feed link' })
    if (!(await link.isVisible())) {
      // A feed left by an earlier run shows no link: it can only be replaced.
      const create = dialog.getByRole('button', { name: 'Create link' })
      if (await create.isVisible()) {
        await create.click()
      } else {
        await dialog.getByRole('button', { name: 'Replace link' }).click()
        await page
          .getByRole('alertdialog', { name: 'Replace the feed link?' })
          .getByRole('button', { name: 'Replace link' })
          .click()
      }
    }
    await expect(link).toHaveValue(/\/feeds\/podcast\/[A-Za-z0-9_-]{20,}\.xml$/)
    feedUrl = await link.inputValue()
    await expect(dialog.getByText('Copy the link now.')).toBeVisible()

    const feeds = await api.get('/podcasts/feeds')
    const all = feeds.find((feed: { notebook_id: string | null }) => !feed.notebook_id)
    expect(all).toBeTruthy()
    // The token itself is never stored or listed again, only a hint of it.
    expect(JSON.stringify(feeds)).not.toContain(feedUrl.split('/').pop()!.replace('.xml', ''))
    expect(all.url).toBeNull()
  })

  // What a podcast app is: no cookies, no Authorization header, another client.
  const podcastApp = await playwright.request.newContext()

  await test.step('the feed is valid RSS and lists the episode', async () => {
    const response = await podcastApp.get(feedUrl)
    expect(response.status()).toBe(200)
    expect(response.headers()['content-type']).toContain('application/rss+xml')
    const xml = await response.text()
    const parsed = await page.evaluate((text) => {
      const doc = new DOMParser().parseFromString(text, 'application/xml')
      return {
        error: doc.querySelector('parsererror')?.textContent ?? null,
        root: doc.documentElement.nodeName,
        version: doc.documentElement.getAttribute('version'),
        channelTitle: doc.querySelector('channel > title')?.textContent ?? null,
        items: [...doc.querySelectorAll('channel > item')].map((item) => ({
          title: item.querySelector('title')?.textContent ?? null,
          guid: item.querySelector('guid')?.textContent ?? null,
          pubDate: item.querySelector('pubDate')?.textContent ?? null,
          enclosure: {
            url: item.querySelector('enclosure')?.getAttribute('url') ?? null,
            type: item.querySelector('enclosure')?.getAttribute('type') ?? null,
            length: item.querySelector('enclosure')?.getAttribute('length') ?? null,
          },
        })),
      }
    }, xml)
    expect(parsed.error).toBeNull()
    expect(parsed).toMatchObject({ root: 'rss', version: '2.0', channelTitle: 'Open Notebook' })
    const item = parsed.items.find((entry) => entry.title === episodeName)
    expect(item, `items: ${parsed.items.map((entry) => entry.title).join(', ')}`).toBeTruthy()
    expect(item!.guid).toBe(episode.id)
    expect(Number.isNaN(Date.parse(item!.pubDate!))).toBe(false)
    expect(item!.enclosure.type).toBe('audio/mpeg')
    expect(item!.enclosure.url).toContain(feedUrl.replace(/\.xml$/, '/episodes/'))
    expect(Number(item!.enclosure.length)).toBeGreaterThan(1000)

    await test.step('the audio answers range requests', async () => {
      const size = Number(item!.enclosure.length)
      const head = await podcastApp.head(item!.enclosure.url!)
      expect(head.status()).toBe(200)
      expect(head.headers()['accept-ranges']).toBe('bytes')
      expect(Number(head.headers()['content-length'])).toBe(size)

      const part = await podcastApp.get(item!.enclosure.url!, { headers: { Range: 'bytes=100-299' } })
      expect(part.status()).toBe(206)
      expect(part.headers()['content-range']).toBe(`bytes 100-299/${size}`)
      expect(part.headers()['content-type']).toContain('audio/mpeg')
      expect((await part.body()).length).toBe(200)

      const whole = await podcastApp.get(item!.enclosure.url!)
      expect(whole.status()).toBe(200)
      const audio = await whole.body()
      expect(audio.length).toBe(size)
      // An MPEG audio frame header (or an ID3 tag) opens the file.
      expect(audio.subarray(0, 3).toString('latin1') === 'ID3' || (audio[0] === 0xff && (audio[1] & 0xe0) === 0xe0)).toBe(true)
    })
  })

  await test.step('a wrong link gives nothing away', async () => {
    const wrong = feedUrl.replace(/\/([A-Za-z0-9_-]{6})([A-Za-z0-9_-]+)\.xml$/, '/AAAAAA$2.xml')
    expect(wrong).not.toBe(feedUrl)
    expect((await podcastApp.get(wrong)).status()).toBe(404)
    // The feed link opens the feed and nothing else in the app.
    const origin = new URL(feedUrl).origin
    const token = feedUrl.split('/').pop()!.replace('.xml', '')
    expect((await podcastApp.get(`${origin}/feeds/podcast/${token}/episodes/nope.mp3`)).status()).toBe(404)
  })

  await test.step('a notebook feed holds only that notebook\'s episodes', async () => {
    const other = await api.createNotebook(unique('Podcast other'))
    const [mine, theirs] = await Promise.all(
      [notebook.id, other.id].map((notebook_id) => api.post('/podcasts/feeds', { notebook_id }))
    )
    expect(mine.notebook_name).toBe(notebook.name)
    const mineXml = await (await podcastApp.get(mine.url)).text()
    expect(mineXml).toContain(`<title>${episodeName}</title>`)
    expect(mineXml).toContain(`${notebook.name} · Open Notebook`)
    const theirsResponse = await podcastApp.get(theirs.url)
    expect(theirsResponse.status()).toBe(200)
    expect(await theirsResponse.text()).not.toContain(episodeName)
    // Nor does the other notebook's link reach this episode's audio.
    const key = episode.id.split(':')[1]
    expect(
      (await podcastApp.get(theirs.url.replace(/\.xml$/, `/episodes/${key}.mp3`))).status()
    ).toBe(404)
    expect((await podcastApp.get(mine.url.replace(/\.xml$/, `/episodes/${key}.mp3`))).status()).toBe(200)
  })

  await test.step('turning the feed off stops the link at once', async () => {
    const dialog = page.getByRole('dialog', { name: 'Subscribe in a podcast app' })
    await dialog.getByRole('button', { name: 'Turn off feed' }).click()
    await page
      .getByRole('alertdialog', { name: 'Turn off this feed?' })
      .getByRole('button', { name: 'Turn off feed' })
      .click()
    await expect(dialog.getByRole('button', { name: 'Create link' })).toBeVisible()
    expect((await podcastApp.get(feedUrl)).status()).toBe(404)
    const feeds = await api.get('/podcasts/feeds')
    expect(feeds.filter((feed: { notebook_id: string | null }) => !feed.notebook_id)).toEqual([])
  })

  await podcastApp.dispose()
})
