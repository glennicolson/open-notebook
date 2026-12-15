import apiClient from './client'
import type { ApiRequest, ApiResponse } from './schema'

export type CatalogItem = ApiResponse<'CatalogItem'>
/** Everything that can go into a bundle, per kind (transformations, artifact_types, ...). */
export type BundleCatalog = Record<string, CatalogItem[]>
/** A bundle as exported: a JSON object the server validates on preview/import. */
export type Bundle = Record<string, unknown>
export type BundleExportInput = ApiRequest<'ExportRequest'>
export type BundlePreviewItem = ApiResponse<'PreviewItem'>
export type BundleImportResult = ApiResponse<'ImportResult'>
export type ConflictMode = NonNullable<ApiRequest<'ImportRequest'>['on_conflict']>

/** The kinds the server knows today, in the order it imports them. */
export const BUNDLE_KINDS = [
  'transformations',
  'artifact_types',
  'speaker_profiles',
  'episode_profiles',
] as const

export const bundlesApi = {
  catalog: async () => (await apiClient.get<BundleCatalog>('/bundles/catalog')).data,
  export: async (payload: BundleExportInput) =>
    (await apiClient.post<Bundle>('/bundles/export', payload)).data,
  preview: async (bundle: Bundle) =>
    (await apiClient.post<BundlePreviewItem[]>('/bundles/preview', { bundle })).data,
  import: async (bundle: Bundle, onConflict: ConflictMode, selected?: string[] | null) =>
    (
      await apiClient.post<BundleImportResult[]>('/bundles/import', {
        bundle,
        on_conflict: onConflict,
        selected: selected ?? null,
      })
    ).data,
}

/** The `"kind:name"` handle the import endpoint uses to pick items. */
export const bundleItemKey = (item: { kind: string; name: string }) => `${item.kind}:${item.name}`

/** A file name for a downloaded bundle, from its name. */
export function bundleFilename(name: string): string {
  const slug = name
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
  return `${slug || 'prompt-library'}.json`
}

/**
 * Reads a bundle from the text of a JSON file. Returns null for text that is
 * not a JSON object (the server checks the rest of the envelope).
 */
export function parseBundle(text: string): Bundle | null {
  try {
    const value: unknown = JSON.parse(text)
    return value && typeof value === 'object' && !Array.isArray(value) ? (value as Bundle) : null
  } catch {
    return null
  }
}

export default bundlesApi
