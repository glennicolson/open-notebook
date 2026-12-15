import { describe, expect, it } from 'vitest'

import type { SentenceVerdict, VerificationResult } from '@/lib/types/citations'
import {
  codePointToUtf16Offset,
  readCitationProps,
  refIdFromHref,
  remarkCitationStatus,
  remarkClaimFlags,
  remarkHighlightRange,
  type MdNode,
} from './citation-verification'

const text = (value: string, start?: number): MdNode => ({
  type: 'text',
  value,
  ...(start === undefined ? {} : { position: { start: { offset: start }, end: { offset: start + value.length } } }),
})
const link = (url: string, label: string): MdNode => ({ type: 'link', url, children: [text(label)] })
const paragraph = (...children: MdNode[]): MdNode => ({ type: 'paragraph', children })
const root = (...children: MdNode[]): MdNode => ({ type: 'root', children })

function sentence(partial: Partial<SentenceVerdict>): SentenceVerdict {
  return {
    index: 0, start: 0, end: 0, text: '', status: 'supported', score: 1, method: 'lexical',
    flags: [], citations: [], quotes: [], match: null, ...partial,
  }
}

function result(sentences: SentenceVerdict[]): VerificationResult {
  return {
    version: '1',
    summary: {
      cited_sentences: 0, supported: 0, partially_supported: 0, unsupported: 0,
      citation_not_found: 0, uncited: 0, quotes_checked: 0, quotes_not_found: 0, citations: 0,
    },
    sentences,
    tiers: ['lexical'],
    passage_count: 0,
    notes: [],
  }
}

const verdict = (ref_id: string, status: SentenceVerdict['citations'][number]['status'], match?: object) => ({
  index: 0, ref_type: ref_id.split(':')[0], ref_id, marker: `[${ref_id}]`, status, score: 1, in_context: true,
  match: match ? { passage_id: 'p', ref_id, kind: 'source' as const, parent_id: ref_id, char_start: 0, char_end: 0, text: '', score: 1, located: true, ...match } : null,
})

describe('offsets', () => {
  it('converts code-point offsets to UTF-16 offsets', () => {
    const value = 'a😀b𝒳c'
    expect(codePointToUtf16Offset(value, 0)).toBe(0)
    expect(codePointToUtf16Offset(value, 2)).toBe(3)
    expect(value.slice(codePointToUtf16Offset(value, 2), codePointToUtf16Offset(value, 4))).toBe('b𝒳')
    expect(codePointToUtf16Offset(value, 99)).toBe(value.length)
  })

  it('reads reference ids from hrefs', () => {
    expect(refIdFromHref('#ref-source-abc')).toBe('source:abc')
    expect(refIdFromHref('#ref-source_insight-x1')).toBe('source_insight:x1')
    expect(refIdFromHref('https://example.com')).toBeNull()
  })
})

describe('remarkCitationStatus', () => {
  it('gives the n-th link to a record the n-th verdict, and none to the reference list', () => {
    const tree = root(
      paragraph(text('One '), link('#ref-source-a', '1'), text(' two '), link('#ref-note-n', '2'), text(' three '), link('#ref-source-a', '1')),
      paragraph(text('References: '), link('#ref-source-a', 'source:a'), link('https://example.com', 'site'))
    )
    remarkCitationStatus(
      result([
        sentence({ citations: [verdict('source:a', 'supported', { char_start: 5, char_end: 20 }), verdict('note:n', 'citation_not_found')] }),
        sentence({ citations: [verdict('source:a', 'unsupported')] }),
      ])
    )(tree)

    const links = [...tree.children![0].children!, ...tree.children![1].children!].filter(node => node.type === 'link')
    expect(links.map(node => node.data?.hProperties?.['data-cite-status'])).toEqual([
      'supported', 'citation_not_found', 'unsupported', undefined, undefined,
    ])
    expect(readCitationProps(links[0].data!.hProperties!)).toEqual({
      status: 'supported',
      highlight: { sourceId: 'source:a', start: 5, end: 20 },
      stale: false,
    })
    expect(readCitationProps(links[2].data!.hProperties!).highlight).toBeNull()
  })

  it('opens the parent source of an insight only when the passage is in the source', () => {
    const tree = root(paragraph(link('#ref-source_insight-i', '1')))
    remarkCitationStatus(
      result([sentence({ citations: [verdict('source_insight:i', 'supported', { kind: 'source_insight', parent_id: 'source:a', char_end: 9 })] })])
    )(tree)
    expect(readCitationProps(tree.children![0].children![0].data!.hProperties!).highlight).toBeNull()
  })

  it('leaves the tree alone without a result', () => {
    const tree = root(paragraph(link('#ref-source-a', '1')))
    remarkCitationStatus(null)(tree)
    expect(tree.children![0].children![0].data).toBeUndefined()
  })
})

