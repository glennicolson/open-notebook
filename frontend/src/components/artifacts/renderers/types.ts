import type { Artifact } from '@/lib/types/artifacts'

export interface ArtifactRendererProps {
  artifact: Artifact
}

// Artifact data is model output that passed a user-editable schema: read it
// defensively, never trust its shape.
export const asString = (value: unknown): string =>
  typeof value === 'string' ? value : value === null || value === undefined ? '' : String(value)

export function asArray<T = Record<string, unknown>>(value: unknown): T[] {
  return Array.isArray(value) ? (value as T[]) : []
}

export const asNumber = (value: unknown): number | undefined =>
  typeof value === 'number' && Number.isFinite(value) ? value : undefined
