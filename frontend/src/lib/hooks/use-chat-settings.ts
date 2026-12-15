import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import {
  ChatPresetInput,
  chatSettingsApi,
  ChatSettingsUpdate,
  NotebookChatOptions,
  RoutePreviewRequest,
  RoutingSettingsUpdate,
  VisionOverrides,
} from '@/lib/api/chat-settings'
import { useToast } from '@/lib/hooks/use-toast'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getApiErrorMessage } from '@/lib/utils/error-handler'

export const CHAT_SETTINGS_QUERY_KEYS = {
  // Defaults, notebook options and presets all feed a notebook's effective
  // settings, so a change to any of them invalidates the whole group.
  all: ['chat-settings'] as const,
  defaults: ['chat-settings', 'defaults'] as const,
  notebook: (notebookId: string) => ['chat-settings', 'notebook', notebookId] as const,
  presets: ['chat-settings', 'presets'] as const,
  routing: ['chat-routing'] as const,
  vision: ['chat-vision-overrides'] as const,
}

function useErrorToast() {
  const { toast } = useToast()
  const { t } = useTranslation()
  return (error: unknown) =>
    toast({
      title: t('common.error'),
      description: getApiErrorMessage(error, (key) => t(key), 'common.error'),
      variant: 'destructive',
    })
}

/** Default answer settings for every notebook and Library Chat. */
export function useChatSettings(enabled = true) {
  return useQuery({
    queryKey: CHAT_SETTINGS_QUERY_KEYS.defaults,
    queryFn: () => chatSettingsApi.getDefaults(),
    enabled,
  })
}

export function useUpdateChatSettings() {
  const queryClient = useQueryClient()
  const { toast } = useToast()
  const { t } = useTranslation()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: (data: ChatSettingsUpdate) => chatSettingsApi.updateDefaults(data),
    onSuccess: (settings) => {
      queryClient.setQueryData(CHAT_SETTINGS_QUERY_KEYS.defaults, settings)
      queryClient.invalidateQueries({ queryKey: CHAT_SETTINGS_QUERY_KEYS.all })
      toast({ title: t('chatFeatures.notebookSettings.saved') })
    },
    onError,
  })
}

/** A notebook's own options and the settings its chat turns use. */
export function useNotebookChatSettings(notebookId: string, enabled = true) {
  return useQuery({
    queryKey: CHAT_SETTINGS_QUERY_KEYS.notebook(notebookId),
    queryFn: () => chatSettingsApi.getNotebook(notebookId),
    enabled: enabled && !!notebookId,
  })
}

export function useUpdateNotebookChatSettings(notebookId: string) {
  const queryClient = useQueryClient()
  const { toast } = useToast()
  const { t } = useTranslation()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: (data: NotebookChatOptions) => chatSettingsApi.updateNotebook(notebookId, data),
    onSuccess: (result) => {
      queryClient.setQueryData(CHAT_SETTINGS_QUERY_KEYS.notebook(notebookId), result)
      toast({ title: t('chatFeatures.notebookSettings.saved') })
    },
    onError,
  })
}

export function useChatPresets(enabled = true) {
  return useQuery({
    queryKey: CHAT_SETTINGS_QUERY_KEYS.presets,
    queryFn: () => chatSettingsApi.listPresets(),
    enabled,
  })
}

export function useCreateChatPreset() {
  const queryClient = useQueryClient()
  const { toast } = useToast()
  const { t } = useTranslation()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: (data: ChatPresetInput) => chatSettingsApi.createPreset(data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: CHAT_SETTINGS_QUERY_KEYS.all })
      toast({ title: t('chatFeatures.notebookSettings.presetSaved') })
    },
    onError,
  })
}

export function useUpdateChatPreset() {
  const queryClient = useQueryClient()
  const { toast } = useToast()
  const { t } = useTranslation()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: ChatPresetInput }) =>
      chatSettingsApi.updatePreset(id, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: CHAT_SETTINGS_QUERY_KEYS.all })
      toast({ title: t('chatFeatures.notebookSettings.presetSaved') })
    },
    onError,
  })
}

export function useDeleteChatPreset() {
  const queryClient = useQueryClient()
  const { toast } = useToast()
  const { t } = useTranslation()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: (id: string) => chatSettingsApi.deletePreset(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: CHAT_SETTINGS_QUERY_KEYS.all })
      toast({ title: t('chatFeatures.notebookSettings.presetDeleted') })
    },
    onError,
  })
}

export function useChatRouting() {
  return useQuery({
    queryKey: CHAT_SETTINGS_QUERY_KEYS.routing,
    queryFn: () => chatSettingsApi.getRouting(),
  })
}

export function useUpdateChatRouting() {
  const queryClient = useQueryClient()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: (data: RoutingSettingsUpdate) => chatSettingsApi.updateRouting(data),
    onSuccess: (settings) => {
      queryClient.setQueryData(CHAT_SETTINGS_QUERY_KEYS.routing, settings)
    },
    onError,
  })
}

/** "Test the router": what routing would choose for a question. */
export function usePreviewChatRouting() {
  const onError = useErrorToast()
  return useMutation({
    mutationFn: (data: RoutePreviewRequest) => chatSettingsApi.previewRouting(data),
    onError,
  })
}

export function useVisionOverrides() {
  return useQuery({
    queryKey: CHAT_SETTINGS_QUERY_KEYS.vision,
    queryFn: () => chatSettingsApi.getVisionOverrides(),
  })
}

export function useUpdateVisionOverrides() {
  const queryClient = useQueryClient()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: (models: VisionOverrides) => chatSettingsApi.updateVisionOverrides(models),
    onSuccess: (models) => {
      queryClient.setQueryData(CHAT_SETTINGS_QUERY_KEYS.vision, models)
    },
    onError,
  })
}
