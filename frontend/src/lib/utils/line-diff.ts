/**
 * A small line diff (longest common subsequence), for comparing two versions
 * of a Studio output. Pure and synchronous: the input is capped so the
 * O(n·m) table stays bounded (2000 × 2000 lines ≈ 8 MB).
 */

export type DiffOp = 'equal' | 'add' | 'remove'

export interface DiffLine {
  op: DiffOp
  text: string
  /** Line number in the old text (1-based), for equal and removed lines. */
  oldNumber?: number
  /** Line number in the new text (1-based), for equal and added lines. */
  newNumber?: number
}

export interface LineDiff {
  lines: DiffLine[]
  added: number
  removed: number
  /** True when either text had more lines than the cap; the rest is not compared. */
  truncated: boolean
}

export const MAX_DIFF_LINES = 2000

export function splitLines(text: string | null | undefined): string[] {
  if (!text) return []
  const lines = text.replace(/\r\n?/g, '\n').split('\n')
  // A trailing newline does not make an extra, empty line.
  if (lines[lines.length - 1] === '') lines.pop()
  return lines
}

export function diffLines(
  before: string | null | undefined,
  after: string | null | undefined,
  maxLines: number = MAX_DIFF_LINES
): LineDiff {
  const allOld = splitLines(before)
  const allNew = splitLines(after)
  const truncated = allOld.length > maxLines || allNew.length > maxLines
  const a = allOld.slice(0, maxLines)
  const b = allNew.slice(0, maxLines)

  // Common head and tail need no table.
  let head = 0
  while (head < a.length && head < b.length && a[head] === b[head]) head++
  let tail = 0
  while (
    tail < a.length - head &&
    tail < b.length - head &&
    a[a.length - 1 - tail] === b[b.length - 1 - tail]
  ) {
    tail++
  }

  const midA = a.slice(head, a.length - tail)
  const midB = b.slice(head, b.length - tail)
  const n = midA.length
  const m = midB.length
  const width = m + 1
  // lcs[i * width + j] = length of the LCS of midA[i..] and midB[j..].
  const lcs = new Uint16Array((n + 1) * width)
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) {
      lcs[i * width + j] =
        midA[i] === midB[j]
          ? lcs[(i + 1) * width + j + 1] + 1
          : Math.max(lcs[(i + 1) * width + j], lcs[i * width + j + 1])
    }
  }

  const lines: DiffLine[] = []
  let added = 0
  let removed = 0
  for (let k = 0; k < head; k++) {
    lines.push({ op: 'equal', text: a[k], oldNumber: k + 1, newNumber: k + 1 })
  }
  let i = 0
  let j = 0
  while (i < n || j < m) {
    if (i < n && j < m && midA[i] === midB[j]) {
      lines.push({ op: 'equal', text: midA[i], oldNumber: head + i + 1, newNumber: head + j + 1 })
      i++
      j++
    } else if (i < n && (j === m || lcs[(i + 1) * width + j] >= lcs[i * width + j + 1])) {
      // On a tie, removals come before additions (old line, then its replacement).
      lines.push({ op: 'remove', text: midA[i], oldNumber: head + i + 1 })
      removed++
      i++
    } else {
      lines.push({ op: 'add', text: midB[j], newNumber: head + j + 1 })
      added++
      j++
    }
  }
  for (let k = 0; k < tail; k++) {
    const oldIndex = a.length - tail + k
    const newIndex = b.length - tail + k
    lines.push({ op: 'equal', text: a[oldIndex], oldNumber: oldIndex + 1, newNumber: newIndex + 1 })
  }

  return { lines, added, removed, truncated }
}
