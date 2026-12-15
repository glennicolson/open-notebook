import { describe, expect, it } from 'vitest';
import { asHttpUrl, buildCaptureBody, classifyShare, findUrls, MAX_TEXT_CHARS } from '../www/src/share';

describe('classifyShare', () => {
  it('treats a lone URL as a link', () => {
    expect(classifyShare({ text: '  https://notebook.example.com/article?id=1  ' })).toEqual({
      kind: 'url',
      url: 'https://notebook.example.com/article?id=1',
    });
  });

  it('uses the subject as the title of a shared link (Android browsers)', () => {
    expect(classifyShare({ text: 'https://news.example.com/a', subject: 'A headline' })).toEqual({
      kind: 'url',
      url: 'https://news.example.com/a',
      title: 'A headline',
    });
  });

  it('treats "caption + one URL" as a link titled by the caption', () => {
    expect(classifyShare({ text: 'Interesting paper on retrieval - https://papers.example.org/123' })).toEqual({
      kind: 'url',
      url: 'https://papers.example.org/123',
      title: 'Interesting paper on retrieval',
    });
    expect(classifyShare({ text: 'Read this:\nhttps://papers.example.org/123.' })).toEqual({
      kind: 'url',
      url: 'https://papers.example.org/123',
      title: 'Read this',
    });
  });

  it('prefers an explicit URL attachment and uses short text as its title (iOS)', () => {
    expect(classifyShare({ url: 'https://news.example.com/a', text: 'A headline' })).toEqual({
      kind: 'url',
      url: 'https://news.example.com/a',
      title: 'A headline',
    });
    expect(classifyShare({ url: 'https://news.example.com/a' })).toEqual({ kind: 'url', url: 'https://news.example.com/a' });
  });

  it('keeps long text as text, with the explicit URL as page_url', () => {
    const text = 'A long quote. '.repeat(40);
    expect(classifyShare({ url: 'https://news.example.com/a', text })).toEqual({
      kind: 'text',
      text: text.trim(),
      pageUrl: 'https://news.example.com/a',
    });
  });

  it('keeps text with several URLs or a long body as text', () => {
    const several = 'See https://a.example.com and https://b.example.com';
    expect(classifyShare({ text: several })).toEqual({ kind: 'text', text: several });
    const body = `${'Notes from the meeting. '.repeat(20)}\nhttps://a.example.com`;
    expect(classifyShare({ text: body })?.kind).toBe('text');
  });

  it('keeps plain text as text, titled by the subject', () => {
    expect(classifyShare({ text: 'Just a thought', subject: 'Idea' })).toEqual({
      kind: 'text',
      text: 'Just a thought',
      title: 'Idea',
    });
  });

  it('ignores non-http URLs', () => {
    expect(classifyShare({ text: 'mailto:someone@example.com' })).toEqual({ kind: 'text', text: 'mailto:someone@example.com' });
    expect(classifyShare({ url: 'file:///tmp/x.pdf', text: '' })).toBeNull();
  });

  it('returns null when there is nothing to capture', () => {
    expect(classifyShare({})).toBeNull();
    expect(classifyShare({ text: '   ', subject: 'x' })).toBeNull();
  });
});

describe('helpers', () => {
  it('asHttpUrl accepts only a single absolute http(s) URL', () => {
    expect(asHttpUrl('https://example.com')).toBe('https://example.com');
    expect(asHttpUrl('example.com')).toBeNull();
    expect(asHttpUrl('https://example.com more')).toBeNull();
    expect(asHttpUrl(null)).toBeNull();
  });

  it('findUrls trims trailing punctuation', () => {
    expect(findUrls('(see https://example.com/x).')).toEqual(['https://example.com/x']);
  });
});

describe('buildCaptureBody', () => {
  it('builds a URL capture', () => {
    expect(buildCaptureBody('notebook:abc', { kind: 'url', url: 'https://example.com', title: 'T' })).toEqual({
      notebook_id: 'notebook:abc',
      url: 'https://example.com',
      title: 'T',
    });
  });

  it('builds a text capture with page_url', () => {
    expect(buildCaptureBody('notebook:abc', { kind: 'text', text: 'hello', pageUrl: 'https://example.com' })).toEqual({
      notebook_id: 'notebook:abc',
      text: 'hello',
      page_url: 'https://example.com',
    });
  });

  it('rejects a missing notebook and over-long text', () => {
    expect(() => buildCaptureBody(' ', { kind: 'text', text: 'x' })).toThrow();
    expect(() => buildCaptureBody('notebook:abc', { kind: 'text', text: 'x'.repeat(MAX_TEXT_CHARS + 1) })).toThrow(/too long/);
  });
});
