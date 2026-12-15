/**
 * Find a cited passage in the text of a PDF.
 *
 * The passage comes from the source's extracted text (markdown, reflowed),
 * the PDF text from pdf.js text items (one per run of glyphs, broken at line
 * ends, words hyphenated across lines). Both sides are reduced to their
 * letters and digits only, lowercased and NFKC-normalized (so ligatures such
 * as "ﬁ" match "fi"): whitespace, line breaks, hyphens and markdown syntax
 * then no longer matter.
 *
 * Search order: the whole passage, then its first 12, 8 and 5 words, each
 * also with the first word or two skipped (a chunk may begin mid-word). A
 * prefix must be at least 12 characters long once compacted, so a short
 * common phrase does not land on the wrong page.
 */

const NOT_ALNUM = /[^\p{L}\p{N}]+/gu

/** Letters and digits only, lowercased, NFKC-normalized. */
export function compactText(text: string): string {
  return text.normalize('NFKC').toLowerCase().replace(NOT_ALNUM, '')
}

export interface PdfTextIndex {
  /** Compacted text of the whole document. */
  text: string
  /** Offset in `text` where each page starts. */
  pageStarts: number[]
}

/** Index the text items of each page (pdf.js `TextItem.str` values). */
export function buildPdfTextIndex(pages: string[][]): PdfTextIndex {
  const parts: string[] = []
  const pageStarts: number[] = []
  let length = 0
  for (const items of pages) {
    pageStarts.push(length)
    for (const item of items) {
      const compact = compactText(item)
      parts.push(compact)
      length += compact.length
    }
  }
  return { text: parts.join(''), pageStarts }
}

export interface PdfPassageMatch {
  /** Compacted-text range of the match in the whole document. */
  start: number
  end: number
  /** 0-based page where the match starts. */
  page: number
}

const MIN_PREFIX_CHARS = 12
const PREFIX_WORDS = [12, 8, 5]

/** 0-based page holding a document offset. */
export function pageForOffset(index: PdfTextIndex, offset: number): number {
  let low = 0
  let high = index.pageStarts.length - 1
  let page = 0
  while (low <= high) {
    const mid = (low + high) >> 1
    if (index.pageStarts[mid] <= offset) {
      page = mid
      low = mid + 1
    } else {
      high = mid - 1
    }
  }
  return page
}

export function findPassageInPdf(index: PdfTextIndex, passage: string): PdfPassageMatch | null {
  const fullCompact = compactText(passage)
  if (!fullCompact || !index.text) return null
  const match = (start: number, length: number): PdfPassageMatch => ({
    start,
    end: Math.min(index.text.length, start + length),
    page: pageForOffset(index, start),
  })

  if (fullCompact.length >= MIN_PREFIX_CHARS) {
    const at = index.text.indexOf(fullCompact)
    if (at >= 0) return match(at, fullCompact.length)
  }

  const words = passage.split(/\s+/).map(compactText).filter(Boolean)
  for (const skip of [0, 1, 2]) {
    const rest = words.slice(skip)
    if (rest.length === 0) break
    // Length of the passage from the skipped word on, to size the highlight.
    const restLength = rest.join('').length
    for (const n of PREFIX_WORDS) {
      if (rest.length < n && n !== PREFIX_WORDS[PREFIX_WORDS.length - 1]) continue
      const prefix = rest.slice(0, n).join('')
      if (prefix.length < MIN_PREFIX_CHARS) continue
      const at = index.text.indexOf(prefix)
      if (at >= 0) return match(at, restLength)
    }
  }
  return null
}

/**
 * Indexes of the items of one page that overlap a match.
 *
 * `pageItems` are that page's text item strings in text-layer order;
 * `pageStart` is the page's offset in the document index. Empty items take no
 * room, so an item list with or without them gives the same offsets.
 */
export function itemsInRange(
  pageItems: string[],
  pageStart: number,
  match: Pick<PdfPassageMatch, 'start' | 'end'>
): number[] {
  const hits: number[] = []
  let offset = pageStart
  pageItems.forEach((item, i) => {
    const length = compactText(item).length
    const itemStart = offset
    const itemEnd = offset + length
    offset = itemEnd
    if (length > 0 && itemStart < match.end && itemEnd > match.start) hits.push(i)
  })
  return hits
}

/** Whether a byte prefix is a PDF file (`%PDF-` within the first 1 KiB). */
export function looksLikePdf(bytes: Uint8Array): boolean {
  const head = String.fromCharCode(...bytes.subarray(0, 1024))
  return head.includes('%PDF-')
}

/** Whether a stored file path names a PDF. */
export function isPdfPath(path: string | null | undefined): boolean {
  return !!path && /\.pdf$/i.test(path)
}
