import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'

import { artifactsApi } from '@/lib/api/artifacts'
import type { Artifact, ArtifactFile } from '@/lib/types/artifacts'

// Kept apart from the ['artifacts'] keys so the broad artifact invalidations
// (and the polling while something generates) do not download files again.
export const ARTIFACT_FILE_QUERY_KEY = 'artifact-files'

/** All files of an output with the given role (chart, panel, …), in order. */
export function filesByRole(artifact: Pick<Artifact, 'files'>, role: string): ArtifactFile[] {
  return (artifact.files ?? []).filter(file => file.role === role)
}

/** The first file of an output with the given role, or null. */
export function fileByRole(artifact: Pick<Artifact, 'files'>, role: string): ArtifactFile | null {
  return filesByRole(artifact, role)[0] ?? null
}

/**
 * Downloads a produced file through `apiClient` (the API needs the auth header,
 * so a plain <img src> to it would fail) and hands back an object URL for it.
 * The URL is revoked when the file changes or the component unmounts.
 */
export function useArtifactFileUrl(artifactId: string, file?: ArtifactFile | null, version?: number) {
  const name = file?.name
  const query = useQuery({
    // The size tells a regenerated file from the one cached under the same name.
    queryKey: [ARTIFACT_FILE_QUERY_KEY, artifactId, name, version ?? 'current', file?.size] as const,
    queryFn: () => artifactsApi.file(artifactId, name as string, version),
    enabled: Boolean(artifactId && name),
    staleTime: Infinity,
  })
  const blob = query.data
  const [entry, setEntry] = useState<{ blob: Blob; url: string } | null>(null)

  useEffect(() => {
    if (!blob) return
    const url = URL.createObjectURL(blob)
    // Syncs an external resource (the object URL) into state; revoked below.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setEntry({ blob, url })
    return () => URL.revokeObjectURL(url)
  }, [blob])

  return {
    url: blob && entry?.blob === blob ? entry.url : null,
    blob: blob ?? null,
    isLoading: Boolean(name) && query.isLoading,
    isError: query.isError,
  }
}
