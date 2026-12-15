/*
 * Pure helpers for the Open Notebook Obsidian plugin.
 *
 * This module must NOT import "obsidian": it is unit-tested with vitest
 * outside the Obsidian runtime.
 */

export const MAX_FOLDER_FILES = 200;
export const MAX_CAPTURE_CHARS = 2_000_000;
export const MAX_QUESTION_CHARS = 4000;

export interface CitationNotebook {
  id: string;
  name: string;
}

export interface Citation {
  ref: string;
  kind?: string;
  id?: string;
  title?: string;
  notebooks?: CitationNotebook[];
  web_path?: string;
}

export interface NumberedSource {
  n: number;
  ref: string;
  title: string;
  url: string | null;
  notebooks: string[];
}

export interface LinkedAnswer {
  markdown: string;
  sources: NumberedSource[];
}

/* ------------------------------------------------------------------ */
/* URLs                                                                */
/* ------------------------------------------------------------------ */

const LOCAL_HOST_RE =
  /^(localhost|127\.\d+\.\d+\.\d+|0\.0\.0\.0|\[::1\]|[^/:]+\.localhost|[^/:]+\.test)(?=[:/]|$)/i;

/**
 * Normalise the user-entered server URL:
 * - trims whitespace, adds a scheme when missing (http for local hosts, https otherwise),
 * - drops query string / fragment,
 * - strips trailing slashes and a trailing "/api" (users sometimes paste the API base).
 * Returns "" for empty input.
 */
