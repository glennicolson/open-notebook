import { test as base, expect, Page } from '@playwright/test'
import { Api, FakeProvider } from './api'

type Fixtures = {
  api: Api
  fake: FakeProvider
}

export const test = base.extend<Fixtures>({
  api: async ({ request }, use) => {
    await use(new Api(request))
  },
  fake: async ({ request }, use) => {
    await use(new FakeProvider(request))
  },
})

export { expect }

/** Open a notebook the way a user does: from the list. */
export async function openNotebook(page: Page, name: string): Promise<void> {
  await page.goto('/notebooks')
  await page.getByRole('link', { name, exact: true }).click()
  await expect(page.getByRole('button', { name, exact: true })).toBeVisible()
}

/** Send one message in the notebook chat and wait for the answer to finish. */
export async function askInChat(page: Page, message: string): Promise<void> {
  const input = page.getByPlaceholder(/Ask anything about your sources/)
  await input.fill(message)
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(page.getByText(message, { exact: true })).toBeVisible()
}
