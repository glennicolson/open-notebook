import apiClient from './client'
import type { ApiRequest, ApiResponse } from './schema'

/** The bot's settings. The token is never returned, only `has_token` and a hint. */
export type TelegramSettings = ApiResponse<'TelegramSettingsResponse'>
/** Which account an allow-listed Telegram user acts as (ADR-045); `disabled`:
 * the account is disabled or gone, so the bot refuses this Telegram user. */
export type TelegramUserLink = ApiResponse<'TelegramUserLink'>
/** `default_notebook_id: ''` clears the default notebook. */
export type TelegramSettingsUpdate = ApiRequest<'TelegramSettingsUpdate'>
export type TelegramTestResult = ApiResponse<'TelegramTestResponse'>

export const telegramApi = {
  getSettings: async () => (await apiClient.get<TelegramSettings>('/telegram/settings')).data,
  updateSettings: async (payload: TelegramSettingsUpdate) =>
    (await apiClient.put<TelegramSettings>('/telegram/settings', payload)).data,
  setToken: async (token: string) =>
    (await apiClient.put<TelegramSettings>('/telegram/token', { token })).data,
  /** Forgets the token and turns the bot off. */
  clearToken: async () => (await apiClient.delete<TelegramSettings>('/telegram/token')).data,
  /** Asks Telegram who the bot is, with the stored token. */
  test: async () => (await apiClient.post<TelegramTestResult>('/telegram/test')).data,
  /** Lets an allow-listed Telegram user act as an account. */
  linkUser: async (telegramId: number, userId: string) =>
    (
      await apiClient.put<TelegramSettings>(`/telegram/links/${telegramId}`, {
        user_id: userId,
      })
    ).data,
  unlinkUser: async (telegramId: number) =>
    (await apiClient.delete<TelegramSettings>(`/telegram/links/${telegramId}`)).data,
}

/** Telegram user ids from free text: numbers separated by commas, spaces or lines. */
export function parseUserIds(text: string): number[] {
  const ids = text
    .split(/[\s,;]+/)
    .map((part) => part.trim())
    .filter((part) => /^\d+$/.test(part))
    .map(Number)
    .filter((id) => Number.isSafeInteger(id) && id > 0)
  return Array.from(new Set(ids))
}

export default telegramApi
