import apiClient from './client'
import type { ApiRequest, ApiResponse } from './schema'

// Connectors, website crawl, rich paste, Google Takeout import, image reading
// settings and re-sync of changed sources (ADR-035).

export type ConnectorType = ApiResponse<'ConnectorTypeResponse'>
export type ConnectorFieldSpec = ApiResponse<'FieldSpecResponse'>
export type Connector = ApiResponse<'ConnectorResponse'>
export type ConnectorCreate = ApiRequest<'ConnectorCreate'>
export type ConnectorUpdate = ApiRequest<'ConnectorUpdate'>
export type RemoteEntry = ApiResponse<'RemoteEntryResponse'>
export type ConnectorSync = ApiResponse<'SyncResponse'>
export type ConnectorSyncCreate = ApiRequest<'SyncCreate'>
export type CrawlRequest = ApiRequest<'CrawlRequest'>
export type PasteRequest = ApiRequest<'PasteRequest'>
export type PasteResult = ApiResponse<'PasteResponse'>
export type TakeoutResult = ApiResponse<'TakeoutResponse'>
export type ImageSettings = ApiResponse<'ImageSettingsResponse'>
export type ImageSettingsUpdate = ApiRequest<'ImageSettingsUpdate'>
export type SourceSyncStatus = ApiResponse<'SourceSyncResponse'>
export type ResyncPolicy = ApiResponse<'ResyncPolicyResponse'>
export type ResyncPolicyValue = ResyncPolicy['policy']

type CommandResult = { command_id?: string | null }

const enc = encodeURIComponent

/** The page the OAuth provider sends the browser back to (backend REDIRECT_PATH). */
export const OAUTH_CALLBACK_PATH = '/settings/connectors/oauth'

export const connectorsApi = {
  types: async () => (await apiClient.get<ConnectorType[]>('/connectors/types')).data,
  list: async () => (await apiClient.get<Connector[]>('/connectors')).data,
  create: async (payload: ConnectorCreate) =>
    (await apiClient.post<Connector>('/connectors', payload)).data,
  update: async (id: string, payload: ConnectorUpdate) =>
    (await apiClient.put<Connector>(`/connectors/${enc(id)}`, payload)).data,
  remove: async (id: string) => {
    await apiClient.delete(`/connectors/${enc(id)}`)
  },
  test: async (id: string) =>
    (await apiClient.post<{ ok: boolean; account?: string | null }>(`/connectors/${enc(id)}/test`))
      .data,
  browse: async (id: string, parent?: string | null, q?: string | null) =>
    (
      await apiClient.get<RemoteEntry[]>(`/connectors/${enc(id)}/browse`, {
        params: { parent: parent || undefined, q: q || undefined },
      })
    ).data,
  startOAuth: async (id: string, redirectUri: string) =>
    (
      await apiClient.post<{ authorization_url: string }>(`/connectors/${enc(id)}/oauth/start`, {
        redirect_uri: redirectUri,
      })
    ).data,
  completeOAuth: async (state: string, code: string) =>
    (
      await apiClient.post<ApiResponse<'OAuthCompleteResponse'>>('/connectors/oauth/complete', {
        state,
        code,
      })
    ).data,
}

export const connectorSyncsApi = {
  list: async (notebookId: string) =>
    (await apiClient.get<ConnectorSync[]>(`/notebooks/${enc(notebookId)}/connector-syncs`)).data,
  create: async (notebookId: string, payload: ConnectorSyncCreate) =>
    (
      await apiClient.post<ConnectorSync>(`/notebooks/${enc(notebookId)}/connector-syncs`, payload)
    ).data,
  run: async (syncId: string) =>
    (await apiClient.post<CommandResult>(`/connector-syncs/${enc(syncId)}/run`)).data,
  remove: async (syncId: string) => {
    await apiClient.delete(`/connector-syncs/${enc(syncId)}`)
  },
}

export const ingestionApi = {
  crawl: async (notebookId: string, payload: CrawlRequest) =>
    (await apiClient.post<CommandResult>(`/notebooks/${enc(notebookId)}/crawl`, payload)).data,
  paste: async (notebookId: string, payload: PasteRequest) =>
    (await apiClient.post<PasteResult>(`/notebooks/${enc(notebookId)}/paste`, payload)).data,
  importTakeout: async (file: File) => {
    const formData = new FormData()
    formData.append('file', file)
    return (await apiClient.post<TakeoutResult>('/import/takeout', formData)).data
  },
  imageSettings: async () =>
    (await apiClient.get<ImageSettings>('/ingestion/image-settings')).data,
  updateImageSettings: async (payload: ImageSettingsUpdate) =>
    (await apiClient.put<ImageSettings>('/ingestion/image-settings', payload)).data,
}

export const resyncApi = {
  sourceStatus: async (sourceId: string) =>
    (await apiClient.get<SourceSyncStatus>(`/sources/${enc(sourceId)}/sync`)).data,
  checkSource: async (sourceId: string) =>
    (await apiClient.post<CommandResult>(`/sources/${enc(sourceId)}/check-updates`)).data,
  checkNotebook: async (notebookId: string) =>
    (await apiClient.post<CommandResult>(`/notebooks/${enc(notebookId)}/check-updates`)).data,
  policy: async (notebookId: string) =>
    (await apiClient.get<ResyncPolicy>(`/notebooks/${enc(notebookId)}/resync-policy`)).data,
  setPolicy: async (notebookId: string, policy: ResyncPolicyValue) =>
    (
      await apiClient.put<ResyncPolicy>(`/notebooks/${enc(notebookId)}/resync-policy`, { policy })
    ).data,
}
