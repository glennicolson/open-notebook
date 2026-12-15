/**
 * Remark plugins and helpers that lay a citation verification result
 * (ADR-022) over rendered markdown:
 *
 * - `remarkCitationStatus` tags each citation link with the verdict for that
 *   occurrence, so the link component can draw a status mark and open the
 *   supporting passage;
 * - `remarkClaimFlags` wraps unsupported and uncited sentences so they can be
 *   underlined;
 * - `remarkHighlightRange` marks a character range of the rendered text, used
 *   to show the supporting passage inside a source.
 *
 * All three only add `data.hName` / `data.hProperties` to mdast nodes, the
 * same mechanism `remarkCitations` uses, and never touch code or raw HTML.
 */
import type {
  CitationStatus,
  CitationVerdict,
  PassageHighlight,
  SentenceStatus,
  VerificationResult,
} from '@/lib/types/citations'

interface Point {
  offset?: number
}

export interface MdNode {
  type: string
  value?: string
  url?: string
  children?: MdNode[]
  position?: { start: Point; end: Point }
  data?: {
    hName?: string
    hProperties?: Record<string, string>
  }
}

const REF_HREF = /^#ref-(source_insight|source|note)-(.+)$/
const NO_DESCENT = new Set(['code', 'inlineCode', 'html', 'math', 'inlineMath', 'definition'])

/** `source:abc` for `#ref-source-abc`; `null` for any other link. */
export function refIdFromHref(href?: string): string | null {
  const match = href ? REF_HREF.exec(href) : null
  return match ? `${match[1]}:${match[2]}` : null
}

// --- offsets -----------------------------------------------------------------

/** Convert a code-point offset (Python) into a UTF-16 offset (JavaScript). */
export function codePointToUtf16Offset(text: string, codePoints: number): number {
  if (codePoints <= 0) return 0
  let units = 0
  let seen = 0
  while (units < text.length && seen < codePoints) {
    const code = text.charCodeAt(units)
    units += code >= 0xd800 && code <= 0xdbff && units + 1 < text.length ? 2 : 1
    seen++
  }
  return units
}

// --- citation status ---------------------------------------------------------

export const CITE_STATUS_ATTRIBUTE = 'data-cite-status'
export const CITE_STALE_ATTRIBUTE = 'data-cite-stale'

/** Whether a verdict's supporting passage changed after the answer. */
export function isStaleVerdict(verdict: CitationVerdict, stale: ReadonlySet<string>): boolean {
  return !!verdict.match?.passage_id && stale.has(verdict.match.passage_id)
}

/** How many citations of an answer point at text that changed since. */
export function countStaleCitations(result?: VerificationResult | null): number {
  const stale = new Set(result?.stale_passages ?? [])
  if (stale.size === 0) return 0
  let count = 0
  for (const sentence of result?.sentences ?? []) {
    for (const verdict of sentence.citations) {
      if (isStaleVerdict(verdict, stale)) count += 1
    }
  }
  return count
}

/**
 * Tag citation links with their verdict. The n-th link to a record gets the
 * n-th verdict for that record, which is the order both sides read the answer
 * in. Links beyond the verdicts (the appended reference list) get no status.
 */
export function remarkCitationStatus(result?: VerificationResult | null) {
  return (tree: MdNode): void => {
    if (!result) return
    const stale = new Set(result.stale_passages ?? [])
    const queues = new Map<string, CitationVerdict[]>()
    for (const sentence of result.sentences) {
      for (const verdict of sentence.citations) {
        const queue = queues.get(verdict.ref_id)
        if (queue) queue.push(verdict)
        else queues.set(verdict.ref_id, [verdict])
      }
    }
    const visit = (node: MdNode): void => {
      if (node.type === 'link') {
        const verdict = queues.get(refIdFromHref(node.url) ?? '')?.shift()
        if (verdict) {
          const properties: Record<string, string> = { [CITE_STATUS_ATTRIBUTE]: verdict.status }
          if (isStaleVerdict(verdict, stale)) properties[CITE_STALE_ATTRIBUTE] = 'true'
          const match = verdict.match
          if (match && match.located && match.kind === 'source') {
            properties['data-cite-source'] = match.parent_id || match.ref_id
            properties['data-cite-start'] = String(match.char_start)
            properties['data-cite-end'] = String(match.char_end)
          }
          node.data = { ...node.data, hProperties: { ...node.data?.hProperties, ...properties } }
        }
        return
      }
      if (!NO_DESCENT.has(node.type)) node.children?.forEach(visit)
    }
    visit(tree)
  }
}

