import apiClient from './client'
import type { ApiRequest, ApiResponse } from './schema'

// Shapes of `api/routers/chat_settings.py` and `api/routers/chat_routing.py`.

/** Default answer settings for every notebook and Library Chat. */
export type ChatSettings = ApiResponse<'ChatSettingsBody'>
export type ChatSettingsUpdate = ApiRequest<'ChatSettingsBody'>

/** A notebook's own options; a null field uses the default. */
export type NotebookChatOptions = ApiResponse<'NotebookChatOptions'>
export type NotebookChatSettings = ApiResponse<'NotebookChatSettingsResponse'>
export type EffectiveChatSettings = ApiResponse<'EffectiveChatSettings'>

export type ChatPreset = ApiResponse<'ChatPreset'>
export type ChatPresetInput = ApiRequest<'PresetInput'>

export type RoutingSettings = ApiResponse<'RoutingSettingsResponse'>
export type RoutingSettingsUpdate = ApiRequest<'RoutingSettingsUpdate'>
export type RoutePreviewRequest = ApiRequest<'RoutePreviewRequest'>
export type RoutePreview = ApiResponse<'RoutePreviewResponse'>
export type RouteDecision = ApiResponse<'RouteDecision'>

/** Model id -> whether it takes images. A model left out follows the name rules. */
export type VisionOverrides = Record<string, boolean>

export type RetrievalMode = ChatSettings['retrieval_mode']
export type Threshold = ChatSettings['threshold']
export type RerankMode = ChatSettings['rerank']

export const CHAT_INSTRUCTIONS_MAX_CHARS = 4000
export const CHAT_TOP_K_MIN = 1
export const CHAT_TOP_K_MAX = 40
export const CHAT_TOKEN_BUDGET_MIN = 1000
export const CHAT_TOKEN_BUDGET_MAX = 1_000_000

const presetPath = (id: string) => `/chat/presets/${encodeURIComponent(id)}`

export const chatSettingsApi = {
  getDefaults: async () => (await apiClient.get<ChatSettings>('/chat/settings')).data,

  updateDefaults: async (data: ChatSettingsUpdate) =>
    (await apiClient.put<ChatSettings>('/chat/settings', data)).data,

  getNotebook: async (notebookId: string) =>
    (
      await apiClient.get<NotebookChatSettings>(
        `/notebooks/${encodeURIComponent(notebookId)}/chat-settings`,
      )
    ).data,

  updateNotebook: async (notebookId: string, data: NotebookChatOptions) =>
    (
      await apiClient.put<NotebookChatSettings>(
        `/notebooks/${encodeURIComponent(notebookId)}/chat-settings`,
        data,
      )
    ).data,

  listPresets: async () => (await apiClient.get<ChatPreset[]>('/chat/presets')).data,

  createPreset: async (data: ChatPresetInput) =>
    (await apiClient.post<ChatPreset>('/chat/presets', data)).data,

  updatePreset: async (id: string, data: ChatPresetInput) =>
    (await apiClient.put<ChatPreset>(presetPath(id), data)).data,

  deletePreset: async (id: string) => {
    await apiClient.delete(presetPath(id))
  },

  getRouting: async () => (await apiClient.get<RoutingSettings>('/chat/routing')).data,

  updateRouting: async (data: RoutingSettingsUpdate) =>
    (await apiClient.put<RoutingSettings>('/chat/routing', data)).data,

  previewRouting: async (data: RoutePreviewRequest) =>
    (await apiClient.post<RoutePreview>('/chat/routing/preview', data)).data,

  getVisionOverrides: async () =>
    (await apiClient.get<{ models: VisionOverrides }>('/chat/vision-overrides')).data.models,

  updateVisionOverrides: async (models: VisionOverrides) =>
    (await apiClient.put<{ models: VisionOverrides }>('/chat/vision-overrides', { models })).data
      .models,
}
