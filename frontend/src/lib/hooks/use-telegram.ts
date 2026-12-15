import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { telegramApi, TelegramSettings, TelegramSettingsUpdate } from '@/lib/api/telegram'
import { useToast } from '@/lib/hooks/use-toast'
import { useTranslation } from '@/lib/hooks/use-translation'
import { useErrorToast } from '@/lib/hooks/use-widgets'

export const TELEGRAM_QUERY_KEYS = {
  settings: ['telegram', 'settings'] as const,
}

export function useTelegramSettings() {
  return useQuery({ queryKey: TELEGRAM_QUERY_KEYS.settings, queryFn: telegramApi.getSettings })
}

function useSettingsMutation<Variables>(
  mutationFn: (variables: Variables) => Promise<TelegramSettings>,
  successKey: string,
  failureKey: string
) {
  const queryClient = useQueryClient()
  const { toast } = useToast()
  const { t } = useTranslation()
  const showError = useErrorToast()
  return useMutation({
    mutationFn,
    onSuccess: (data) => {
      queryClient.setQueryData(TELEGRAM_QUERY_KEYS.settings, data)
      toast({ title: t('common.success'), description: t(successKey) })
    },
    onError: (error) => showError(error, failureKey),
  })
}

export function useUpdateTelegramSettings() {
  return useSettingsMutation(
    (payload: TelegramSettingsUpdate) => telegramApi.updateSettings(payload),
    'clients.telegram.saved',
    'clients.telegram.saveFailed'
  )
}

export function useSetTelegramToken() {
  return useSettingsMutation(
    (token: string) => telegramApi.setToken(token),
    'clients.telegram.tokenSaved',
    'clients.telegram.tokenSaveFailed'
  )
}

export function useClearTelegramToken() {
  return useSettingsMutation(
    () => telegramApi.clearToken(),
    'clients.telegram.tokenCleared',
    'clients.telegram.tokenClearFailed'
  )
}

/** Checks the stored token with Telegram; refreshes the settings (bot name). */
export function useTestTelegram() {
  const queryClient = useQueryClient()
  const { toast } = useToast()
  const { t } = useTranslation()
  const showError = useErrorToast()
  return useMutation({
    mutationFn: () => telegramApi.test(),
    onSuccess: (result) => {
      queryClient.invalidateQueries({ queryKey: TELEGRAM_QUERY_KEYS.settings })
      toast({
        title: t('common.success'),
        description: result.bot_username
          ? t('clients.telegram.testOk', { username: result.bot_username })
          : t('clients.telegram.testOkNoName'),
      })
    },
    onError: (error) => showError(error, 'clients.telegram.testFailed'),
  })
}

export function useLinkTelegramUser() {
  return useSettingsMutation(
    ({ telegramId, userId }: { telegramId: number; userId: string }) =>
      telegramApi.linkUser(telegramId, userId),
    'collab.jobs.telegramLinks.linked',
    'collab.jobs.telegramLinks.linkFailed'
  )
}

export function useUnlinkTelegramUser() {
  return useSettingsMutation(
    (telegramId: number) => telegramApi.unlinkUser(telegramId),
    'collab.jobs.telegramLinks.unlinked',
    'collab.jobs.telegramLinks.unlinkFailed'
  )
}
