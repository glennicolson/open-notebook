import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { briefingApi, discoveryApi, podcastFeedsApi, watchersApi } from '@/lib/api/living'
import { QUERY_KEYS } from '@/lib/api/query-client'
import { useToast } from '@/lib/hooks/use-toast'
import { useTranslation } from '@/lib/hooks/use-translation'
import {
  ACTIVE_DISCOVERY_STATUSES,
  ACTIVE_REPORT_STATUSES,
  BriefingInput,
  DiscoveryRun,
  DiscoverySettings,
  WatcherInput,
} from '@/lib/types/living'

// The server's own message, when it sent one (a validation error is more
// useful than a generic fallback). Network errors give ''.
const serverDetail = (error: unknown): string => {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  return typeof detail === 'string' ? detail : ''
}

function useErrorToast() {
  const { toast } = useToast()
  const { t } = useTranslation()
  return (error: unknown, fallbackKey: string) =>
    toast({
      title: t('common.error'),
      description: serverDetail(error) || t(fallbackKey),
      variant: 'destructive',
    })
}

/**
 * "Run now" only queues a job: the worker adds the sources, or writes the
 * note, some seconds later. Refreshing once when the job is queued shows
 * nothing new, so look again a few times while the job is likely to finish.
 */
export const RUN_FOLLOW_UP_DELAYS_MS = [2_000, 5_000, 10_000, 20_000, 40_000]

function followUpAfterRun(refresh: () => void) {
  refresh()
  for (const delay of RUN_FOLLOW_UP_DELAYS_MS) {
    setTimeout(refresh, delay)
  }
}

// --- Private podcast feeds --------------------------------------------------

export function usePodcastFeeds(enabled = true) {
  return useQuery({
    queryKey: QUERY_KEYS.podcastFeeds,
    queryFn: podcastFeedsApi.list,
    enabled,
  })
}

export function useCreatePodcastFeed() {
  const queryClient = useQueryClient()
  const showError = useErrorToast()
  return useMutation({
    mutationFn: (notebookId?: string | null) => podcastFeedsApi.create(notebookId),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: QUERY_KEYS.podcastFeeds }),
    onError: (error) => showError(error, 'podcastFeed.createFailed'),
  })
}

export function useRotatePodcastFeed() {
  const queryClient = useQueryClient()
  const showError = useErrorToast()
  return useMutation({
    mutationFn: (feedId: string) => podcastFeedsApi.rotate(feedId),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: QUERY_KEYS.podcastFeeds }),
    onError: (error) => showError(error, 'podcastFeed.rotateFailed'),
  })
}

export function useRevokePodcastFeed() {
  const queryClient = useQueryClient()
  const { toast } = useToast()
  const { t } = useTranslation()
  const showError = useErrorToast()
  return useMutation({
    mutationFn: (feedId: string) => podcastFeedsApi.revoke(feedId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.podcastFeeds })
      toast({ title: t('common.success'), description: t('podcastFeed.revoked') })
    },
    onError: (error) => showError(error, 'podcastFeed.revokeFailed'),
  })
}

// --- Notebook feeds (watchers) ---------------------------------------------

export function useWatcherOptions(enabled = true) {
  return useQuery({
    queryKey: QUERY_KEYS.watcherOptions,
    queryFn: watchersApi.options,
    enabled,
  })
}

export function useWatchers(notebookId: string, enabled = true) {
  return useQuery({
    queryKey: QUERY_KEYS.watchers(notebookId),
    queryFn: () => watchersApi.list(notebookId),
    enabled: enabled && !!notebookId,
    // The panel shows last-run state that changes in the background.
    refetchInterval: enabled ? 10_000 : false,
  })
}

export function useWatcherMutations(notebookId: string) {
  const queryClient = useQueryClient()
  const { toast } = useToast()
  const { t } = useTranslation()
  const showError = useErrorToast()
  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: QUERY_KEYS.watchers(notebookId) })
  }

  const create = useMutation({
    mutationFn: (payload: WatcherInput) => watchersApi.create(notebookId, payload),
    onSuccess: () => {
      refresh()
      toast({ title: t('common.success'), description: t('livingNotebook.feedAdded') })
    },
    onError: (error) => showError(error, 'livingNotebook.feedAddFailed'),
  })
  const setPaused = useMutation({
    mutationFn: ({ id, paused }: { id: string; paused: boolean }) =>
      paused ? watchersApi.pause(id) : watchersApi.resume(id),
    onSuccess: refresh,
    onError: (error) => showError(error, 'livingNotebook.actionFailed'),
  })
  const run = useMutation({
    mutationFn: (id: string) => watchersApi.run(id),
    onSuccess: () => {
      // New sources show up in the notebook as the job adds them.
      followUpAfterRun(() => {
        refresh()
        queryClient.invalidateQueries({ queryKey: ['sources'] })
        queryClient.invalidateQueries({ queryKey: QUERY_KEYS.notebook(notebookId) })
      })
      toast({ title: t('common.success'), description: t('livingNotebook.runQueued') })
    },
    onError: (error) => showError(error, 'livingNotebook.actionFailed'),
  })
  const remove = useMutation({
    mutationFn: (id: string) => watchersApi.remove(id),
    onSuccess: () => {
      refresh()
      toast({ title: t('common.success'), description: t('livingNotebook.feedDeleted') })
    },
    onError: (error) => showError(error, 'livingNotebook.actionFailed'),
  })
  return { create, setPaused, run, remove }
}

// --- Briefings -------------------------------------------------------------

