// Clipboard capture helpers: URL-vs-text detection, title suggestions and the
// request body for POST /api/clients/capture.

import type { CaptureInput, ClipboardContent } from './types';

export const MAX_CAPTURE_TEXT = 2_000_000;
const MAX_TITLE = 200;

/** Returns an http(s) URL when the whole (trimmed) clipboard is a single web address. */
export function detectUrl(text: string): string | null {
  const t = (text ?? '').trim();
  if (!t || /\s/.test(t) || t.length > 8192) return null;
  let candidate = t.replace(/^<(.*)>$/, '$1');
  if (/^www\.[^/]+\.[a-z]{2,}/i.test(candidate)) candidate = `https://${candidate}`;
  if (!/^https?:\/\//i.test(candidate)) return null;
  try {
    const u = new URL(candidate);
    if ((u.protocol !== 'http:' && u.protocol !== 'https:') || !u.hostname || u.username || u.password) return null;
    if (!u.hostname.includes('.') && u.hostname !== 'localhost' && !u.hostname.startsWith('[')) return null;
    return u.href;
  } catch {
    return null;
  }
}

function clip(s: string, max: number): string {
  return s.length > max ? `${s.slice(0, max - 1).trimEnd()}…` : s;
}

export function suggestTitle(kind: 'url' | 'text', content: string): string {
  if (kind === 'url') {
    try {
      const u = new URL(content);
      const path = decodeURIComponent(u.pathname).replace(/\/+$/, '');
      return clip(`${u.hostname.replace(/^www\./, '')}${path}`, 80);
    } catch {
      return clip(content, 80);
    }
  }
  const firstLine = (content ?? '').split(/\r?\n/).map((l) => l.trim()).find(Boolean) ?? '';
  return clip(firstLine.replace(/^#+\s*/, ''), 80);
}

/** Classifies clipboard text for the capture tab. */
export function classifyClipboard(raw: string | null | undefined): ClipboardContent {
  const text = raw ?? '';
  if (!text.trim()) return { kind: 'empty', content: '', suggestedTitle: '', truncated: false };
  const url = detectUrl(text);
  if (url) return { kind: 'url', content: url, suggestedTitle: suggestTitle('url', url), truncated: false };
  const truncated = text.length > MAX_CAPTURE_TEXT;
  const content = truncated ? text.slice(0, MAX_CAPTURE_TEXT) : text;
  return { kind: 'text', content, suggestedTitle: suggestTitle('text', content), truncated };
}

export type CaptureBody =
  | { notebook_id: string; url: string; title?: string }
  | { notebook_id: string; text: string; title?: string };

export type BuildResult = { ok: true; body: CaptureBody } | { ok: false; error: string };

export function buildCaptureBody(input: CaptureInput): BuildResult {
  const notebookId = (input?.notebookId ?? '').trim();
  if (!notebookId) return { ok: false, error: 'Choose a notebook for the capture.' };
  const title = (input.title ?? '').trim().slice(0, MAX_TITLE);
  const withTitle = <T extends object>(b: T) => (title ? { ...b, title } : b);

  if (input.kind === 'url') {
    const url = detectUrl(input.content);
    if (!url) return { ok: false, error: 'The clipboard does not contain a valid http(s) URL.' };
    return { ok: true, body: withTitle({ notebook_id: notebookId, url }) };
  }
  if (input.kind === 'text') {
    const text = input.content ?? '';
    if (!text.trim()) return { ok: false, error: 'There is no text to capture.' };
    if (text.length > MAX_CAPTURE_TEXT) {
      return { ok: false, error: `Text is too long (${text.length.toLocaleString('en')} characters; the limit is 2,000,000).` };
    }
    return { ok: true, body: withTitle({ notebook_id: notebookId, text }) };
  }
  return { ok: false, error: 'Nothing to capture.' };
}
