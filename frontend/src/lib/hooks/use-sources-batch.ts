import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { QUERY_KEYS } from '@/lib/api/query-client'
import {
  ConnectorCreate,
  ConnectorSyncCreate,
  ConnectorUpdate,
  CrawlRequest,
  ImageSettingsUpdate,
  PasteRequest,
  ResyncPolicyValue,
  connectorSyncsApi,
  connectorsApi,
  ingestionApi,
  resyncApi,
} from '@/lib/api/sources-batch'
import { useToast } from '@/lib/hooks/use-toast'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getApiErrorMessage } from '@/lib/utils/error-handler'

export const SOURCES_BATCH_KEYS = {
  connectorTypes: ['connectors', 'types'] as const,
  connectors: ['connectors', 'list'] as const,
  browse: (connectorId: string, parent: string, q: string) =>
    ['connectors', 'browse', connectorId, parent, q] as const,
  syncs: (notebookId: string) => ['connector-syncs', notebookId] as const,
  imageSettings: ['ingestion', 'image-settings'] as const,
  sourceSync: (sourceId: string) => ['sources', sourceId, 'sync'] as const,
  resyncPolicy: (notebookId: string) => ['resync-policy', notebookId] as const,
}

function useFeedback() {
  const { toast } = useToast()
  const { t } = useTranslation()
  return {
    ok: (key: string) => toast({ title: t('common.success'), description: t(key) }),
    fail: (error: unknown, fallbackKey: string) =>
      toast({
        title: t('common.error'),
        description: getApiErrorMessage(error, (key) => t(key), fallbackKey),
        variant: 'destructive',
      }),
  }
}

/** Queued jobs finish a little later; look again a few times. */
function refreshSoon(refresh: () => void) {
  refresh()
  for (const delay of [3_000, 10_000, 30_000]) setTimeout(refresh, delay)
}

function useRefreshSources() {
  const queryClient = useQueryClient()
  return (notebookId: string) => {
    queryClient.invalidateQueries({ queryKey: QUERY_KEYS.sources(notebookId) })
    queryClient.invalidateQueries({ queryKey: QUERY_KEYS.sourcesInfinite(notebookId) })
  }
}

// --- Connectors -------------------------------------------------------------

export function useConnectorTypes() {
  return useQuery({ queryKey: SOURCES_BATCH_KEYS.connectorTypes, queryFn: connectorsApi.types })
}

export function useConnectors() {
  return useQuery({ queryKey: SOURCES_BATCH_KEYS.connectors, queryFn: connectorsApi.list })
}

export function useSaveConnector() {
  const queryClient = useQueryClient()
  const feedback = useFeedback()
  return useMutation({
    mutationFn: (
      args: { id: string; payload: ConnectorUpdate } | { id?: undefined; payload: ConnectorCreate }
    ) =>
      args.id
        ? connectorsApi.update(args.id, args.payload)
        : connectorsApi.create(args.payload as ConnectorCreate),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['connectors'] })
      feedback.ok('sourcesBatch.connectorSaved')
    },
    onError: (error) => feedback.fail(error, 'sourcesBatch.connectorSaveFailed'),
  })
}

export function useDeleteConnector() {
  const queryClient = useQueryClient()
  const feedback = useFeedback()
  return useMutation({
    mutationFn: (id: string) => connectorsApi.remove(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['connectors'] })
      feedback.ok('sourcesBatch.connectorDeleted')
    },
    onError: (error) => feedback.fail(error, 'sourcesBatch.connectorDeleteFailed'),
  })
}

export function useTestConnector() {
  const queryClient = useQueryClient()
  const feedback = useFeedback()
  return useMutation({
    mutationFn: (id: string) => connectorsApi.test(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: SOURCES_BATCH_KEYS.connectors })
      feedback.ok('sourcesBatch.connectorTestOk')
    },
    onError: (error) => {
      queryClient.invalidateQueries({ queryKey: SOURCES_BATCH_KEYS.connectors })
      feedback.fail(error, 'sourcesBatch.connectorTestFailed')
    },
  })
}

