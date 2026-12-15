import { describe, expect, it } from 'vitest';

import { buildCaptureBody, classifyClipboard, detectUrl, MAX_CAPTURE_TEXT, suggestTitle } from '../src/shared/capture';

describe('detectUrl', () => {
  it.each([
    ['https://notebook.example.com/article?id=1', 'https://notebook.example.com/article?id=1'],
    ['  http://example.com/path  \n', 'http://example.com/path'],
    ['www.example.com/page', 'https://www.example.com/page'],
    ['<https://example.com/x>', 'https://example.com/x'],
    ['http://localhost:8502/notebooks', 'http://localhost:8502/notebooks'],
  ])('%j is a URL', (input, expected) => {
    expect(detectUrl(input)).toBe(expected);
  });

  it.each([
    'just some text',
    'https://example.com and more words',
    'ftp://example.com/file',
    'javascript:alert(1)',
    'example',
    'https://user:pw@example.com',
    'https://intranet/page',
    '',
  ])('%j is not a URL', (input) => {
    expect(detectUrl(input)).toBeNull();
  });
});

describe('classifyClipboard', () => {
  it('detects URLs', () => {
    expect(classifyClipboard('https://example.com/a/b/')).toEqual({
      kind: 'url',
      content: 'https://example.com/a/b/',
      suggestedTitle: 'example.com/a/b',
      truncated: false,
    });
  });

  it('detects text and suggests the first line as title', () => {
    const c = classifyClipboard('\n\n# Meeting notes\nSecond line');
    expect(c.kind).toBe('text');
    expect(c.suggestedTitle).toBe('Meeting notes');
  });

  it('reports an empty clipboard', () => {
    expect(classifyClipboard('   ').kind).toBe('empty');
    expect(classifyClipboard(null).kind).toBe('empty');
  });

  it('truncates very long text', () => {
    const c = classifyClipboard('a'.repeat(MAX_CAPTURE_TEXT + 10));
    expect(c.truncated).toBe(true);
    expect(c.content.length).toBe(MAX_CAPTURE_TEXT);
  });

  it('clips long titles', () => {
    expect(suggestTitle('text', 'x'.repeat(300)).length).toBeLessThanOrEqual(80);
  });
});

describe('buildCaptureBody', () => {
  it('builds a URL capture', () => {
    expect(buildCaptureBody({ notebookId: 'notebook:abc', kind: 'url', content: 'https://example.com', title: ' Title ' })).toEqual({
      ok: true,
      body: { notebook_id: 'notebook:abc', url: 'https://example.com/', title: 'Title' },
    });
  });

  it('builds a text capture without an empty title', () => {
    expect(buildCaptureBody({ notebookId: 'notebook:abc', kind: 'text', content: 'hello', title: '' })).toEqual({
      ok: true,
      body: { notebook_id: 'notebook:abc', text: 'hello' },
    });
  });

  it('validates input', () => {
    expect(buildCaptureBody({ notebookId: '', kind: 'text', content: 'x', title: '' }).ok).toBe(false);
    expect(buildCaptureBody({ notebookId: 'notebook:a', kind: 'url', content: 'not a url', title: '' }).ok).toBe(false);
    expect(buildCaptureBody({ notebookId: 'notebook:a', kind: 'text', content: '   ', title: '' }).ok).toBe(false);
    expect(buildCaptureBody({ notebookId: 'notebook:a', kind: 'text', content: 'a'.repeat(MAX_CAPTURE_TEXT + 1), title: '' }).ok).toBe(false);
  });
});
