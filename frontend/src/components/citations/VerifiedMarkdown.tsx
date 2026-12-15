'use client'

import { useMemo } from 'react'
import { History } from 'lucide-react'

import { CitationStatusMark } from '@/components/citations/CitationStatusMark'
import { CitationSummary } from '@/components/citations/CitationSummary'
import { useTranslation } from '@/lib/hooks/use-translation'
import { MarkdownRenderer } from '@/components/ui/markdown-renderer'
import { useCitationPrefsStore } from '@/lib/stores/citation-prefs-store'
import type { PassageHighlight, VerificationResult } from '@/lib/types/citations'
import {
  readCitationProps,
  remarkCitationStatus,
  remarkClaimFlags,
} from '@/lib/utils/citation-verification'
import { parseReferenceHref, type ReferenceType } from '@/lib/utils/source-references'

export type VerifiedReferenceClick = (type: ReferenceType, id: string, highlight?: PassageHighlight) => void

type AnchorProps = React.AnchorHTMLAttributes<HTMLAnchorElement> & { children?: React.ReactNode }

/**
 * Link renderer for a verified answer: a citation is a chip with a status
 * mark, and clicking it hands back the supporting passage when one was found.
 */
/** Marks a citation whose passage changed in a re-sync after the answer. */
function StaleMark() {
  const { t } = useTranslation()
  const label = t('citations.staleHint')
  return (
    <span
      role="img"
      aria-label={label}
      title={label}
      data-testid="citation-stale"
      className="ml-0.5 inline-flex size-3.5 items-center justify-center rounded-full bg-warn-tint align-text-top text-warn"
    >
      <History className="size-2.5" strokeWidth={3} aria-hidden="true" />
    </span>
  )
}

export function createVerifiedReferenceLink(onReferenceClick: VerifiedReferenceClick) {
  const VerifiedReferenceLink = ({ href, children, ...props }: AnchorProps) => {
    const reference = parseReferenceHref(href)
    if (!reference) {
      return (
        <a href={href} {...props} target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">
          {children}
        </a>
      )
    }
    const { status, highlight, stale } = readCitationProps(props as Record<string, unknown>)
    return (
      <button
        type="button"
        data-cite-status={status ?? undefined}
        onClick={event => {
          event.preventDefault()
          event.stopPropagation()
          onReferenceClick(reference.type, reference.id, highlight ?? undefined)
        }}
        className="inline cursor-pointer font-medium text-primary hover:underline"
      >
        {children}
        {status && <CitationStatusMark status={status} />}
        {stale && <StaleMark />}
      </button>
    )
  }
  VerifiedReferenceLink.displayName = 'VerifiedReferenceLink'
  return VerifiedReferenceLink
}

const FLAG_CLASSES: Record<string, string> = {
  unsupported: 'underline decoration-destructive decoration-wavy underline-offset-4',
  citation_not_found: 'underline decoration-destructive decoration-wavy underline-offset-4',
  uncited: 'underline decoration-warn decoration-dotted decoration-2 underline-offset-4',
}

// Only flagged-claim spans carry the attribute; every other span is untouched.
function ClaimSpan({ children, ...props }: React.HTMLAttributes<HTMLSpanElement> & { node?: unknown }) {
  const status = (props as Record<string, unknown>)['data-claim-status']
  const { node: _node, ...rest } = props
  void _node
  if (typeof status !== 'string') return <span {...rest}>{children}</span>
  return (
    <span {...rest} className={FLAG_CLASSES[status]}>
      {children}
    </span>
  )
}

interface VerifiedMarkdownProps {
  /** Markdown whose citations are already `#ref-<type>-<id>` links. */
  markdown: string
  result: VerificationResult
  onReferenceClick: VerifiedReferenceClick
}

/** An answer with its verification laid over it, and the summary below. */
export function VerifiedMarkdown({ markdown, result, onReferenceClick }: VerifiedMarkdownProps) {
  const underline = useCitationPrefsStore(state => state.underlineFlagged)

  const plugins = useMemo(
    () => [
      [remarkCitationStatus, result] as [typeof remarkCitationStatus, VerificationResult],
      ...(underline ? [[remarkClaimFlags, result] as [typeof remarkClaimFlags, VerificationResult]] : []),
    ],
    [result, underline]
  )
  const components = useMemo(
    () => ({ a: createVerifiedReferenceLink(onReferenceClick), span: ClaimSpan }),
    [onReferenceClick]
  )

  return (
    <>
      <MarkdownRenderer components={components} remarkPlugins={plugins}>
        {markdown}
      </MarkdownRenderer>
      <CitationSummary result={result} />
    </>
  )
}
