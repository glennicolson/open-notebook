/**
 * A tiny, safe Markdown parser for answers. It produces a plain data tree (no HTML
 * strings). Raw HTML in the input is never interpreted: it stays literal text. The
 * DOM is built from this tree with createElement/textContent only (see render.ts).
 *
 * Supported: paragraphs, # headings, - / 1. lists (one level, indented items are
 * kept as nested lists), > quotes, ``` code blocks, --- rules, simple | tables,
 * **bold**, *italic*, `code`, [links](https://...), bare https:// URLs and citation
 * markers ([source:...], [note:...]).
 */
import { markerRegex, splitRefs } from "./citations";

export type Inline =
  | { t: "text"; v: string }
  | { t: "code"; v: string }
  | { t: "strong"; c: Inline[] }
  | { t: "em"; c: Inline[] }
  | { t: "link"; href: string; c: Inline[] }
  | { t: "cite"; n: number; href: string | null; title: string };

export interface ListItem {
  c: Inline[];
  /** Nested blocks (usually a nested list). */
  sub?: Block[];
}

export type Block =
  | { t: "p"; c: Inline[] }
  | { t: "h"; level: number; c: Inline[] }
  | { t: "ul"; items: ListItem[] }
  | { t: "ol"; start: number; items: ListItem[] }
  | { t: "pre"; v: string; lang: string }
  | { t: "quote"; c: Block[] }
  | { t: "hr" }
  | { t: "table"; head: Inline[][]; rows: Inline[][][] };

export interface ParseOptions {
  /** Resolve a citation ref to its number and link. Without it markers stay text. */
  cite?: (ref: string) => { n: number; href: string | null; title: string };
  /** Server base used to resolve links that start with "/". */
  base?: string;
}

/** Only these link targets are ever emitted. Everything else renders as text. */
export function safeHref(raw: string, base?: string): string | null {
  const href = raw.trim();
  if (href.startsWith("/") && !href.startsWith("//")) {
    return base ? base.replace(/\/+$/, "") + href : null;
  }
  try {
    const u = new URL(href);
    if (u.protocol === "http:" || u.protocol === "https:" || u.protocol === "mailto:") return u.toString();
  } catch {
    // not an absolute URL
  }
  return null;
}

// ---------------------------------------------------------------- inline

interface InlineRule {
  re: RegExp;
  make: (m: RegExpExecArray, opts: ParseOptions) => Inline[] | null;
}