/** Read what `remarkCitationStatus` put on a link, from its rendered props. */
export function readCitationProps(props: Record<string, unknown>): {
  status: CitationStatus | null
  highlight: PassageHighlight | null
  stale: boolean
} {
  const status = props[CITE_STATUS_ATTRIBUTE]
  const sourceId = props['data-cite-source']
  const start = Number(props['data-cite-start'])
  const end = Number(props['data-cite-end'])
  return {
    stale: props[CITE_STALE_ATTRIBUTE] === 'true',
    status: typeof status === 'string' ? (status as CitationStatus) : null,
    highlight:
      typeof sourceId === 'string' && Number.isFinite(start) && Number.isFinite(end) && end > start
        ? { sourceId, start, end }
        : null,
  }
}

// --- flagged claims ----------------------------------------------------------

const FLAGGED: ReadonlySet<SentenceStatus> = new Set(['unsupported', 'citation_not_found', 'uncited'])
const BLOCKS = new Set(['paragraph', 'heading', 'tableCell'])
// Letters and digits in any script: matching ignores punctuation, whitespace
// and markdown syntax, which the two sides normalise differently.
const SKELETON_CHARACTER = /[\p{L}\p{N}]/u

interface Piece {
  node: MdNode
  parent: MdNode
  /** For each skeleton character contributed by this node, its index in `node.value`. */
  indexes: number[]
  /** Offset of this node's first skeleton character within the block. */
  from: number
}

function skeletonOf(text: string): string {
  let out = ''
  for (const character of text) {
    if (SKELETON_CHARACTER.test(character)) out += character.toLowerCase()
  }
  return out
}

function collectPieces(block: MdNode): { skeleton: string; pieces: Piece[] } {
  const pieces: Piece[] = []
  let skeleton = ''
  const walk = (parent: MdNode): void => {
    for (const node of parent.children ?? []) {
      if (node.type === 'text' && typeof node.value === 'string') {
        const indexes: number[] = []
        const from = skeleton.length
        for (let index = 0; index < node.value.length; ) {
          const codePoint = node.value.codePointAt(index) ?? 0
          const character = String.fromCodePoint(codePoint)
          if (SKELETON_CHARACTER.test(character)) {
            // toLowerCase() can change length (e.g. "İ"); keep one index per unit.
            for (const unit of character.toLowerCase()) {
              skeleton += unit
              indexes.push(index)
            }
          }
          index += character.length
        }
        pieces.push({ node, parent, indexes, from })
      } else if (node.type === 'link' && refIdFromHref(node.url)) {
        // A citation's label is not part of the claim.
      } else if (!NO_DESCENT.has(node.type)) {
        walk(node)
      }
    }
  }
  walk(block)
  return { skeleton, pieces }
}

function flagNode(value: string, status: SentenceStatus): MdNode {
  return {
    type: 'claimFlag',
    data: { hName: 'span', hProperties: { 'data-claim-status': status } },
    children: [{ type: 'text', value }],
  }
}

/**
 * Wrap the text of unsupported and uncited sentences in
 * `<span data-claim-status="...">`. Sentences are located by their letters and
 * digits only, so markdown emphasis, citation chips and punctuation between
 * the verifier's view of the sentence and the rendered text do not matter.
 */
export function remarkClaimFlags(result?: VerificationResult | null) {
  return (tree: MdNode): void => {
    const flagged = (result?.sentences ?? [])
      .filter(sentence => FLAGGED.has(sentence.status))
      .map(sentence => ({ status: sentence.status, skeleton: skeletonOf(sentence.text) }))
      .filter(sentence => sentence.skeleton.length >= 8)
    if (flagged.length === 0) return

    const remaining = [...flagged]
    const visit = (node: MdNode): void => {
      if (BLOCKS.has(node.type)) {
        flagBlock(node, remaining)
        return
      }
      if (!NO_DESCENT.has(node.type)) node.children?.forEach(visit)
    }
    visit(tree)
  }
}

