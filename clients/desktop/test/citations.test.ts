import { describe, expect, it } from 'vitest';

import { buildCitationView, parseBlocks, parseInline } from '../src/shared/citations';
import type { Citation } from '../src/shared/types';

const citations: Citation[] = [
  {
    ref: 'source:abc123',
    kind: 'source',
    id: 'source:abc123',
    title: 'Paper title',
    notebooks: [{ id: 'notebook:abc', name: 'Research' }],
    web_path: '/sources/source%3Aabc123',
  },
  { ref: 'note:xyz', kind: 'note', id: 'note:xyz', title: 'My note', web_path: '/notebooks/notebook%3Aabc' },
  { ref: 'source:unused', kind: 'source', id: 'source:unused', title: 'Listed but not cited', web_path: '/sources/source%3Aunused' },
];

describe('buildCitationView', () => {
  it('numbers refs in order of first appearance and appends uncited ones', () => {
    const answer = 'First [note:xyz]. Then [source:abc123] and again [note:xyz].';
    const view = buildCitationView(answer, citations);
    expect(view.citations.map((c) => [c.n, c.ref, c.cited])).toEqual([
      [1, 'note:xyz', true],
      [2, 'source:abc123', true],
      [3, 'source:unused', false],
    ]);
    expect(view.byRef.get('source:abc123')?.notebooks).toEqual(['Research']);
    expect(view.byRef.get('source:abc123')?.webPath).toBe('/sources/source%3Aabc123');
  });

  it('handles grouped markers and markers missing from the citation list', () => {
    const view = buildCitationView('See [source:abc123, source:zzz].', citations);
    const extra = view.byRef.get('source:zzz');
    expect(extra?.n).toBe(2);
    expect(extra?.title).toBe('source:zzz');
    expect(extra?.webPath).toBe('/sources/source%3Azzz');
  });

  it('ignores bracketed text that is not a marker', () => {
    const view = buildCitationView('A [link](https://example.com) and [http://x.example] and [todo]', []);
    expect(view.citations).toEqual([]);
  });

  it('tolerates missing citations', () => {
    expect(buildCitationView('', null).citations).toEqual([]);
  });
});

describe('parseInline', () => {
  it('replaces markers with numbered citation segments', () => {
    const answer = 'Alpha [source:abc123] beta [note:xyz][source:abc123].';
    const view = buildCitationView(answer, citations);
    const parts = parseInline(answer, view);
    expect(parts).toEqual([
      { type: 'text', text: 'Alpha ' },
      { type: 'cite', n: 1, ref: 'source:abc123', webPath: '/sources/source%3Aabc123' },
      { type: 'text', text: ' beta ' },
      { type: 'cite', n: 2, ref: 'note:xyz', webPath: '/notebooks/notebook%3Aabc' },
      { type: 'cite', n: 1, ref: 'source:abc123', webPath: '/sources/source%3Aabc123' },
      { type: 'text', text: '.' },
    ]);
  });

  it('parses light formatting and only http(s) links', () => {
    const view = buildCitationView('', []);
    const parts = parseInline('**bold** and *em* and `code` [site](https://example.com) [bad](javascript:alert(1))', view);
    expect(parts).toContainEqual({ type: 'strong', text: 'bold' });
    expect(parts).toContainEqual({ type: 'em', text: 'em' });
    expect(parts).toContainEqual({ type: 'code', text: 'code' });
    expect(parts).toContainEqual({ type: 'link', text: 'site', href: 'https://example.com' });
    expect(parts.some((p) => p.type === 'link' && p.href.startsWith('javascript'))).toBe(false);
  });

  it('keeps HTML as plain text (rendered with textContent)', () => {
    const view = buildCitationView('', []);
    expect(parseInline('<img src=x onerror=alert(1)>', view)).toEqual([
      { type: 'text', text: '<img src=x onerror=alert(1)>' },
    ]);
  });
});

describe('parseBlocks', () => {
  it('splits headings, lists, quotes, code and paragraphs', () => {
    const md = '# Title\n\nPara one\ncontinues.\n\n- a\n- b\n\n1. x\n2. y\n\n> quoted\n\n```\ncode here\n```\nTail';
    expect(parseBlocks(md)).toEqual([
      { type: 'heading', level: 1, text: 'Title' },
      { type: 'paragraph', text: 'Para one continues.' },
      { type: 'list', ordered: false, items: ['a', 'b'] },
      { type: 'list', ordered: true, items: ['x', 'y'] },
      { type: 'quote', text: 'quoted' },
      { type: 'code', text: 'code here' },
      { type: 'paragraph', text: 'Tail' },
    ]);
  });
});
