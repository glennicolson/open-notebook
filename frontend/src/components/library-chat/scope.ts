import type { TFunction } from 'i18next'
import { LibraryScope } from '@/lib/types/library-chat'

interface ScopeLookups {
  notebooks?: { id: string; name: string }[]
  collections?: { id: string; name: string }[]
}

/** Short human label for a chat scope, e.g. "Tag: physics" or "3 notebooks". */
export function describeScope(scope: LibraryScope | undefined, t: TFunction, lookups: ScopeLookups = {}): string {
  if (!scope || scope.kind === 'library') return t('libraryChat.scopeLibrary')

  if (scope.kind === 'tag') {
    return t('libraryChat.scopeTagLabel', { tag: scope.tag ?? '' })
  }

  if (scope.kind === 'collection') {
    const collection = lookups.collections?.find((c) => c.id === scope.collection_id)
    return t('libraryChat.scopeCollectionLabel', { name: collection?.name ?? scope.collection_id ?? '' })
  }

  const ids = scope.notebook_ids ?? []
  if (ids.length === 1) {
    const notebook = lookups.notebooks?.find((n) => n.id === ids[0])
    if (notebook) return t('common.notebookLabel', { name: notebook.name })
  }
  return t('libraryChat.scopeNotebooksCount', { count: ids.length })
}

/** Whether a scope picked in the dialog can be sent to the server. */
export function isScopeComplete(scope: LibraryScope): boolean {
  switch (scope.kind) {
    case 'library':
      return true
    case 'notebooks':
      return scope.notebook_ids.length > 0
    case 'tag':
      return !!scope.tag
    case 'collection':
      return !!scope.collection_id
  }
}

/** Drops the fields that do not belong to the scope's kind. */
export function normalizeScope(scope: LibraryScope): LibraryScope {
  return {
    kind: scope.kind,
    notebook_ids: scope.kind === 'notebooks' ? scope.notebook_ids : [],
    tag: scope.kind === 'tag' ? scope.tag : null,
    collection_id: scope.kind === 'collection' ? scope.collection_id : null,
  }
}
