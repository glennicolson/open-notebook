import { describe, expect, it, vi, beforeEach } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

import { VerifiedMarkdown } from './VerifiedMarkdown'
import { useCitationPrefsStore } from '@/lib/stores/citation-prefs-store'
import type { VerificationResult } from '@/lib/types/citations'
import { convertReferencesToCompactMarkdown } from '@/lib/utils/source-references'

const ANSWER =
  'The lighthouse was first lit in 1874 [source:light]. Keepers were paid in gold [source:ghost]. ' +
  'The Eiffel Tower in Paris was completed in 1889.'

const RESULT: VerificationResult = {
  version: '1',
  summary: {
    cited_sentences: 2, supported: 1, partially_supported: 0, unsupported: 0,
    citation_not_found: 1, uncited: 1, quotes_checked: 0, quotes_not_found: 0, citations: 2,
  },
  sentences: [
    {
      index: 0, start: 0, end: 51, text: 'The lighthouse was first lit in 1874.', status: 'supported', score: 1,
      method: 'lexical', flags: [], quotes: [], match: null,
      citations: [{
        index: 0, ref_type: 'source', ref_id: 'source:light', marker: '[source:light]', status: 'supported',
        score: 1, in_context: true,
        match: {
          passage_id: 'source:light#0-52', ref_id: 'source:light', kind: 'source', parent_id: 'source:light',
          char_start: 0, char_end: 52, text: 'The lighthouse at Cape Verity was first lit in 1874.', score: 1, located: true,
        },
      }],
    },
    {
      index: 1, start: 52, end: 93, text: 'Keepers were paid in gold.', status: 'citation_not_found', score: 0,
      method: 'none', flags: ['citation_not_found'], quotes: [], match: null,
      citations: [{
        index: 0, ref_type: 'source', ref_id: 'source:ghost', marker: '[source:ghost]', status: 'citation_not_found',
        score: 0, in_context: false, match: null,
      }],
    },
    {
      index: 2, start: 94, end: 142, text: 'The Eiffel Tower in Paris was completed in 1889.', status: 'uncited',
      score: 0, method: 'none', flags: [], quotes: [], match: null, citations: [],
    },
  ],
  tiers: ['lexical'],
  passage_count: 1,
  notes: [],
}

const markdown = convertReferencesToCompactMarkdown(ANSWER, 'References')

describe('VerifiedMarkdown', () => {
  beforeEach(() => {
    useCitationPrefsStore.setState({ underlineFlagged: false })
  })

  it('draws a status mark on each citation and none in the reference list', () => {
    render(<VerifiedMarkdown markdown={markdown} result={RESULT} onReferenceClick={vi.fn()} />)

    const supported = screen.getByRole('img', { name: 'citations.statusSupported' })
    const missing = screen.getByRole('img', { name: 'citations.statusNotFound' })
    expect(supported.closest('button')).toHaveTextContent('1')
    expect(missing.closest('button')).toHaveTextContent('2')
    // Two inline chips with marks; the two reference-list entries have none.
    expect(screen.getAllByRole('img')).toHaveLength(2)
    expect(screen.getAllByRole('button').length).toBe(4)
  })

  it('marks a citation whose passage changed after the answer as possibly out of date', () => {
    const stale = { ...RESULT, stale_passages: ['source:light#0-52'] }
    render(<VerifiedMarkdown markdown={markdown} result={stale} onReferenceClick={vi.fn()} />)
    const mark = screen.getByRole('img', { name: 'citations.staleHint' })
    expect(mark.closest('button')).toHaveTextContent('1')
    expect(screen.getAllByTestId('citation-stale')).toHaveLength(1)
    expect(screen.getByTestId('citation-summary')).toHaveTextContent('citations.countStale')
  })

  it('shows nothing stale without flagged passages', () => {
    render(<VerifiedMarkdown markdown={markdown} result={RESULT} onReferenceClick={vi.fn()} />)
    expect(screen.queryByTestId('citation-stale')).toBeNull()
    expect(screen.getByTestId('citation-summary')).not.toHaveTextContent('citations.countStale')
  })

  it('hands back the supporting passage on click, when there is one', () => {
    const onReferenceClick = vi.fn()
    render(<VerifiedMarkdown markdown={markdown} result={RESULT} onReferenceClick={onReferenceClick} />)

    fireEvent.click(screen.getByRole('img', { name: 'citations.statusSupported' }).closest('button')!)
    expect(onReferenceClick).toHaveBeenLastCalledWith('source', 'light', { sourceId: 'source:light', start: 0, end: 52 })

    fireEvent.click(screen.getByRole('img', { name: 'citations.statusNotFound' }).closest('button')!)
    expect(onReferenceClick).toHaveBeenLastCalledWith('source', 'ghost', undefined)
  })

  it('summarises the answer and underlines flagged statements on request', () => {
    const { container } = render(<VerifiedMarkdown markdown={markdown} result={RESULT} onReferenceClick={vi.fn()} />)

    const summary = screen.getByTestId('citation-summary')
    expect(summary).toHaveTextContent('citations.summary')
    expect(summary).toHaveTextContent('citations.countNotFound')
    expect(summary).toHaveTextContent('citations.countUncited')
    expect(container.querySelectorAll('[data-claim-status]')).toHaveLength(0)

    fireEvent.click(screen.getByRole('checkbox'))
    const flagged = [...container.querySelectorAll('[data-claim-status]')]
    expect(flagged.map(node => [node.getAttribute('data-claim-status'), node.textContent])).toEqual([
      ['citation_not_found', 'Keepers were paid in gold'],
      ['uncited', 'The Eiffel Tower in Paris was completed in 1889'],
    ])
    expect(flagged[0].className).toContain('decoration-wavy')
    expect(useCitationPrefsStore.getState().underlineFlagged).toBe(true)
  })

  it('shows no summary when the answer has nothing to verify', () => {
    const empty: VerificationResult = {
      ...RESULT,
      summary: { ...RESULT.summary, cited_sentences: 0, supported: 0, citation_not_found: 0, uncited: 0 },
      sentences: [],
    }
    render(<VerifiedMarkdown markdown="Hello there." result={empty} onReferenceClick={vi.fn()} />)
    expect(screen.queryByTestId('citation-summary')).toBeNull()
  })
})
