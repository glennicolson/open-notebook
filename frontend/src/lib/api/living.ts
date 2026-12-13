import apiClient from './client'
import {
  AddCandidatesResult,
  Briefing,
  BriefingInput,
  DiscoveryProvider,
  DiscoveryRun,
  DiscoverySettings,
  PodcastFeed,
  Watcher,
  WatcherInput,
  WatcherOptions,
} from '@/lib/types/living'

const enc = encodeURIComponent

export const podcastFeedsApi = {
  list: async () => (await apiClient.get<PodcastFeed[]>('/podcasts/feeds')).data,
  // Creates the feed, or replaces its link when it already exists.
  create: async (notebookId?: string | null) =>
    (await apiClient.post<PodcastFeed>('/podcasts/feeds', { notebook_id: notebookId ?? null })).data,
  rotate: async (feedId: string) =>
    (await apiClient.post<PodcastFeed>(`/podcasts/feeds/${enc(feedId)}/rotate`)).data,
  revoke: async (feedId: string) => {
    await apiClient.delete(`/podcasts/feeds/${enc(feedId)}`)
  },
}

export const watchersApi = {
  options: async () => (await apiClient.get<WatcherOptions>('/watchers/options')).data,
  list: async (notebookId: string) =>
    (await apiClient.get<Watcher[]>(`/notebooks/${enc(notebookId)}/watchers`)).data,
  create: async (notebookId: string, payload: WatcherInput) =>
    (await apiClient.post<Watcher>(`/notebooks/${enc(notebookId)}/watchers`, payload)).data,
  update: async (watcherId: string, payload: Partial<WatcherInput>) =>
    (await apiClient.put<Watcher>(`/watchers/${enc(watcherId)}`, payload)).data,
  pause: async (watcherId: string) =>
    (await apiClient.post<Watcher>(`/watchers/${enc(watcherId)}/pause`)).data,
  resume: async (watcherId: string) =>
    (await apiClient.post<Watcher>(`/watchers/${enc(watcherId)}/resume`)).data,
  run: async (watcherId: string) =>
    (await apiClient.post<{ command_id?: string | null }>(`/watchers/${enc(watcherId)}/run`)).data,
  remove: async (watcherId: string) => {
    await apiClient.delete(`/watchers/${enc(watcherId)}`)
  },
}

export const briefingApi = {
  get: async (notebookId: string) =>
    (await apiClient.get<Briefing>(`/notebooks/${enc(notebookId)}/briefing`)).data,
  update: async (notebookId: string, payload: BriefingInput) =>
    (await apiClient.put<Briefing>(`/notebooks/${enc(notebookId)}/briefing`, payload)).data,
  run: async (notebookId: string) =>
    (
      await apiClient.post<{ command_id?: string | null }>(
        `/notebooks/${enc(notebookId)}/briefing/run`
      )
    ).data,
}

export const discoveryApi = {
  providers: async () => (await apiClient.get<DiscoveryProvider[]>('/discovery/providers')).data,
  getSettings: async () => (await apiClient.get<DiscoverySettings>('/discovery/settings')).data,
  updateSettings: async (payload: Partial<DiscoverySettings>) =>
    (await apiClient.put<DiscoverySettings>('/discovery/settings', payload)).data,
  start: async (
    notebookId: string,
    payload: { question: string; providers: string[]; suggest_queries: boolean }
  ) => (await apiClient.post<DiscoveryRun>(`/notebooks/${enc(notebookId)}/discovery`, payload)).data,
  listRuns: async (notebookId: string) =>
    (await apiClient.get<DiscoveryRun[]>(`/notebooks/${enc(notebookId)}/discovery`)).data,
  getRun: async (runId: string) =>
    (await apiClient.get<DiscoveryRun>(`/discovery/runs/${enc(runId)}`)).data,
  deleteRun: async (runId: string) => {
    await apiClient.delete(`/discovery/runs/${enc(runId)}`)
  },
  addCandidates: async (runId: string, urls: string[], writeReport: boolean) =>
    (
      await apiClient.post<AddCandidatesResult>(`/discovery/runs/${enc(runId)}/add`, {
        urls,
        write_report: writeReport,
      })
    ).data,
}