export function useStartOAuth() {
  const feedback = useFeedback()
  return useMutation({
    mutationFn: ({ id, redirectUri }: { id: string; redirectUri: string }) =>
      connectorsApi.startOAuth(id, redirectUri),
    onError: (error) => feedback.fail(error, 'sourcesBatch.oauthStartFailed'),
  })
}

export function useBrowseConnector(connectorId: string, parent: string, q: string) {
  return useQuery({
    queryKey: SOURCES_BATCH_KEYS.browse(connectorId, parent, q),
    queryFn: () => connectorsApi.browse(connectorId, parent, q),
    enabled: !!connectorId,
  })
}

// --- Connector syncs --------------------------------------------------------

export function useConnectorSyncs(notebookId: string, enabled = true) {
  return useQuery({
    queryKey: SOURCES_BATCH_KEYS.syncs(notebookId),
    queryFn: () => connectorSyncsApi.list(notebookId),
    enabled: enabled && !!notebookId,
  })
}

export function useCreateConnectorSync(notebookId: string) {
  const queryClient = useQueryClient()
  const feedback = useFeedback()
  const refreshSources = useRefreshSources()
  return useMutation({
    mutationFn: (payload: ConnectorSyncCreate) => connectorSyncsApi.create(notebookId, payload),
    onSuccess: () => {
      feedback.ok('sourcesBatch.syncCreated')
      refreshSoon(() => {
        queryClient.invalidateQueries({ queryKey: SOURCES_BATCH_KEYS.syncs(notebookId) })
        refreshSources(notebookId)
      })
    },
    onError: (error) => feedback.fail(error, 'sourcesBatch.syncCreateFailed'),
  })
}

export function useRunConnectorSync(notebookId: string) {
  const queryClient = useQueryClient()
  const feedback = useFeedback()
  const refreshSources = useRefreshSources()
  return useMutation({
    mutationFn: (syncId: string) => connectorSyncsApi.run(syncId),
    onSuccess: () => {
      feedback.ok('sourcesBatch.syncQueued')
      refreshSoon(() => {
        queryClient.invalidateQueries({ queryKey: SOURCES_BATCH_KEYS.syncs(notebookId) })
        refreshSources(notebookId)
      })
    },
    onError: (error) => feedback.fail(error, 'sourcesBatch.syncRunFailed'),
  })
}

export function useDeleteConnectorSync(notebookId: string) {
  const queryClient = useQueryClient()
  const feedback = useFeedback()
  return useMutation({
    mutationFn: (syncId: string) => connectorSyncsApi.remove(syncId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: SOURCES_BATCH_KEYS.syncs(notebookId) })
      feedback.ok('sourcesBatch.syncDeleted')
    },
    onError: (error) => feedback.fail(error, 'sourcesBatch.syncDeleteFailed'),
  })
}

// --- Crawl, paste, Takeout --------------------------------------------------

export function useCrawlWebsite(notebookId: string) {
  const feedback = useFeedback()
  const refreshSources = useRefreshSources()
  return useMutation({
    mutationFn: (payload: CrawlRequest) => ingestionApi.crawl(notebookId, payload),
    onSuccess: () => {
      feedback.ok('sourcesBatch.crawlQueued')
      refreshSoon(() => refreshSources(notebookId))
    },
    onError: (error) => feedback.fail(error, 'sourcesBatch.crawlFailed'),
  })
}

export function usePasteContent(notebookId: string) {
  const feedback = useFeedback()
  const refreshSources = useRefreshSources()
  return useMutation({
    mutationFn: (payload: PasteRequest) => ingestionApi.paste(notebookId, payload),
    onSuccess: () => {
      feedback.ok('sourcesBatch.pasteAdded')
      refreshSources(notebookId)
    },
    onError: (error) => feedback.fail(error, 'sourcesBatch.pasteFailed'),
  })
}

