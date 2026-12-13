import { describe, expect, it } from 'vitest'
import { filterResultsByTag, itemHasTag } from './tag-filter'

const assignments = {
  'source:1': ['physics', 'draft'],
  'note:1': ['physics'],
  'source:2': ['history'],
}

describe('itemHasTag', () => {
  it('matches everything when no tag is selected', () => {
    expect(itemHasTag('source:9', null, assignments)).toBe(true)
  })

  it('matches only items that carry the tag', () => {
    expect(itemHasTag('source:1', 'physics', assignments)).toBe(true)
    expect(itemHasTag('source:2', 'physics', assignments)).toBe(false)
    expect(itemHasTag('source:9', 'physics', assignments)).toBe(false)
    expect(itemHasTag('source:1', 'physics', undefined)).toBe(false)
  })
})

describe('filterResultsByTag', () => {
  const results = [
    { id: 'source_embedding:a', parent_id: 'source:1' },
    { id: 'source_insight:b', parent_id: 'source:2' },
    { id: 'note:1', parent_id: null },
    { id: 'source:2' },
  ]

  it('returns the results untouched without a tag', () => {
    expect(filterResultsByTag(results, null, assignments)).toBe(results)
  })

  // A chunk or insight has no tags of its own: its source or note does.
  it('keeps results whose parent, or own id, carries the tag', () => {
    expect(filterResultsByTag(results, 'physics', assignments).map((r) => r.id)).toEqual([
      'source_embedding:a',
      'note:1',
    ])
    expect(filterResultsByTag(results, 'history', assignments).map((r) => r.id)).toEqual([
      'source_insight:b',
      'source:2',
    ])
  })
})
