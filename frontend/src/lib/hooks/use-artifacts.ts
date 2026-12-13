import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { artifactTypesApi, artifactsApi } from '@/lib/api/artifacts'
import { useToast } from '@/lib/hooks/use-toast'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { Artifact, ArtifactExportFormat, ArtifactTypeInput, GenerateArtifactRequest } from '@/lib/types/artifacts'
import { saveBlobResponse } from '@/lib/utils/download'
import { getApiErrorMessage } from '@/lib/utils/error-handler'
import { STUDY_QUERY_KEYS } from '@/lib/hooks/use-study'

export const ARTIFACT_QUERY_KEYS = {
  types: ['artifact-types'] as const,
  formats: ['artifact-types', 'formats'] as const,
  list: (notebookId: string) => ['artifacts', 'notebook', notebookId] as const,
  detail: (id: string) => ['artifacts', 'detail', id] as const,
}

/** While something is being generated, ask again this often. */
export const ARTIFACT_POLL_MS = 3000

const inProgress = (artifact?: Pick<Artifact, 'status'>) =>
  artifact?.status === 'queued' || artifact?.status === 'running'

function useErrorToast() {
  const { toast } = useToast()
  const { t } = useTranslation()
  return (error: unknown) =>
    toast({
      title: t('common.error'),
      description: getApiErrorMessage(error, key => t(key)),
      variant: 'destructive',
    })
}

export function useArtifactTypes() {
  return useQuery({ queryKey: ARTIFACT_QUERY_KEYS.types, queryFn: () => artifactTypesApi.list() })
}

export function useArtifactFormats() {
  return useQuery({
    queryKey: ARTIFACT_QUERY_KEYS.formats,
    queryFn: () => artifactTypesApi.formats(),
    staleTime: Infinity,
  })
}

export function useSaveArtifactType() {
  const queryClient = useQueryClient()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: ({ id, data }: { id?: string; data: ArtifactTypeInput }) => {
      if (!id) return artifactTypesApi.create(data)
      const { name: _name, ...changes } = data
      void _name
      return artifactTypesApi.update(id, changes)
    },
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ARTIFACT_QUERY_KEYS.types }),
    onError,
  })
}

export function useDeleteArtifactType() {
  const queryClient = useQueryClient()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: (id: string) => artifactTypesApi.delete(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ARTIFACT_QUERY_KEYS.types }),
    onError,
  })
}

export function useRestoreArtifactTypes() {
  const queryClient = useQueryClient()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: () => artifactTypesApi.restoreDefaults(),
    onSuccess: types => queryClient.setQueryData(ARTIFACT_QUERY_KEYS.types, types),
    onError,
  })
}

/** A notebook's artifacts; polls while any of them is still being generated. */
export function useArtifacts(notebookId: string) {
  return useQuery({
    queryKey: ARTIFACT_QUERY_KEYS.list(notebookId),
    queryFn: () => artifactsApi.list(notebookId),
    enabled: !!notebookId,
    refetchInterval: query => (query.state.data?.some(inProgress) ? ARTIFACT_POLL_MS : false),
  })
}

export function useArtifact(id: string | null) {
  return useQuery({
    queryKey: ARTIFACT_QUERY_KEYS.detail(id ?? ''),
    queryFn: () => artifactsApi.get(id ?? ''),
    enabled: !!id,
    refetchInterval: query => (inProgress(query.state.data) ? ARTIFACT_POLL_MS : false),
  })
}

export function useGenerateArtifact() {
  const queryClient = useQueryClient()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: (data: GenerateArtifactRequest) => artifactsApi.generate(data),
    onSuccess: artifact => queryClient.invalidateQueries({ queryKey: ARTIFACT_QUERY_KEYS.list(artifact.notebook_id) }),
    onError,
  })
}

export function useRegenerateArtifact() {
  const queryClient = useQueryClient()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: (id: string) => artifactsApi.regenerate(id),
    onSuccess: artifact => {
      queryClient.setQueryData(ARTIFACT_QUERY_KEYS.detail(artifact.id), artifact)
      queryClient.invalidateQueries({ queryKey: ARTIFACT_QUERY_KEYS.list(artifact.notebook_id) })
      queryClient.invalidateQueries({ queryKey: STUDY_QUERY_KEYS.all })
    },
    onError,
  })
}

export function useDeleteArtifact() {
  const queryClient = useQueryClient()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: (artifact: Pick<Artifact, 'id' | 'notebook_id'>) => artifactsApi.delete(artifact.id),
    onSuccess: (_data, artifact) =>
      queryClient.invalidateQueries({ queryKey: ARTIFACT_QUERY_KEYS.list(artifact.notebook_id) }),
    onError,
  })
}

export function useExportArtifact() {
  const onError = useErrorToast()
  return useMutation({
    mutationFn: async ({ artifact, format }: { artifact: Pick<Artifact, 'id'>; format: ArtifactExportFormat }) => {
      saveBlobResponse(await artifactsApi.export(artifact.id, format), `artifact.${format === 'markdown' ? 'md' : format}`)
    },
    onError,
  })
}
