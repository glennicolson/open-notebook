import type { BundleImportResult, BundlePreviewItem } from '@/lib/api/bundles'

// Literal keys (not built from the value) so the unused-key check in
// src/lib/locales/index.test.ts can see them.

const KIND_LABEL_KEYS: Record<string, string> = {
  transformations: 'clients.library.kinds.transformations',
  artifact_types: 'clients.library.kinds.artifact_types',
  speaker_profiles: 'clients.library.kinds.speaker_profiles',
  episode_profiles: 'clients.library.kinds.episode_profiles',
  agents: 'clients.library.kinds.agents',
}

export const ACTION_LABEL_KEYS: Record<BundlePreviewItem['action'], string> = {
  create: 'clients.library.action.create',
  conflict: 'clients.library.action.conflict',
  invalid: 'clients.library.action.invalid',
}

export const STATUS_LABEL_KEYS: Record<BundleImportResult['status'], string> = {
  created: 'clients.library.status.created',
  replaced: 'clients.library.status.replaced',
  renamed: 'clients.library.status.renamed',
  skipped: 'clients.library.status.skipped',
  invalid: 'clients.library.status.invalid',
}

/** A translated kind label; a kind this UI does not know shows as its raw name. */
export function kindLabel(t: (key: string) => string, kind: string): string {
  const key = KIND_LABEL_KEYS[kind]
  return key ? t(key) : kind
}
