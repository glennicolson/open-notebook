// Decide whether something shared to the app is a link or a piece of text,
// and build the body for POST /api/clients/capture.
//
// The native share handlers (ios/App/ShareExtension/ShareClassifier.swift and
// android/.../ShareClassifier.java) implement the same rules; this file is the
// reference and the one covered by the unit tests. Keep them in step.

export interface SharedInput {
  /** Free text (Android EXTRA_TEXT, iOS public.plain-text). */
  text?: string | null;
  /** Subject / title supplied by the sharing app (Android EXTRA_SUBJECT, iOS attributedContentText). */
  subject?: string | null;
  /** An explicit URL attachment (iOS public.url). */
  url?: string | null;
}

export type CaptureDraft =
  | { kind: 'url'; url: string; title?: string }
  | { kind: 'text'; text: string; title?: string; pageUrl?: string };

export const MAX_TEXT_CHARS = 2_000_000;
export const MAX_TITLE_CHARS = 300;
/** Text around a single link that is at most this long is treated as the link's title. */
export const MAX_TITLE_AROUND_URL = 280;

const URL_RE = /https?:\/\/[^\s<>"'`]+/gi;
const TRAILING_PUNCT_RE = /[.,;:!?)\]}>'"»”’]+$/;

/** Returns the URL if `value` is exactly one absolute http(s) URL, else null. */
export function asHttpUrl(value: string | null | undefined): string | null {
  const v = (value ?? '').trim();
  if (!v || /\s/.test(v)) return null;
  try {
    const u = new URL(v);
    if ((u.protocol === 'http:' || u.protocol === 'https:') && u.hostname) return v;
  } catch {
    /* not a URL */
  }
  return null;
}

/** All http(s) URLs in a text, with trailing punctuation trimmed. */
export function findUrls(text: string): string[] {
  const out: string[] = [];
  for (const m of text.matchAll(URL_RE)) {
    const cleaned = m[0].replace(TRAILING_PUNCT_RE, '');
    if (asHttpUrl(cleaned)) out.push(cleaned);
  }
  return out;
}

function cleanTitle(value: string | null | undefined): string | undefined {
  const t = (value ?? '')
    .replace(/\s+/g, ' ')
    .replace(/^[\s\-–—|:•·.,;]+|[\s\-–—|:•·.,;]+$/g, '')
    .trim();
  if (!t) return undefined;
  return t.length > MAX_TITLE_CHARS ? `${t.slice(0, MAX_TITLE_CHARS - 1)}…` : t;
}

/**
 * Classify a share:
 *  - an explicit URL attachment, or text that is only a URL -> link;
 *  - text containing exactly one URL plus a short caption ("Title https://…",
 *    the way many apps share an article) -> link, with the caption as title;
 *  - anything else -> text (the explicit URL, if any, becomes page_url).
 * Returns null when there is nothing to capture.
 */
export function classifyShare(input: SharedInput): CaptureDraft | null {
  const text = (input.text ?? '').trim();
  const subject = cleanTitle(input.subject);
  const explicitUrl = asHttpUrl(input.url);

  const textUrl = asHttpUrl(text);
  if (textUrl) return withTitle({ kind: 'url', url: textUrl }, subject);

  if (explicitUrl && (!text || text.length <= MAX_TITLE_AROUND_URL)) {
    // A link with (maybe) a short caption: the caption is the best title.
    return withTitle({ kind: 'url', url: explicitUrl }, cleanTitle(text) ?? subject);
  }

  if (text) {
    const urls = findUrls(text);
    if (!explicitUrl && urls.length === 1) {
      const rest = text.split(urls[0]).join(' ');
      if (rest.trim().length <= MAX_TITLE_AROUND_URL && rest.split(/\n/).filter((l) => l.trim()).length <= 2) {
        return withTitle({ kind: 'url', url: urls[0] }, cleanTitle(rest) ?? subject);
      }
    }
    const draft: CaptureDraft = { kind: 'text', text };
    if (explicitUrl) draft.pageUrl = explicitUrl;
    return withTitle(draft, subject);
  }

  if (explicitUrl) return withTitle({ kind: 'url', url: explicitUrl }, subject);
  return null;
}

function withTitle<T extends CaptureDraft>(draft: T, title: string | undefined): T {
  if (title) draft.title = title;
  return draft;
}

export type CaptureBody =
  | { notebook_id: string; url: string; title?: string }
  | { notebook_id: string; text: string; title?: string; page_url?: string };

/** Build the JSON body for POST /api/clients/capture. Throws on invalid input. */
export function buildCaptureBody(notebookId: string, draft: CaptureDraft): CaptureBody {
  if (!notebookId.trim()) throw new Error('Pick a notebook first.');
  if (draft.kind === 'url') {
    const body: CaptureBody = { notebook_id: notebookId, url: draft.url };
    if (draft.title) body.title = draft.title;
    return body;
  }
  if (draft.text.length > MAX_TEXT_CHARS) {
    throw new Error(`The text is too long (${draft.text.length.toLocaleString('en')} characters; the limit is 2,000,000).`);
  }
  const body: CaptureBody = { notebook_id: notebookId, text: draft.text };
  if (draft.title) body.title = draft.title;
  if (draft.pageUrl) body.page_url = draft.pageUrl;
  return body;
}