function flagBlock(block: MdNode, remaining: Array<{ status: SentenceStatus; skeleton: string }>): void {
  const { skeleton, pieces } = collectPieces(block)
  if (!skeleton) return

  // Ranges of the block's skeleton to flag, in order.
  const ranges: Array<{ from: number; to: number; status: SentenceStatus }> = []
  let cursor = 0
  for (let index = 0; index < remaining.length; ) {
    const found = skeleton.indexOf(remaining[index].skeleton, cursor)
    if (found < 0) {
      index++
      continue
    }
    ranges.push({ from: found, to: found + remaining[index].skeleton.length, status: remaining[index].status })
    cursor = found + remaining[index].skeleton.length
    remaining.splice(index, 1)
  }
  if (ranges.length === 0) return

  for (const piece of pieces) {
    const value = piece.node.value ?? ''
    const parts: MdNode[] = []
    let consumed = 0
    for (const range of ranges) {
      const first = Math.max(range.from, piece.from) - piece.from
      const last = Math.min(range.to, piece.from + piece.indexes.length) - piece.from - 1
      if (first > last) continue
      const start = piece.indexes[first]
      const lastIndex = piece.indexes[last]
      const end = lastIndex + String.fromCodePoint(value.codePointAt(lastIndex) ?? 0).length
      if (start > consumed) parts.push({ type: 'text', value: value.slice(consumed, start) })
      parts.push(flagNode(value.slice(start, end), range.status))
      consumed = end
    }
    if (parts.length === 0) continue
    if (consumed < value.length) parts.push({ type: 'text', value: value.slice(consumed) })
    const siblings = piece.parent.children ?? []
    siblings.splice(siblings.indexOf(piece.node), 1, ...parts)
  }
}

// --- highlight by offset -----------------------------------------------------

export const HIGHLIGHT_ATTRIBUTE = 'data-citation-highlight'

function highlightNode(value: string): MdNode {
  return {
    type: 'citationHighlight',
    data: { hName: 'mark', hProperties: { [HIGHLIGHT_ATTRIBUTE]: 'true' } },
    children: [{ type: 'text', value }],
  }
}

/** Find `needle` in `haystack` ignoring runs of whitespace; returns a range in `haystack`. */
function findIgnoringWhitespace(haystack: string, needle: string): [number, number] | null {
  const map: number[] = []
  let squeezed = ''
  for (let index = 0; index < haystack.length; index++) {
    if (!/\s/.test(haystack[index])) {
      squeezed += haystack[index]
      map.push(index)
    }
  }
  const target = needle.replace(/\s+/g, '')
  if (!target) return null
  const found = squeezed.indexOf(target)
  return found < 0 ? null : [map[found], map[found + target.length - 1] + 1]
}

/**
 * Wrap the part of the document between two offsets of the markdown source in
 * `<mark data-citation-highlight>`. Offsets are UTF-16 units into the string
 * given to the renderer. Text inside code blocks is left alone.
 */
export function remarkHighlightRange(range?: { start: number; end: number } | null) {
  return (tree: MdNode, file?: { value?: unknown }): void => {
    if (!range || range.end <= range.start) return
    const source = typeof file?.value === 'string' ? file.value : ''

    const visit = (parent: MdNode): void => {
      const children = parent.children
      if (!children) return
      for (let index = 0; index < children.length; index++) {
        const node = children[index]
        if (node.type !== 'text' || typeof node.value !== 'string') {
          if (!NO_DESCENT.has(node.type)) visit(node)
          continue
        }
        const nodeStart = node.position?.start.offset
        const nodeEnd = node.position?.end.offset
        if (nodeStart === undefined || nodeEnd === undefined) continue
        if (nodeEnd <= range.start || nodeStart >= range.end) continue

        let from = 0
        let to = node.value.length
        if (node.value.length === nodeEnd - nodeStart) {
          // The node's text is the source text verbatim: offsets map directly.
          from = Math.max(range.start, nodeStart) - nodeStart
          to = Math.min(range.end, nodeEnd) - nodeStart
        } else if (source) {
          // Markdown changed the text (escapes, entities, trimmed line starts):
          // find the overlapping source text inside the node instead.
          const overlap = source.slice(Math.max(range.start, nodeStart), Math.min(range.end, nodeEnd))
          const located = findIgnoringWhitespace(node.value, overlap)
          if (located) [from, to] = located
        }
        if (to <= from) continue

        const parts: MdNode[] = []
        if (from > 0) parts.push({ type: 'text', value: node.value.slice(0, from) })
        parts.push(highlightNode(node.value.slice(from, to)))
        if (to < node.value.length) parts.push({ type: 'text', value: node.value.slice(to) })
        children.splice(index, 1, ...parts)
        index += parts.length - 1
      }
    }
    visit(tree)
  }
}
