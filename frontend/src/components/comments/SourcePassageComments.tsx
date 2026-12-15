'use client'

import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { MessageSquarePlus } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { CommentsDialog } from './CommentsButton'
import { useCommentThreads } from '@/lib/hooks/use-comments'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { CommentAnchor } from '@/lib/api/comments'

const HIGHLIGHT_NAME = 'comment-anchor'
const MAX_QUOTE = 2000
const CONTEXT = 40

/** Code-point offset of a JavaScript string index (what the API counts in). */
function codePoints(text: string, index: number): number {
  return Array.from(text.slice(0, index)).length
}

const squash = (value: string) => value.replace(/\s+/g, '')

/**
 * Where a quoted passage sits in the source's full text, as code-point
 * offsets. When it appears more than once, the occurrence whose preceding
 * text matches the selection's context wins. Null when the rendered text
 * differs from the stored text (Markdown markup inside the passage).
 */
export function locateQuote(
  fullText: string,
  quote: string,
  prefix = ''
): { start: number; end: number } | null {
  if (!quote) return null
  const hits: number[] = []
  for (let i = fullText.indexOf(quote); i >= 0; i = fullText.indexOf(quote, i + 1)) {
    hits.push(i)
    if (hits.length > 50) break
  }
  if (hits.length === 0) return null
  const tail = squash(prefix).slice(-16)
  const matching = tail
    ? hits.find(i => squash(fullText.slice(Math.max(0, i - 200), i)).endsWith(tail))
    : undefined
  const best = matching ?? hits[0]
  return { start: codePoints(fullText, best), end: codePoints(fullText, best + quote.length) }
}

interface TextMap {
  chars: string
  nodes: { node: Text; offset: number }[]
}

/** Every non-space character under `root`, with the text node it is in. */
function mapText(root: HTMLElement): TextMap {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT)
  const nodes: TextMap['nodes'] = []
  let chars = ''
  for (let node = walker.nextNode() as Text | null; node; node = walker.nextNode() as Text | null) {
    const value = node.nodeValue ?? ''
    for (let i = 0; i < value.length; i++) {
      if (!/\s/.test(value[i])) {
        chars += value[i]
        nodes.push({ node, offset: i })
      }
    }
  }
  return { chars, nodes }
}

/** A DOM range around a passage in `root`, ignoring differences in spacing. */
export function findPassageRange(root: HTMLElement, quote: string): Range | null {
  const needle = squash(quote)
  if (!needle) return null
  const map = mapText(root)
  const at = map.chars.indexOf(needle)
  if (at < 0) return null
  const first = map.nodes[at]
  const last = map.nodes[at + needle.length - 1]
  const range = document.createRange()
  range.setStart(first.node, first.offset)
  range.setEnd(last.node, last.offset + 1)
  return range
}

interface HighlightRegistry {
  set: (name: string, value: unknown) => void
  delete: (name: string) => void
}

function highlights(): { registry: HighlightRegistry; Highlight: new (...r: Range[]) => unknown } | null {
  const css = (globalThis as { CSS?: { highlights?: HighlightRegistry } }).CSS
  const Highlight = (globalThis as { Highlight?: new (...r: Range[]) => unknown }).Highlight
  return css?.highlights && Highlight ? { registry: css.highlights, Highlight } : null
}

interface SourcePassageCommentsProps {
  notebookId: string
  sourceId: string
  fullText: string
  children: ReactNode
}

/**
 * Wraps a source's text: select a passage to comment on it, and passages
 * with open comments are highlighted (CSS Custom Highlights, so the text
 * itself is never changed).
 */
export function SourcePassageComments({
  notebookId,
  sourceId,
  fullText,
  children,
}: SourcePassageCommentsProps) {
  const { t } = useTranslation()
  const ref = useRef<HTMLDivElement>(null)
  const [selection, setSelection] = useState<{ anchor: CommentAnchor; top: number; left: number } | null>(
    null
  )
  const [anchor, setAnchor] = useState<CommentAnchor | null>(null)
  const target = { kind: 'source' as const, id: sourceId }
  const { data } = useCommentThreads(notebookId, target, !!notebookId)

  useEffect(() => {
    const api = highlights()
    const root = ref.current
    if (!api || !root) return
    const ranges = (data?.threads ?? [])
      .filter(th => !th.resolved && th.anchor?.quote)
      .map(th => findPassageRange(root, th.anchor!.quote))
      .filter((r): r is Range => r !== null)
    if (ranges.length) api.registry.set(HIGHLIGHT_NAME, new api.Highlight(...ranges))
    else api.registry.delete(HIGHLIGHT_NAME)
    return () => api.registry.delete(HIGHLIGHT_NAME)
  }, [data, fullText])

  const onMouseUp = useCallback(() => {
    const root = ref.current
    const sel = window.getSelection()
    if (!root || !sel || sel.isCollapsed || sel.rangeCount === 0) {
      setSelection(null)
      return
    }
    const range = sel.getRangeAt(0)
    if (!root.contains(range.commonAncestorContainer)) {
      setSelection(null)
      return
    }
    const quote = sel.toString().trim().slice(0, MAX_QUOTE)
    if (!quote) {
      setSelection(null)
      return
    }
    const before = document.createRange()
    before.setStart(root, 0)
    before.setEnd(range.startContainer, range.startOffset)
    const after = document.createRange()
    after.setStart(range.endContainer, range.endOffset)
    after.setEnd(root, root.childNodes.length)
    const prefix = before.toString().slice(-CONTEXT)
    const suffix = after.toString().slice(0, CONTEXT)
    const located = locateQuote(fullText, quote, prefix)
    const box = range.getBoundingClientRect()
    const outer = root.getBoundingClientRect()
    setSelection({
      anchor: { quote, prefix, suffix, start: located?.start ?? null, end: located?.end ?? null },
      top: box.bottom - outer.top + 4,
      left: Math.max(0, box.left - outer.left),
    })
  }, [fullText])

  return (
    <div className="relative" ref={ref} onMouseUp={onMouseUp} data-testid="source-passage-comments">
      <style>{`::highlight(${HIGHLIGHT_NAME}) { background-color: var(--warn-tint); }`}</style>
      {children}
      {selection && (
        <Button
          type="button"
          size="sm"
          className="absolute z-20 h-7 gap-1 px-2 shadow-md"
          style={{ top: selection.top, left: selection.left }}
          title={t('collab.comments.commentOnSelectionHint')}
          onMouseDown={event => event.preventDefault()}
          onClick={() => {
            setAnchor(selection.anchor)
            setSelection(null)
          }}
        >
          <MessageSquarePlus className="h-3.5 w-3.5" />
          {t('collab.comments.commentOnSelection')}
        </Button>
      )}
      <CommentsDialog
        notebookId={notebookId}
        target={target}
        anchor={anchor}
        open={anchor !== null}
        onOpenChange={open => {
          if (!open) setAnchor(null)
        }}
      />
    </div>
  )
}
