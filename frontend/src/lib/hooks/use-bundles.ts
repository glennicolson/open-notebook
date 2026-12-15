import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { QUERY_KEYS } from '@/lib/api/query-client'
import { Bundle, BundleExportInput, bundlesApi, ConflictMode } from '@/lib/api/bundles'
import { ARTIFACT_QUERY_KEYS } from '@/lib/hooks/use-artifacts'
import { TRANSFORMATION_QUERY_KEYS } from '@/lib/hooks/use-transformations'
import { useToast } from '@/lib/hooks/use-toast'
import { useTranslation } from '@/lib/hooks/use-translation'
import { useErrorToast } from '@/lib/hooks/use-widgets'

export const BUNDLE_QUERY_KEYS = {
  catalog: ['bundles', 'catalog'] as const,
}

export function useBundleCatalog() {
  return useQuery({ queryKey: BUNDLE_QUERY_KEYS.catalog, queryFn: bundlesApi.catalog })
}

/** Builds the bundle; the caller saves it as a file. */
export function useExportBundle() {
  const showError = useErrorToast()
  return useMutation({
    mutationFn: (payload: BundleExportInput) => bundlesApi.export(payload),
    onError: (error) => showError(error, 'clients.library.exportFailed'),
  })
}

export function usePreviewBundle() {
  const showError = useErrorToast()
  return useMutation({
    mutationFn: (bundle: Bundle) => bundlesApi.preview(bundle),
    onError: (error) => showError(error, 'clients.library.previewFailed'),
  })
}

export function useImportBundle() {
  const queryClient = useQueryClient()
  const { toast } = useToast()
  const { t } = useTranslation()
  const showError = useErrorToast()
  return useMutation({
    mutationFn: ({
      bundle,
      onConflict,
      selected,
    }: {
      bundle: Bundle
      onConflict: ConflictMode
      selected?: string[] | null
    }) => bundlesApi.import(bundle, onConflict, selected),
    onSuccess: (results) => {
      // Imported items show up in their own pages and pickers.
      queryClient.invalidateQueries({ queryKey: BUNDLE_QUERY_KEYS.catalog })
      queryClient.invalidateQueries({ queryKey: TRANSFORMATION_QUERY_KEYS.transformations })
      queryClient.invalidateQueries({ queryKey: ARTIFACT_QUERY_KEYS.types })
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.speakerProfiles })
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.episodeProfiles })
      const done = results.filter((r) => ['created', 'replaced', 'renamed'].includes(r.status))
      toast({
        title: t('common.success'),
        description: t('clients.library.importDone', { count: done.length }),
      })
    },
    onError: (error) => showError(error, 'clients.library.importFailed'),
  })
}
