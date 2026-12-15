import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { artifactTypesApi, artifactsApi, outputsApi } from '@/lib/api/artifacts'
import { useToast } from '@/lib/hooks/use-toast'
import { useTranslation } from '@/lib/hooks/use-translation'
import type {
  Artifact,
  ArtifactExportFormat,
  ArtifactTypeInput,
  GenerateArtifactRequest,
  GenerateFromUploadRequest,
  OutputSettings,
  SandboxStatus,
} from '@/lib/types/artifacts'
import { saveBlobResponse } from '@/lib/utils/download'
import { getApiErrorMessage } from '@/lib/utils/error-handler'
import { STUDY_QUERY_KEYS } from '@/lib/hooks/use-study'

export const ARTIFACT_QUERY_KEYS = {
  types: ['artifact-types'] as const,
  formats: ['artifact-types', 'formats'] as const,
  list: (notebookId: string) => ['artifacts', 'notebook', notebookId] as const,
  detail: (id: string) => ['artifacts', 'detail', id] as const,
  versions: (id: string) => ['artifacts', 'versions', id] as const,
  version: (id: string, number: number) => ['artifacts', 'versions', id, 'number', number] as const,
}

export const OUTPUT_QUERY_KEYS = {
  all: ['outputs'] as const,
  settings: ['outputs', 'settings'] as const,
  capabilities: ['outputs', 'capabilities'] as const,
  sandbox: ['outputs', 'sandbox'] as const,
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

/** Refresh everything that shows an artifact after it changed (revised, restored). */
function useArtifactChanged() {
  const queryClient = useQueryClient()
  return (artifact: Artifact) => {
    queryClient.setQueryData(ARTIFACT_QUERY_KEYS.detail(artifact.id), artifact)
    queryClient.invalidateQueries({ queryKey: ARTIFACT_QUERY_KEYS.detail(artifact.id) })
    queryClient.invalidateQueries({ queryKey: ARTIFACT_QUERY_KEYS.list(artifact.notebook_id) })
    queryClient.invalidateQueries({ queryKey: ARTIFACT_QUERY_KEYS.versions(artifact.id) })
  }
}

/**
 * An artifact's versions, newest first. `currentVersion` (the artifact's
 * `version`) is part of the key, so the list reloads when a revision lands.
 */
export function useArtifactVersions(id: string | null, currentVersion?: number) {
  return useQuery({
    queryKey: [...ARTIFACT_QUERY_KEYS.versions(id ?? ''), 'list', currentVersion ?? null],
    queryFn: () => artifactsApi.versions(id ?? ''),
    enabled: !!id,
  })
}

/** One version with its content (versions don't change once made). */
export function useArtifactVersion(id: string | null, number: number | null) {
  return useQuery({
    queryKey: ARTIFACT_QUERY_KEYS.version(id ?? '', number ?? -1),
    queryFn: () => artifactsApi.version(id ?? '', number ?? 0),
    enabled: !!id && number !== null,
    staleTime: Infinity,
  })
}

/** Ask for a change to an output; it is queued and becomes a new version. */
export function useReviseArtifact() {
  const changed = useArtifactChanged()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: ({ id, instruction }: { id: string; instruction: string }) => artifactsApi.revise(id, instruction),
    onSuccess: changed,
    onError,
  })
}

/** Make an older version current again (as a new version copying it). */
export function useRestoreArtifactVersion() {
  const changed = useArtifactChanged()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: ({ id, number }: { id: string; number: number }) => artifactsApi.restore(id, number),
    onSuccess: changed,
    onError,
  })
}

/** Data analysis or a file edit on a file uploaded now. */
export function useGenerateFromUpload() {
  const queryClient = useQueryClient()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: (data: GenerateFromUploadRequest) => artifactsApi.generateFromUpload(data),
    onSuccess: artifact => queryClient.invalidateQueries({ queryKey: ARTIFACT_QUERY_KEYS.list(artifact.notebook_id) }),
    onError,
  })
}

export function useOutputSettings() {
  return useQuery({ queryKey: OUTPUT_QUERY_KEYS.settings, queryFn: () => outputsApi.settings() })
}

export function useUpdateOutputSettings() {
  const queryClient = useQueryClient()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: (data: Partial<OutputSettings>) => outputsApi.updateSettings(data),
    onSuccess: settings => {
      queryClient.setQueryData(OUTPUT_QUERY_KEYS.settings, settings)
      // The sandbox switch shows in both.
      queryClient.invalidateQueries({ queryKey: OUTPUT_QUERY_KEYS.capabilities })
      queryClient.invalidateQueries({ queryKey: OUTPUT_QUERY_KEYS.sandbox })
    },
    onError,
  })
}

/** What can be generated right now: image model, TTS model, sandbox, video renderer. */
export function useOutputCapabilities(enabled = true) {
  return useQuery({
    queryKey: OUTPUT_QUERY_KEYS.capabilities,
    queryFn: () => outputsApi.capabilities(),
    enabled,
  })
}

const sandboxBuilding = (status?: Pick<SandboxStatus, 'build_status'>) =>
  status?.build_status === 'queued' || status?.build_status === 'running'

/** Docker and sandbox image status; polls while an image build is going on. */
export function useSandboxStatus() {
  return useQuery({
    queryKey: OUTPUT_QUERY_KEYS.sandbox,
    queryFn: () => outputsApi.sandbox(),
    refetchInterval: query => (sandboxBuilding(query.state.data) ? ARTIFACT_POLL_MS : false),
  })
}

/** Start building the sandbox image in the background. */
export function useBuildSandbox() {
  const queryClient = useQueryClient()
  const onError = useErrorToast()
  return useMutation({
    mutationFn: () => outputsApi.buildSandbox(),
    onSuccess: status => queryClient.setQueryData(OUTPUT_QUERY_KEYS.sandbox, status),
    onError,
  })
}
