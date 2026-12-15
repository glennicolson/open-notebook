// Turns the `[source:abc]` / `[note:xyz]` markers of an ask answer into numbered
// citations, and parses the answer's light Markdown into plain data that the
// overlay renders with DOM APIs (never innerHTML).

import type { Citation } from './types';

export interface NumberedCitation {
  n: number;
  ref: string;
  kind: string;
  title: string;
  webPath: string | null;
  notebooks: string[];
  /** false when the server listed the citation but the answer text never cites it. */
  cited: boolean;
}

export interface CitationView {
  citations: NumberedCitation[];
  byRef: Map<string, NumberedCitation>;
}

/** Kinds that count as citation markers even when the server sent no citation entry. */
const KNOWN_KINDS = new Set(['source', 'note', 'source_insight', 'insight']);

// One bracket group holding one or more refs: [source:a] or [source:a, note:b].
const MARKER_GROUP_RE = /\[([a-z_]+:[^\s[\],;]+(?:\s*[,;]\s*[a-z_]+:[^\s[\],;]+)*)\]/gi;

function splitRefs(group: string): string[] {
  return group.split(/\s*[,;]\s*/).filter(Boolean);
}

function kindOf(ref: string): string {
  return ref.slice(0, ref.indexOf(':')).toLowerCase();
}

function isMarkerRef(ref: string, known: Map<string, Citation>): boolean {
  return known.has(ref) || KNOWN_KINDS.has(kindOf(ref));
}

/** Matches a bracket group only when every ref in it is a citation marker. */
function markerRefs(group: string, known: Map<string, Citation>): string[] | null {
  const refs = splitRefs(group);
  return refs.length > 0 && refs.every((r) => isMarkerRef(r, known)) ? refs : null;
}

function fallbackWebPath(ref: string): string | null {
  return kindOf(ref) === 'source' ? `/sources/${encodeURIComponent(ref)}` : null;
}

/** Numbers citations in order of first appearance in the answer; uncited ones go last. */
export function buildCitationView(answer: string, citations: Citation[] | undefined | null): CitationView {
  const known = new Map<string, Citation>();
  for (const c of citations ?? []) {
    if (c && typeof c.ref === 'string' && c.ref) known.set(c.ref, c);
  }

  const byRef = new Map<string, NumberedCitation>();
  const ordered: NumberedCitation[] = [];
  const add = (ref: string, cited: boolean) => {
    if (byRef.has(ref)) return;
    const c = known.get(ref);
    const nc: NumberedCitation = {
      n: ordered.length + 1,
      ref,
      kind: c?.kind ?? kindOf(ref),
      title: (c?.title ?? '').trim() || ref,
      webPath: c ? (c.web_path ?? null) : fallbackWebPath(ref),
      notebooks: (c?.notebooks ?? []).map((nb) => nb?.name).filter((x): x is string => !!x),
      cited,
    };
    byRef.set(ref, nc);
    ordered.push(nc);
  };

  for (const m of (answer ?? '').matchAll(MARKER_GROUP_RE)) {
    const refs = markerRefs(m[1] ?? '', known);
    if (refs) refs.forEach((r) => add(r, true));
  }
  for (const ref of known.keys()) add(ref, false);

  return { citations: ordered, byRef };
}

// ---- inline segments --------------------------------------------------------

export type Inline =
  | { type: 'text'; text: string }
  | { type: 'strong'; text: string }
  | { type: 'em'; text: string }
  | { type: 'code'; text: string }
  | { type: 'link'; text: string; href: string }
  | { type: 'cite'; n: number; ref: string; webPath: string | null };