describe('remarkClaimFlags', () => {
  const flagged = (tree: MdNode): Array<[string, string]> => {
    const found: Array<[string, string]> = []
    const walk = (node: MdNode) => {
      if (node.type === 'claimFlag') {
        found.push([node.data!.hProperties!['data-claim-status'], node.children![0].value!])
      }
      node.children?.forEach(walk)
    }
    walk(tree)
    return found
  }

  it('wraps flagged sentences across emphasis and around citation chips', () => {
    const tree = root(
      paragraph(
        text('Deep learning is fine '),
        link('#ref-source-a', '1'),
        text('. Whales weigh '),
        { type: 'strong', children: [text('150 tons')] },
        text(' in every ocean '),
        link('#ref-note-n', '2'),
        text('. The tower opened in 1889.')
      )
    )
    remarkClaimFlags(
      result([
        sentence({ text: 'Deep learning is fine.', status: 'supported' }),
        sentence({ text: 'Whales weigh 150 tons in every ocean.', status: 'unsupported' }),
        sentence({ text: 'The tower opened in 1889.', status: 'uncited' }),
      ])
    )(tree)

    expect(flagged(tree)).toEqual([
      ['unsupported', 'Whales weigh'],
      ['unsupported', '150 tons'],
      ['unsupported', 'in every ocean'],
      ['uncited', 'The tower opened in 1889'],
    ])
    // Nothing is lost or duplicated.
    const flatten = (node: MdNode): string => node.value ?? (node.children ?? []).map(flatten).join('')
    expect(flatten(tree)).toBe('Deep learning is fine 1. Whales weigh 150 tons in every ocean 2. The tower opened in 1889.')
  })

  it('matches CJK text and ignores code', () => {
    const tree = root(
      paragraph(text('深度学习是机器学习的一个分支。')),
      { type: 'code', value: 'whales weigh 150 tons in every ocean' }
    )
    remarkClaimFlags(
      result([
        sentence({ text: '深度学习是机器学习的一个分支。', status: 'unsupported' }),
        sentence({ text: 'Whales weigh 150 tons in every ocean.', status: 'unsupported' }),
      ])
    )(tree)
    expect(flagged(tree)).toEqual([['unsupported', '深度学习是机器学习的一个分支']])
  })

  it('does nothing when nothing is flagged', () => {
    const tree = root(paragraph(text('All good here, nothing to see.')))
    remarkClaimFlags(result([sentence({ text: 'All good here, nothing to see.' })]))(tree)
    expect(tree.children![0].children).toHaveLength(1)
  })
})

describe('remarkHighlightRange', () => {
  const marks = (tree: MdNode): string[] => {
    const found: string[] = []
    const walk = (node: MdNode) => {
      if (node.type === 'citationHighlight') found.push(node.children![0].value!)
      node.children?.forEach(walk)
    }
    walk(tree)
    return found
  }

  it('marks the range across nodes by source offset', () => {
    const source = 'Intro text.\n\nThe lamp burned oil until 1902.'
    const tree = root(paragraph(text('Intro text.', 0)), paragraph(text('The lamp burned oil until 1902.', 13)))
    remarkHighlightRange({ start: 6, end: 21 })(tree, { value: source })
    expect(marks(tree)).toEqual(['text.', 'The lamp'])
    expect(tree.children![1].children!.map(node => node.type)).toEqual(['citationHighlight', 'text'])
  })

  it('falls back to matching text when markdown changed the node text', () => {
    const source = 'A line with\n   an indented continuation here.'
    const value = 'A line with\nan indented continuation here.'
    const node: MdNode = { type: 'text', value, position: { start: { offset: 0 }, end: { offset: source.length } } }
    const tree = root(paragraph(node))
    const start = source.indexOf('indented')
    remarkHighlightRange({ start, end: start + 'indented continuation'.length })(tree, { value: source })
    expect(marks(tree)).toEqual(['indented continuation'])
  })

  it('skips code and empty ranges', () => {
    const tree = root({ type: 'code', value: 'x = 1', position: { start: { offset: 0 }, end: { offset: 5 } } }, paragraph(text('after', 7)))
    remarkHighlightRange({ start: 0, end: 5 })(tree, { value: 'x = 1\n\nafter' })
    remarkHighlightRange({ start: 9, end: 9 })(tree, { value: 'x = 1\n\nafter' })
    remarkHighlightRange(null)(tree)
    expect(marks(tree)).toEqual([])
  })
})