export function normalizeServerUrl(input: string | null | undefined): string {
  let s = (input ?? "").trim();
  if (!s) return "";
  if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(s)) {
    s = (LOCAL_HOST_RE.test(s) ? "http://" : "https://") + s;
  }
  s = s.replace(/[?#].*$/, "");
  s = s.replace(/\/+$/, "");
  s = s.replace(/\/api$/i, "");
  s = s.replace(/\/+$/, "");
  return s;
}

/** Join the server URL and a path ("/api/..." or a web_path). Absolute URLs pass through. */
export function joinUrl(server: string, path: string): string {
  if (/^https?:\/\//i.test(path)) return path;
  const base = normalizeServerUrl(server);
  if (!path) return base;
  return base + (path.startsWith("/") ? path : `/${path}`);
}

/** Web link for a notebook (the web app encodes the id in the path). */
export function notebookWebUrl(server: string, notebookId: string): string {
  return joinUrl(server, `/notebooks/${encodeURIComponent(notebookId)}`);
}

/** Make a URL safe to put inside a Markdown link destination. */
export function markdownSafeUrl(url: string): string {
  return url.replace(/ /g, "%20").replace(/\(/g, "%28").replace(/\)/g, "%29").replace(/</g, "%3C").replace(/>/g, "%3E");
}

/** Escape text for use inside Markdown link text. */
export function escapeLinkText(text: string): string {
  return text.replace(/\\/g, "\\\\").replace(/\[/g, "\\[").replace(/\]/g, "\\]").replace(/\r?\n/g, " ");
}

/* ------------------------------------------------------------------ */
/* Citation markers -> numbered links                                  */
/* ------------------------------------------------------------------ */

const DEFAULT_MARKER_KINDS = ["source", "note", "source_insight", "insight"];

function escapeRegExp(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function markerKinds(citations: Citation[]): string[] {
  const kinds = new Set(DEFAULT_MARKER_KINDS);
  for (const c of citations) {
    const ref = c.ref || c.id || "";
    const idx = ref.indexOf(":");
    if (idx > 0 && /^[a-z_]+$/i.test(ref.slice(0, idx))) kinds.add(ref.slice(0, idx));
  }
  // Longest first so "source_insight" wins over "source".
  return Array.from(kinds).sort((a, b) => b.length - a.length);
}

/** Build the regex matching `[source:abc]`, `[note:x]` and lists like `[source:a, note:b]`. */
export function markerRegExp(citations: Citation[] = []): RegExp {
  const kinds = markerKinds(citations).map(escapeRegExp).join("|");
  const one = `(?:${kinds}):[^\\]\\s,;]+`;
  // Negative lookahead: leave `[source:x](...)` (already a link) alone.
  return new RegExp(`\\[\\s*(${one}(?:\\s*[,;]\\s*${one})*)\\s*\\](?!\\()`, "gi");
}

function fallbackWebPath(ref: string): string | null {
  if (/^source:/i.test(ref)) return `/sources/${encodeURIComponent(ref)}`;
  return null;
}

/**
 * Replace citation markers with numbered Markdown links `[\[n\]](url)` and return the
 * numbered source list. Numbers follow the order of first appearance in the answer;
 * citations the answer never mentions are appended after them.
 *
 * The brackets around the number are escaped so Obsidian does not read `[[n]]` as a
 * wikilink; the output is still plain CommonMark.
 */
export function linkCitations(answer: string, citations: Citation[] | null | undefined, server: string): LinkedAnswer {
  const list = citations ?? [];
  const byRef = new Map<string, Citation>();
  for (const c of list) {
    if (c.ref) byRef.set(c.ref, c);
    if (c.id && !byRef.has(c.id)) byRef.set(c.id, c);
  }
  const numbers = new Map<string, number>();
  const sources: NumberedSource[] = [];

  const register = (ref: string): NumberedSource => {
    const existing = numbers.get(ref);
    if (existing !== undefined) return sources[existing - 1];
    const c = byRef.get(ref);
    const webPath = c?.web_path || fallbackWebPath(ref);
    const src: NumberedSource = {
      n: sources.length + 1,
      ref,
      title: (c?.title && c.title.trim()) || ref,
      url: webPath ? joinUrl(server, webPath) : null,
      notebooks: (c?.notebooks ?? []).map((nb) => nb.name).filter(Boolean),
    };
    sources.push(src);
    numbers.set(ref, src.n);
    return src;
  };

  const re = markerRegExp(list);
  const markdown = (answer ?? "").replace(re, (_whole, inner: string) => {
    const refs = Array.from(new Set(inner.split(/\s*[,;]\s*/).map((r) => r.trim()).filter(Boolean)));
    return refs
      .map((ref) => {
        const src = register(ref);
        return src.url ? `[\\[${src.n}\\]](${markdownSafeUrl(src.url)})` : `\\[${src.n}\\]`;
      })
      .join("");
  });

  for (const c of list) {
    const ref = c.ref || c.id;
    if (ref && !numbers.has(ref)) register(ref);
  }
  return { markdown, sources };
}

/** "Sources" section as Markdown (numbered list of links). */
export function formatSourcesMarkdown(sources: NumberedSource[], heading = "Sources"): string {
  if (!sources.length) return "";
  const lines = sources.map((s) => {
    const title = escapeLinkText(s.title);
    const label = s.url ? `[${title}](${markdownSafeUrl(s.url)})` : title;
    const nbs = s.notebooks.length ? ` (${s.notebooks.join(", ")})` : "";
    return `${s.n}. ${label}${nbs}`;
  });
  return `**${heading}**\n\n${lines.join("\n")}\n`;
}

/** Full answer + sources as Markdown, ready to copy or insert into a note. */
export function buildAnswerMarkdown(answer: string, citations: Citation[] | null | undefined, server: string): string {
  const { markdown, sources } = linkCitations(answer, citations, server);
  const body = markdown.trim();
  const src = formatSourcesMarkdown(sources);
  return src ? `${body}\n\n${src}` : `${body}\n`;
}

/* ------------------------------------------------------------------ */
/* File names and folders                                              */
/* ------------------------------------------------------------------ */

/** Turn a title into a safe file name (without extension) for every desktop OS and Obsidian links. */
export function sanitizeFileName(name: string | null | undefined, maxLength = 100): string {
  let s = (name ?? "")
    .normalize("NFC")
    // eslint-disable-next-line no-control-regex
    .replace(/[\u0000-\u001f\u007f]/g, " ")
    .replace(/\s*:\s*/g, " - ")
    .replace(/[\\/]/g, "-")
    .replace(/[*?"<>|#^[\]]/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .replace(/^[.\s]+/, "")
    .replace(/[.\s]+$/, "");
  const chars = Array.from(s);
  if (chars.length > maxLength) {
    s = chars.slice(0, maxLength).join("").replace(/[.\s-]+$/, "");
  }
  if (!s) s = "Untitled";
  if (/^(con|prn|aux|nul|com[1-9]|lpt[1-9])$/i.test(s)) s = `${s}_`;
  return s;
}

/**
 * Pick "<base>.md", or "<base> (2).md", "<base> (3).md"... — the first name for which
 * `taken(name)` is false.
 */
export function uniqueFileName(base: string, taken: (fileName: string) => boolean, ext = "md"): string {
  let candidate = `${base}.${ext}`;
  for (let i = 2; taken(candidate); i++) {
    candidate = `${base} (${i}).${ext}`;
    if (i > 10_000) throw new Error(`No free file name for ${base}`);
  }
  return candidate;
}

/** True when a vault path lies inside a folder path ("" or "/" = vault root). */
export function isInFolder(filePath: string, folderPath: string): boolean {
  const folder = folderPath.replace(/^\/+|\/+$/g, "");
  if (!folder) return true;
  return filePath.startsWith(`${folder}/`);
}

/* ------------------------------------------------------------------ */
/* Frontmatter                                                         */
/* ------------------------------------------------------------------ */

export type FrontmatterValue = string | number | boolean | null | undefined;

const FRONTMATTER_RE = /^---[ \t]*\r?\n([\s\S]*?)\r?\n---[ \t]*(?:\r?\n|$)/;

function yamlScalar(value: string | number | boolean): string {
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  // JSON strings are valid YAML double-quoted scalars.
  return JSON.stringify(value);
}

/** Build a YAML frontmatter block. Null/undefined values are omitted. */
export function buildFrontmatter(fields: Record<string, FrontmatterValue>): string {
  const lines = ["---"];
  for (const [key, value] of Object.entries(fields)) {
    if (value === null || value === undefined) continue;
    lines.push(`${key}: ${yamlScalar(value)}`);
  }
  lines.push("---");
  return `${lines.join("\n")}\n`;
}

function unquoteYaml(raw: string): string {
  const v = raw.trim();
  if (v.startsWith('"') && v.endsWith('"') && v.length >= 2) {
    try {
      return JSON.parse(v) as string;
    } catch {
      return v.slice(1, -1);
    }
  }
  if (v.startsWith("'") && v.endsWith("'") && v.length >= 2) {
    return v.slice(1, -1).replace(/''/g, "'");
  }
  return v.replace(/\s+#.*$/, "");
}

/** Parse simple top-level `key: value` pairs of a leading frontmatter block. */
export function parseFrontmatter(content: string): Record<string, string> {
  const m = FRONTMATTER_RE.exec(content.replace(/^﻿/, ""));
  const out: Record<string, string> = {};
  if (!m) return out;
  for (const line of m[1].split(/\r?\n/)) {
    const kv = /^([A-Za-z0-9_-]+):[ \t]*(.*)$/.exec(line);
    if (kv) out[kv[1]] = unquoteYaml(kv[2]);
  }
  return out;
}

/** Remove a leading YAML frontmatter block (returns the note body). */
export function stripFrontmatter(content: string): string {
  return content.replace(/^﻿/, "").replace(FRONTMATTER_RE, "");
}

export interface PulledFileMeta {
  open_notebook_id: string;
  notebook: string;
  updated?: string | null;
  source_url: string;
  type?: string;
  title?: string;
}

/** Content of a file written by "Pull notebook into vault". */
export function buildPulledFile(meta: PulledFileMeta, body: string): string {
  const fm = buildFrontmatter({
    open_notebook_id: meta.open_notebook_id,
    notebook: meta.notebook,
    title: meta.title,
    type: meta.type,
    updated: meta.updated ?? undefined,
    source_url: meta.source_url,
  });
  const text = (body ?? "").replace(/\r\n/g, "\n").trim();
  return text ? `${fm}\n${text}\n` : fm;
}

/* ------------------------------------------------------------------ */
/* HTTP errors                                                         */
/* ------------------------------------------------------------------ */

/** Extract a readable message from an error body (`{"detail": ...}` or plain text). */
export function extractErrorDetail(body: string | null | undefined): string {
  const text = (body ?? "").trim();
  if (!text) return "";
  try {
    const parsed: unknown = JSON.parse(text);
    if (parsed && typeof parsed === "object" && "detail" in parsed) {
      const detail = (parsed as { detail: unknown }).detail;
      if (typeof detail === "string") return detail;
      if (Array.isArray(detail)) {
        return detail
          .map((d) => (d && typeof d === "object" && "msg" in d ? String((d as { msg: unknown }).msg) : JSON.stringify(d)))
          .join("; ");
      }
      return JSON.stringify(detail);
    }
  } catch {
    // not JSON
  }
  if (/^\s*<(!doctype|html)/i.test(text)) return "the server returned an HTML page";
  return text.length > 200 ? `${text.slice(0, 200)}…` : text;
}

/** Parse a Retry-After header (seconds or HTTP date) into whole seconds. */
export function parseRetryAfter(value: string | null | undefined, now: number = Date.now()): number | null {
  if (!value) return null;
  const v = value.trim();
  if (/^\d+$/.test(v)) return parseInt(v, 10);
  const t = Date.parse(v);
  if (Number.isNaN(t)) return null;
  return Math.max(0, Math.ceil((t - now) / 1000));
}

/** Human-readable message for a failed HTTP request. */
export function describeHttpError(status: number, detail: string, retryAfter: number | null = null): string {
  const suffix = detail ? `: ${detail}` : "";
  if (status === 401) {
    return "Open Notebook rejected the access key (401). It is missing, invalid or revoked; set a new one in the plugin settings.";
  }
  if (status === 403) return `Open Notebook refused the request (403)${suffix}`;
  if (status === 404) {
    return `Not found (404)${suffix}. Check that the server URL points at your Open Notebook web app or API.`;
  }
  if (status === 429) {
    const wait = retryAfter !== null ? ` Try again in ${retryAfter} s.` : " Try again shortly.";
    return `Open Notebook is rate limiting requests (429).${wait}`;
  }
  if (status === 413) return `The content is too large for the server (413)${suffix}`;
  if (status >= 500) return `Open Notebook server error (${status})${suffix}`;
  return `Request failed (${status})${suffix}`;
}

/** Message for a request that never got an HTTP response. */
export function describeNetworkError(server: string, err: unknown): string {
  const reason = err instanceof Error ? err.message : String(err ?? "");
  return `Could not reach Open Notebook at ${server || "(no server URL set)"}${reason ? ` (${reason})` : ""}. Check the URL and that the server is running.`;
}
