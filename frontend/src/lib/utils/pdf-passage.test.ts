import { describe, expect, it } from 'vitest'

import {
  buildPdfTextIndex,
  compactText,
  findPassageInPdf,
  isPdfPath,
  itemsInRange,
  looksLikePdf,
  pageForOffset,
} from './pdf-passage'

// Text items as pdf.js reports them: broken at line ends, a word hyphenated
// across lines, a ligature, empty items between runs.
const PAGES: string[][] = [
  ['Annual Report 2025', '', 'Introduction to the lighthouse survey.'],
  [
    'The lighthouse at Cape Verity was first lit in 1874. Its lamp',
    'burned whale oil until 1902, when it was con-',
    'verted to kerosene. Keepers rotated every three',
    'months because the rock had no fresh water.',
  ],
  ['Appendix: the ﬁnal inspection was carried out in spring.'],
]

describe('compactText', () => {
  it('keeps only lowercased letters and digits, NFKC-normalized', () => {
    expect(compactText('Con-\nverted, to  **kerosene**!')).toBe('convertedtokerosene')
    expect(compactText('ﬁnal')).toBe('final')
    expect(compactText('Café 42')).toBe('café42')
  })
})

describe('findPassageInPdf', () => {
  const index = buildPdfTextIndex(PAGES)

  it('finds a passage across line breaks and hyphenation', () => {
    const match = findPassageInPdf(index, 'when it was converted to kerosene. Keepers rotated every three months')
    expect(match).not.toBeNull()
    expect(match!.page).toBe(1)
    expect(index.text.slice(match!.start, match!.end)).toBe(
      compactText('when it was converted to kerosene. Keepers rotated every three months')
    )
  })

  it('matches markdown text and ligatures', () => {
    const match = findPassageInPdf(index, '**Appendix:** the final inspection was carried out')
    expect(match?.page).toBe(2)
  })

  it('falls back to the first words when the rest differs', () => {
    const passage =
      'The lighthouse at Cape Verity was first lit in 1874. Its lamp burned whale oil — remainder rewritten by the extractor'
    const match = findPassageInPdf(index, passage)
    expect(match?.page).toBe(1)
    expect(match!.start).toBe(index.pageStarts[1])
  })

  it('skips a leading word fragment', () => {
    const match = findPassageInPdf(index, 'ouse at Cape Verity was first lit in 1874 and more text that is not there')
    expect(match?.page).toBe(1)
  })

  it('returns null when the passage is not in the document or too short', () => {
    expect(findPassageInPdf(index, 'An entirely different sentence about submarines and coral')).toBeNull()
    expect(findPassageInPdf(index, 'lamp')).toBeNull()
    expect(findPassageInPdf(index, '')).toBeNull()
    expect(findPassageInPdf(buildPdfTextIndex([]), 'anything at all here')).toBeNull()
  })
})

describe('itemsInRange', () => {
  it('returns the items of a page that overlap the match, ignoring empty items', () => {
    const index = buildPdfTextIndex(PAGES)
    const match = findPassageInPdf(index, 'converted to kerosene. Keepers rotated')!
    expect(itemsInRange(PAGES[1], index.pageStarts[1], match)).toEqual([1, 2])
    // The same page with an extra empty item: shifted index, same text.
    expect(itemsInRange(['', ...PAGES[1]], index.pageStarts[1], match)).toEqual([2, 3])
    expect(itemsInRange(PAGES[0], index.pageStarts[0], match)).toEqual([])
  })
})

describe('helpers', () => {
  it('pageForOffset', () => {
    const index = buildPdfTextIndex(PAGES)
    expect(pageForOffset(index, 0)).toBe(0)
    expect(pageForOffset(index, index.pageStarts[2])).toBe(2)
    expect(pageForOffset(index, index.pageStarts[2] - 1)).toBe(1)
  })

  it('looksLikePdf and isPdfPath', () => {
    expect(looksLikePdf(new TextEncoder().encode('%PDF-1.7\n...'))).toBe(true)
    expect(looksLikePdf(new TextEncoder().encode('<html>'))).toBe(false)
    expect(isPdfPath('/data/uploads/Report.PDF')).toBe(true)
    expect(isPdfPath('/data/uploads/report.pdf.txt')).toBe(false)
    expect(isPdfPath(null)).toBe(false)
  })
})