function inlineRules(): InlineRule[] {
  return [
    {
      re: /(`+)([^`]|[^`][\s\S]*?[^`])\1(?!`)/g,
      make: (m) => [{ t: "code", v: m[2].trim() === "" ? m[2] : m[2].replace(/^ (.*) $/s, "$1") }],
    },
    {
      re: markerRegex(),
      make: (m, o) => {
        if (!o.cite) return null;
        return splitRefs(m[1]).map((ref) => {
          const r = o.cite!(ref);
          return { t: "cite" as const, n: r.n, href: r.href, title: r.title };
        });
      },
    },
    {
      re: /!?\[([^\[\]\n]+)\]\(\s*<?([^()\s<>]+)>?(?:\s+"[^"\n]*")?\s*\)/g,
      make: (m, o) => {
        const href = safeHref(m[2], o.base);
        const children = parseInline(m[1], o);
        if (!href || m[0].startsWith("!")) return children; // images are not loaded
        return [{ t: "link", href, c: children }];
      },
    },
    {
      re: /<(https?:\/\/[^\s<>]+)>/g,
      make: (m, o) => {
        const href = safeHref(m[1], o.base);
        return href ? [{ t: "link", href, c: [{ t: "text", v: m[1] }] }] : null;
      },
    },
    {
      re: /\bhttps?:\/\/[^\s<>()[\]]*[^\s<>()[\].,;:!?'"*_]/g,
      make: (m, o) => {
        const href = safeHref(m[0], o.base);
        return href ? [{ t: "link", href, c: [{ t: "text", v: m[0] }] }] : null;
      },
    },
    {
      re: /\*\*(?=\S)([\s\S]*?\S)\*\*|__(?=\S)([\s\S]*?\S)__(?!\w)/g,
      make: (m, o) => [{ t: "strong", c: parseInline(m[1] ?? m[2], o) }],
    },
    {
      re: /\*(?=[^\s*])([^*\n]*?[^\s*])\*|(?<![\w])_(?=[^\s_])([^_\n]*?[^\s_])_(?![\w])/g,
      make: (m, o) => [{ t: "em", c: parseInline(m[1] ?? m[2], o) }],
    },
  ];
}

function pushText(out: Inline[], v: string): void {
  if (!v) return;
  const last = out[out.length - 1];
  if (last && last.t === "text") last.v += v;
  else out.push({ t: "text", v });
}

/** Parse inline Markdown into nodes. */
export function parseInline(text: string, opts: ParseOptions = {}): Inline[] {
  const rules = inlineRules();
  const out: Inline[] = [];
  let pos = 0;
  while (pos < text.length) {
    let best: { m: RegExpExecArray; rule: InlineRule } | null = null;
    for (const rule of rules) {
      rule.re.lastIndex = pos;
      const m = rule.re.exec(text);
      if (m && (!best || m.index < best.m.index)) best = { m, rule };
    }
    if (!best) break;
    const { m, rule } = best;
    const nodes = rule.make(m, opts);
    if (nodes === null) {
      // Rule declined (e.g. unsafe link): keep the first character as text and move on.
      pushText(out, text.slice(pos, m.index + 1));
      pos = m.index + 1;
      continue;
    }
    pushText(out, text.slice(pos, m.index));
    for (const n of nodes) {
      if (n.t === "text") pushText(out, n.v);
      else out.push(n);
    }
    pos = m.index + m[0].length;
  }
  pushText(out, text.slice(pos));
  return out;
}

// ---------------------------------------------------------------- blocks

const FENCE_RE = /^\s{0,3}(```+|~~~+)\s*([\w+-]*)\s*$/;
const HEADING_RE = /^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/;
const HR_RE = /^\s{0,3}([-*_])(\s*\1){2,}\s*$/;
const UL_RE = /^(\s*)[-*+]\s+(.*)$/;
const OL_RE = /^(\s*)(\d{1,9})[.)]\s+(.*)$/;
const QUOTE_RE = /^\s{0,3}>\s?(.*)$/;
const TABLE_SEP_RE = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;

function splitRow(line: string): string[] {
  let s = line.trim();
  if (s.startsWith("|")) s = s.slice(1);
  if (s.endsWith("|") && !s.endsWith("\\|")) s = s.slice(0, -1);
  return s.split(/(?<!\\)\|/).map((c) => c.trim().replace(/\\\|/g, "|"));
}

function isBlockStart(line: string): boolean {
  return (
    FENCE_RE.test(line) || HEADING_RE.test(line) || HR_RE.test(line) || UL_RE.test(line) || OL_RE.test(line) || QUOTE_RE.test(line)
  );
}

/** Parse Markdown text into blocks. */
export function parseMarkdown(markdown: string, opts: ParseOptions = {}): Block[] {
  const lines = (markdown ?? "").replace(/\r\n?/g, "\n").split("\n");
  return parseLines(lines, opts);
}

function parseLines(lines: string[], opts: ParseOptions): Block[] {
  const blocks: Block[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) {
      i++;
      continue;
    }

    const fence = FENCE_RE.exec(line);
    if (fence) {
      const marker = fence[1];
      const body: string[] = [];
      i++;
      while (i < lines.length && !lines[i].trim().startsWith(marker)) body.push(lines[i++]);
      i++; // closing fence (or end of input)
      blocks.push({ t: "pre", v: body.join("\n"), lang: fence[2] || "" });
      continue;
    }

    const heading = HEADING_RE.exec(line);
    if (heading) {
      blocks.push({ t: "h", level: heading[1].length, c: parseInline(heading[2], opts) });
      i++;
      continue;
    }

    if (HR_RE.test(line)) {
      blocks.push({ t: "hr" });
      i++;
      continue;
    }

    if (QUOTE_RE.test(line)) {
      const inner: string[] = [];
      while (i < lines.length && lines[i].trim() && QUOTE_RE.test(lines[i])) {
        inner.push(QUOTE_RE.exec(lines[i])![1]);
        i++;
      }
      blocks.push({ t: "quote", c: parseLines(inner, opts) });
      continue;
    }

    if (UL_RE.test(line) || OL_RE.test(line)) {
      const [block, next] = parseList(lines, i, opts);
      blocks.push(block);
      i = next;
      continue;
    }

    if (line.includes("|") && i + 1 < lines.length && TABLE_SEP_RE.test(lines[i + 1]) && lines[i + 1].includes("-")) {
      const head = splitRow(line).map((c) => parseInline(c, opts));
      const rows: Inline[][][] = [];
      i += 2;
      while (i < lines.length && lines[i].trim() && lines[i].includes("|")) {
        rows.push(splitRow(lines[i]).map((c) => parseInline(c, opts)));
        i++;
      }
      blocks.push({ t: "table", head, rows });
      continue;
    }

    const para: string[] = [];
    while (i < lines.length && lines[i].trim() && (para.length === 0 || !isBlockStart(lines[i]))) {
      para.push(lines[i].trim());
      i++;
    }
    blocks.push({ t: "p", c: parseInline(para.join("\n"), opts) });
  }
  return blocks;
}