export function useBriefing(notebookId: string, enabled = true) {
  return useQuery({
    queryKey: QUERY_KEYS.briefing(notebookId),
    queryFn: () => briefingApi.get(notebookId),
    enabled: enabled && !!notebookId,
    refetchInterval: enabled ? 10_000 : false,
  })
}

export function useBriefingMutations(notebookId: string) {
  const queryClient = useQueryClient()
  const { toast } = useToast()
  const { t } = useTranslation()
  const showError = useErrorToast()

  const save = useMutation({
    mutationFn: (payload: BriefingInput) => briefingApi.update(notebookId, payload),
    onSuccess: (data) => {
      queryClient.setQueryData(QUERY_KEYS.briefing(notebookId), data)
      toast({ title: t('common.success'), description: t('livingNotebook.briefingSaved') })
    },
    onError: (error) => showError(error, 'livingNotebook.briefingSaveFailed'),
  })
  const run = useMutation({
    mutationFn: () => briefingApi.run(notebookId),
    onSuccess: () => {
      // The note is written by the job, after this request has returned.
      followUpAfterRun(() => {
        queryClient.invalidateQueries({ queryKey: QUERY_KEYS.briefing(notebookId) })
        queryClient.invalidateQueries({ queryKey: QUERY_KEYS.notes(notebookId) })
      })
      toast({ title: t('common.success'), description: t('livingNotebook.briefingQueued') })
    },
    onError: (error) => showError(error, 'livingNotebook.actionFailed'),
  })
  return { save, run }
}

// --- Source discovery ------------------------------------------------------

export function useDiscoveryProviders(enabled = true) {
  return useQuery({
    queryKey: QUERY_KEYS.discoveryProviders,
    queryFn: discoveryApi.providers,
    enabled,
  })
}

export function useDiscoverySettings() {
  return useQuery({
    queryKey: QUERY_KEYS.discoverySettings,
    queryFn: discoveryApi.getSettings,
  })
}

export function useUpdateDiscoverySettings() {
  const queryClient = useQueryClient()
  const { toast } = useToast()
  const { t } = useTranslation()
  const showError = useErrorToast()
  return useMutation({
    mutationFn: (payload: Partial<DiscoverySettings>) => discoveryApi.updateSettings(payload),
    onSuccess: (data) => {
      queryClient.setQueryData(QUERY_KEYS.discoverySettings, data)
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.discoveryProviders })
      toast({ title: t('common.success'), description: t('discovery.settingsSaved') })
    },
    onError: (error) => showError(error, 'discovery.settingsSaveFailed'),
  })
}

export function isDiscoveryRunActive(run?: DiscoveryRun | null): boolean {
  if (!run) return false
  return (
    ACTIVE_DISCOVERY_STATUSES.includes(run.status) ||
    ACTIVE_REPORT_STATUSES.includes(run.report_status ?? '')
  )
}

export function useDiscoveryRuns(notebookId: string, enabled = true) {
  return useQuery({
    queryKey: QUERY_KEYS.discoveryRuns(notebookId),
    queryFn: () => discoveryApi.listRuns(notebookId),
    enabled: enabled && !!notebookId,
  })
}

export function useDiscoveryRun(runId: string | null) {
  return useQuery({
    queryKey: QUERY_KEYS.discoveryRun(runId ?? ''),
    queryFn: () => discoveryApi.getRun(runId as string),
    enabled: !!runId,
    // Poll while the background search (or the report) is in progress.
    refetchInterval: (current) =>
      isDiscoveryRunActive(current.state.data as DiscoveryRun | undefined) ? 2_000 : false,
  })
}

export function useStartDiscovery(notebookId: string) {
  const queryClient = useQueryClient()
  const showError = useErrorToast()
  return useMutation({
    mutationFn: (payload: { question: string; providers: string[]; suggest_queries: boolean }) =>
      discoveryApi.start(notebookId, payload),
    onSuccess: (run) => {
      queryClient.setQueryData(QUERY_KEYS.discoveryRun(run.id), run)
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.discoveryRuns(notebookId) })
    },
    onError: (error) => showError(error, 'discovery.startFailed'),
  })
}

export function useAddDiscoveryCandidates(notebookId: string) {
  const queryClient = useQueryClient()
  const { toast } = useToast()
  const { t } = useTranslation()
  const showError = useErrorToast()
  return useMutation({
    mutationFn: ({
      runId,
      urls,
      writeReport,
    }: {
      runId: string
      urls: string[]
      writeReport: boolean
    }) => discoveryApi.addCandidates(runId, urls, writeReport),
    onSuccess: (result, variables) => {
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.discoveryRun(variables.runId) })
      queryClient.invalidateQueries({ queryKey: ['sources'] })
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.notebook(notebookId) })
      if (result.added.length > 0) {
        toast({
          title: t('common.success'),
          description: t('discovery.addedCount', { n: result.added.length }),
        })
      }
      if (result.skipped.length > 0) {
        toast({
          title: t('common.error'),
          description: t('discovery.skippedCount', { n: result.skipped.length }),
          variant: 'destructive',
        })
      }
    },
    onError: (error) => showError(error, 'discovery.addFailed'),
  })
}

export function useDeleteDiscoveryRun(notebookId: string) {
  const queryClient = useQueryClient()
  const showError = useErrorToast()
  return useMutation({
    mutationFn: (runId: string) => discoveryApi.deleteRun(runId),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: QUERY_KEYS.discoveryRuns(notebookId) }),
    onError: (error) => showError(error, 'livingNotebook.actionFailed'),
  })
}
