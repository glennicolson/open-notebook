import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

import { TelegramUserLinks } from './TelegramUserLinks'
import type { TelegramSettings } from '@/lib/api/telegram'

// useTranslation is mocked globally in setup.ts (t returns the key string)

const state = vi.hoisted(() => ({
  link: vi.fn(),
  unlink: vi.fn(),
  users: [] as Array<Record<string, unknown>>,
}))

vi.mock('@/lib/hooks/use-telegram', () => ({
  useLinkTelegramUser: () => ({ mutate: state.link, isPending: false }),
  useUnlinkTelegramUser: () => ({ mutate: state.unlink, isPending: false }),
}))

vi.mock('@/lib/hooks/use-accounts', () => ({
  useUsers: () => ({ data: state.users, isLoading: false }),
}))

const base = {
  enabled: true,
  has_token: true,
  token_hint: 'abcd',
  bot_username: 'test_bot',
  allowed_user_ids: [11, 12],
  default_notebook_id: null,
  answer_scope: 'library',
  last_poll: null,
  last_error: null,
} as unknown as TelegramSettings

describe('TelegramUserLinks', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    state.users = [
      { id: 'user:ann', username: 'ann', display_name: 'Ann', disabled: false },
      { id: 'user:bob', username: 'bob', display_name: '', disabled: true },
    ]
  })

  it('shows each allowed id, its link and who is refused', () => {
    render(
      <TelegramUserLinks
        settings={{
          ...base,
          user_links: [
            { telegram_id: 12, user_id: 'user:bob', username: 'bob', display_name: 'Bob', disabled: true },
          ],
        }}
      />
    )
    expect(screen.getAllByText('collab.jobs.telegramLinks.telegramId')).toHaveLength(2)
    expect(screen.getByText('collab.jobs.telegramLinks.notLinked')).toBeTruthy()
    expect(screen.getByText('collab.jobs.telegramLinks.disabled')).toBeTruthy()
  })

  it('removes a link', () => {
    render(
      <TelegramUserLinks
        settings={{
          ...base,
          user_links: [
            { telegram_id: 11, user_id: 'user:ann', username: 'ann', display_name: 'Ann', disabled: false },
          ],
        }}
      />
    )
    fireEvent.click(screen.getByRole('button', { name: /collab.jobs.telegramLinks.unlink/ }))
    expect(state.unlink).toHaveBeenCalledWith(11)
  })

  it('explains that without accounts the bot acts for the instance', () => {
    state.users = []
    render(<TelegramUserLinks settings={base} />)
    expect(screen.getByText('collab.jobs.telegramLinks.noAccounts')).toBeTruthy()
  })

  it('asks for allow-listed ids first', () => {
    render(<TelegramUserLinks settings={{ ...base, allowed_user_ids: [] }} />)
    expect(screen.getByText('collab.jobs.telegramLinks.noAllowed')).toBeTruthy()
  })
})