const FORMAT_RE = /`([^`]+)`|\*\*([^*]+)\*\*|__([^_]+)__|\*([^*\s][^*]*?)\*|\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g;

function formatText(text: string, out: Inline[]): void {
  let last = 0;
  for (const m of text.matchAll(FORMAT_RE)) {
    const start = m.index ?? 0;
    if (start > last) out.push({ type: 'text', text: text.slice(last, start) });
    if (m[1] !== undefined) out.push({ type: 'code', text: m[1] });
    else if (m[2] !== undefined) out.push({ type: 'strong', text: m[2] });
    else if (m[3] !== undefined) out.push({ type: 'strong', text: m[3] });
    else if (m[4] !== undefined) out.push({ type: 'em', text: m[4] });
    else if (m[5] !== undefined && m[6] !== undefined) out.push({ type: 'link', text: m[5], href: m[6] });
    last = start + m[0].length;
  }
  if (last < text.length) out.push({ type: 'text', text: text.slice(last) });
}

/** Splits one line/paragraph of answer text into formatted runs and citation numbers. */
export function parseInline(text: string, view: CitationView): Inline[] {
  const out: Inline[] = [];
  const known = new Map<string, Citation>();
  for (const c of view.citations) known.set(c.ref, { ref: c.ref, kind: c.kind, id: c.ref });

  let last = 0;
  for (const m of text.matchAll(MARKER_GROUP_RE)) {
    const refs = markerRefs(m[1] ?? '', known);
    if (!refs) continue;
    const start = m.index ?? 0;
    if (start > last) formatText(text.slice(last, start), out);
    for (const ref of refs) {
      const c = view.byRef.get(ref);
      if (c) out.push({ type: 'cite', n: c.n, ref, webPath: c.webPath });
    }
    last = start + m[0].length;
  }
  if (last < text.length) formatText(text.slice(last), out);
  return out;
}

// ---- blocks -----------------------------------------------------------------

export type Block =
  | { type: 'heading'; level: number; text: string }
  | { type: 'paragraph'; text: string }
  | { type: 'list'; ordered: boolean; items: string[] }
  | { type: 'quote'; text: string }
  | { type: 'code'; text: string };

/** A deliberately small Markdown block parser: headings, lists, quotes, fences, paragraphs. */
export function parseBlocks(markdown: string): Block[] {
  const lines = (markdown ?? '').replace(/\r\n?/g, '\n').split('\n');
  const blocks: Block[] = [];
  let para: string[] = [];
  let list: { ordered: boolean; items: string[] } | null = null;
  let quote: string[] = [];

  const flush = () => {
    if (para.length) blocks.push({ type: 'paragraph', text: para.join(' ') });
    if (list) blocks.push({ type: 'list', ordered: list.ordered, items: list.items });
    if (quote.length) blocks.push({ type: 'quote', text: quote.join(' ') });
    para = [];
    list = null;
    quote = [];
  };

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i] ?? '';
    const trimmed = line.trim();

    if (trimmed.startsWith('```')) {
      flush();
      const code: string[] = [];
      i++;
      while (i < lines.length && !(lines[i] ?? '').trim().startsWith('```')) code.push(lines[i++] ?? '');
      blocks.push({ type: 'code', text: code.join('\n') });
      continue;
    }
    if (!trimmed) {
      flush();
      continue;
    }
    const heading = /^(#{1,6})\s+(.*)$/.exec(trimmed);
    if (heading) {
      flush();
      blocks.push({ type: 'heading', level: heading[1]!.length, text: heading[2]!.replace(/\s+#+$/, '') });
      continue;
    }
    const bullet = /^[-*+]\s+(.*)$/.exec(trimmed);
    const numbered = /^\d+[.)]\s+(.*)$/.exec(trimmed);
    if (bullet || numbered) {
      const ordered = !!numbered;
      const text = (bullet ? bullet[1] : numbered![1]) ?? '';
      if (!list || list.ordered !== ordered) {
        flush();
        list = { ordered, items: [] };
      }
      list.items.push(text);
      continue;
    }
    if (trimmed.startsWith('>')) {
      if (!quote.length) flush();
      quote.push(trimmed.replace(/^>\s?/, ''));
      continue;
    }
    if (list && /^\s{2,}/.test(line)) {
      // continuation of the previous list item
      list.items[list.items.length - 1] += ` ${trimmed}`;
      continue;
    }
    if (list || quote.length) flush();
    para.push(trimmed);
  }
  flush();
  return blocks;
}
