import { describe, expect, it } from 'vitest'

import { filenameFromDisposition } from './download'

describe('filenameFromDisposition', () => {
  it('reads plain and encoded file names', () => {
    expect(filenameFromDisposition('attachment; filename="deck.apkg"')).toBe('deck.apkg')
    expect(filenameFromDisposition('attachment; filename=cards.csv')).toBe('cards.csv')
    expect(filenameFromDisposition("attachment; filename=\"x.md\"; filename*=UTF-8''r%C3%A9sum%C3%A9.md")).toBe('résumé.md')
    expect(filenameFromDisposition("attachment; filename*=UTF-8''%E0%A4%A")).toBe('%E0%A4%A')
  })

  it('returns null without a name', () => {
    expect(filenameFromDisposition(undefined)).toBeNull()
    expect(filenameFromDisposition('inline')).toBeNull()
  })
})
