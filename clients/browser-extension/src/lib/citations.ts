/**
 * Citation markers in answers ("[source:abc123]", "[note:xyz]", also
 * "[source:a, note:b]") -> numbered references with links. Pure; unit-tested.
 */
import type { Citation } from "./api";
import { sourceWebPath, webLink } from "./url";

const KIND = "(?:source_insight|source|note|insight)";
const ID = "[^\\[\\]\\s,;]+";
const ONE = `${KIND}\\s*:\\s*${ID}`;

/** Matches one bracketed marker group. Group 1 is the inside, e.g. "source:a, note:b". */
export const MARKER_SOURCE = `\\[(${ONE}(?:\\s*[,;]\\s*${ONE})*)\\](?!\\()`;

export function markerRegex(): RegExp {
  return new RegExp(MARKER_SOURCE, "g");
}

/** "source : abc" -> "source:abc" */
export function normaliseRef(raw: string): string {
  return raw.replace(/\s*:\s*/, ":").trim();
}

/** Split the inside of a marker group into refs. */
export function splitRefs(inner: string): string[] {
  return inner
    .split(/[,;]/)
    .map((s) => normaliseRef(s))
    .filter(Boolean);
}

export interface CitationEntry {
  n: number;
  ref: string;
  kind: string;
  title: string;
  href: string | null;
  notebooks: string[];
  /** True when the answer text points at it, false for citations only listed by the API. */
  cited: boolean;
}

/**
 * Hands out numbers to refs in order of first appearance and resolves each to the
 * API's citation entry (title, web_path). Unknown refs still get a number; sources
 * get a fallback link (/sources/<id>), notes without a web_path get none.
 */
export class CitationIndex {
  private readonly byRef = new Map<string, Citation>();
  private readonly numbered = new Map<string, CitationEntry>();

  constructor(
    private readonly base: string,
    private readonly citations: Citation[],
  ) {
    for (const c of citations) {
      if (!c || typeof c !== "object") continue;
      const keys = [c.ref, c.id, c.kind && c.id && !c.id.includes(":") ? `${c.kind}:${c.id}` : undefined];
      for (const k of keys) if (k && !this.byRef.has(k)) this.byRef.set(k, c);
    }
  }

  /** Number for a ref (assigned on first use). */
  cite(rawRef: string): CitationEntry {
    const ref = normaliseRef(rawRef);
    const known = this.byRef.get(ref);
    const key = known ? known.ref || ref : ref;
    const existing = this.numbered.get(key);
    if (existing) return existing;
    const entry = this.makeEntry(this.numbered.size + 1, key, known, true);
    this.numbered.set(key, entry);
    return entry;
  }

  /** Cited entries in number order, then API citations the text never referenced. */
  entries(): CitationEntry[] {
    const out = [...this.numbered.values()];
    let n = out.length;
    const seen = new Set(out.map((e) => e.ref));
    for (const c of this.citations) {
      if (!c || typeof c !== "object") continue;
      const key = c.ref || c.id || "";
      if (!key || seen.has(key)) continue;
      seen.add(key);
      out.push(this.makeEntry(++n, key, c, false));
    }
    return out;
  }

  private makeEntry(n: number, ref: string, c: Citation | undefined, cited: boolean): CitationEntry {
    const kind = c?.kind || ref.split(":")[0] || "source";
    let href = webLink(this.base, c?.web_path);
    if (!href && kind === "source") href = webLink(this.base, sourceWebPath(c?.id || ref));
    return {
      n,
      ref,
      kind,
      title: (c?.title || "").trim() || ref,
      href,
      notebooks: (c?.notebooks ?? []).map((nb) => nb?.name).filter((s): s is string => !!s),
      cited,
    };
  }
}

export type MarkerPiece = { type: "text"; text: string } | { type: "cite"; refs: string[] };

/** Split plain text into text runs and marker groups. */
export function splitMarkers(text: string): MarkerPiece[] {
  const out: MarkerPiece[] = [];
  const re = markerRegex();
  let last = 0;
  for (let m = re.exec(text); m; m = re.exec(text)) {
    if (m.index > last) out.push({ type: "text", text: text.slice(last, m.index) });
    out.push({ type: "cite", refs: splitRefs(m[1]) });
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push({ type: "text", text: text.slice(last) });
  return out;
}

/**
 * Plain-text form of an answer with markers replaced by "[1]", "[2]"... (used for
 * copying). The numbering matches the rendered view.
 */
export function numberMarkers(text: string, index: CitationIndex): string {
  return splitMarkers(text)
    .map((p) => (p.type === "text" ? p.text : p.refs.map((r) => `[${index.cite(r).n}]`).join("")))
    .join("");
}
