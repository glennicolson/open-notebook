import type { TFunction } from 'i18next'
import { describe, expect, it } from 'vitest'
import { describeScope, isScopeComplete, normalizeScope } from './scope'
import { LibraryScope, WHOLE_LIBRARY_SCOPE } from '@/lib/types/library-chat'

const t = ((key: string, options?: Record<string, unknown>) =>
  options ? `${key} ${JSON.stringify(options)}` : key) as unknown as TFunction

const scope = (overrides: Partial<LibraryScope>): LibraryScope => ({ ...WHOLE_LIBRARY_SCOPE, ...overrides })

describe('describeScope', () => {
  it('labels the whole library, also for a session without a scope', () => {
    expect(describeScope(WHOLE_LIBRARY_SCOPE, t)).toBe('libraryChat.scopeLibrary')
    expect(describeScope(undefined, t)).toBe('libraryChat.scopeLibrary')
  })

  it('names the tag', () => {
    expect(describeScope(scope({ kind: 'tag', tag: 'physics' }), t)).toBe(
      'libraryChat.scopeTagLabel {"tag":"physics"}'
    )
  })

  it('names the collection when it is known, and falls back to its id', () => {
    const collectionScope = scope({ kind: 'collection', collection_id: 'collection:1' })
    expect(
      describeScope(collectionScope, t, { collections: [{ id: 'collection:1', name: 'Thesis' }] })
    ).toBe('libraryChat.scopeCollectionLabel {"name":"Thesis"}')
    expect(describeScope(collectionScope, t)).toBe(
      'libraryChat.scopeCollectionLabel {"name":"collection:1"}'
    )
  })

  it('names a single notebook and counts several', () => {
    const notebooks = [{ id: 'notebook:1', name: 'Research' }]
    expect(describeScope(scope({ kind: 'notebooks', notebook_ids: ['notebook:1'] }), t, { notebooks })).toBe(
      'common.notebookLabel {"name":"Research"}'
    )
    expect(
      describeScope(scope({ kind: 'notebooks', notebook_ids: ['notebook:1', 'notebook:2'] }), t, { notebooks })
    ).toBe('libraryChat.scopeNotebooksCount {"count":2}')
  })
})

describe('isScopeComplete', () => {
  it('needs the detail its kind asks for', () => {
    expect(isScopeComplete(WHOLE_LIBRARY_SCOPE)).toBe(true)
    expect(isScopeComplete(scope({ kind: 'notebooks' }))).toBe(false)
    expect(isScopeComplete(scope({ kind: 'notebooks', notebook_ids: ['notebook:1'] }))).toBe(true)
    expect(isScopeComplete(scope({ kind: 'tag' }))).toBe(false)
    expect(isScopeComplete(scope({ kind: 'tag', tag: 'physics' }))).toBe(true)
    expect(isScopeComplete(scope({ kind: 'collection' }))).toBe(false)
    expect(isScopeComplete(scope({ kind: 'collection', collection_id: 'collection:1' }))).toBe(true)
  })
})

describe('normalizeScope', () => {
  it('drops the fields of the kinds that were not chosen', () => {
    expect(
      normalizeScope({ kind: 'tag', notebook_ids: ['notebook:1'], tag: 'physics', collection_id: 'collection:1' })
    ).toEqual({ kind: 'tag', notebook_ids: [], tag: 'physics', collection_id: null })
  })
})