function indentOf(s: string): number {
  return s.replace(/\t/g, "    ").length;
}

function parseList(lines: string[], start: number, opts: ParseOptions): [Block, number] {
  const first = lines[start];
  const ordered = !UL_RE.test(first);
  const baseIndent = indentOf((ordered ? OL_RE : UL_RE).exec(first)![1]);
  const items: { text: string[]; subLines: string[] }[] = [];
  let i = start;
  let startNum = 1;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) {
      // A blank line ends the list unless the next line continues it.
      const next = lines[i + 1];
      if (next !== undefined && (UL_RE.test(next) || OL_RE.test(next)) && indentOf(/^\s*/.exec(next)![0]) >= baseIndent) {
        i++;
        continue;
      }
      break;
    }
    const m = (ordered ? OL_RE : UL_RE).exec(line);
    const lineIndent = indentOf(/^\s*/.exec(line)![0]);
    if (m && lineIndent <= baseIndent + 1) {
      if (items.length === 0 && ordered) startNum = Number(m[2]);
      items.push({ text: [ordered ? m[3] : m[2]], subLines: [] });
      i++;
      continue;
    }
    if (lineIndent > baseIndent && items.length) {
      const cur = items[items.length - 1];
      if (UL_RE.test(line) || OL_RE.test(line) || cur.subLines.length) cur.subLines.push(line);
      else cur.text.push(line.trim());
      i++;
      continue;
    }
    if (items.length && !isBlockStart(line) && lineIndent === 0 && !(UL_RE.test(line) || OL_RE.test(line))) {
      // lazy continuation of the item's paragraph
      items[items.length - 1].text.push(line.trim());
      i++;
      continue;
    }
    break;
  }
  const listItems: ListItem[] = items.map((it) => {
    const item: ListItem = { c: parseInline(it.text.join("\n"), opts) };
    if (it.subLines.length) {
      const sub = parseLines(it.subLines, opts);
      if (sub.length) item.sub = sub;
    }
    return item;
  });
  const block: Block = ordered ? { t: "ol", start: startNum, items: listItems } : { t: "ul", items: listItems };
  return [block, i];
}

/** Flatten inline nodes to plain text (for titles, tests and copying). */
export function inlineText(nodes: Inline[]): string {
  return nodes
    .map((n) => {
      switch (n.t) {
        case "text":
        case "code":
          return n.v;
        case "cite":
          return `[${n.n}]`;
        default:
          return inlineText(n.c);
      }
    })
    .join("");
}