export function useImportTakeout() {
  const queryClient = useQueryClient()
  const feedback = useFeedback()
  return useMutation({
    mutationFn: (file: File) => ingestionApi.importTakeout(file),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.notebooks })
      queryClient.invalidateQueries({ queryKey: ['sources'] })
      queryClient.invalidateQueries({ queryKey: ['notes'] })
      feedback.ok('sourcesBatch.takeoutDone')
    },
    onError: (error) => feedback.fail(error, 'sourcesBatch.takeoutFailed'),
  })
}

// --- Image settings ---------------------------------------------------------

export function useImageSettings() {
  return useQuery({ queryKey: SOURCES_BATCH_KEYS.imageSettings, queryFn: ingestionApi.imageSettings })
}

export function useUpdateImageSettings() {
  const queryClient = useQueryClient()
  const feedback = useFeedback()
  return useMutation({
    mutationFn: (payload: ImageSettingsUpdate) => ingestionApi.updateImageSettings(payload),
    onSuccess: (data) => {
      queryClient.setQueryData(SOURCES_BATCH_KEYS.imageSettings, data)
      feedback.ok('sourcesBatch.imageSettingsSaved')
    },
    onError: (error) => feedback.fail(error, 'sourcesBatch.imageSettingsSaveFailed'),
  })
}

// --- Re-sync ----------------------------------------------------------------

export function useSourceSyncStatus(sourceId: string) {
  return useQuery({
    queryKey: SOURCES_BATCH_KEYS.sourceSync(sourceId),
    queryFn: () => resyncApi.sourceStatus(sourceId),
    enabled: !!sourceId,
  })
}

export function useCheckSourceUpdates(sourceId: string) {
  const queryClient = useQueryClient()
  const feedback = useFeedback()
  return useMutation({
    mutationFn: () => resyncApi.checkSource(sourceId),
    onSuccess: () => {
      feedback.ok('sourcesBatch.checkQueued')
      refreshSoon(() => {
        queryClient.invalidateQueries({ queryKey: SOURCES_BATCH_KEYS.sourceSync(sourceId) })
        queryClient.invalidateQueries({ queryKey: QUERY_KEYS.source(sourceId) })
      })
    },
    onError: (error) => feedback.fail(error, 'sourcesBatch.checkFailed'),
  })
}

export function useResyncPolicy(notebookId: string, enabled = true) {
  return useQuery({
    queryKey: SOURCES_BATCH_KEYS.resyncPolicy(notebookId),
    queryFn: () => resyncApi.policy(notebookId),
    enabled: enabled && !!notebookId,
  })
}

export function useSetResyncPolicy(notebookId: string) {
  const queryClient = useQueryClient()
  const feedback = useFeedback()
  return useMutation({
    mutationFn: (policy: ResyncPolicyValue) => resyncApi.setPolicy(notebookId, policy),
    onSuccess: (data) => {
      queryClient.setQueryData(SOURCES_BATCH_KEYS.resyncPolicy(notebookId), data)
      feedback.ok('sourcesBatch.resyncPolicySaved')
    },
    onError: (error) => feedback.fail(error, 'sourcesBatch.resyncPolicySaveFailed'),
  })
}

export function useCheckNotebookUpdates(notebookId: string) {
  const queryClient = useQueryClient()
  const feedback = useFeedback()
  const refreshSources = useRefreshSources()
  return useMutation({
    mutationFn: () => resyncApi.checkNotebook(notebookId),
    onSuccess: () => {
      feedback.ok('sourcesBatch.checkAllQueued')
      refreshSoon(() => {
        queryClient.invalidateQueries({ queryKey: SOURCES_BATCH_KEYS.resyncPolicy(notebookId) })
        refreshSources(notebookId)
      })
    },
    onError: (error) => feedback.fail(error, 'sourcesBatch.checkFailed'),
  })
}
