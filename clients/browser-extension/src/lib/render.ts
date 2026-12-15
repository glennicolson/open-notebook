/**
 * Build DOM nodes from the Markdown tree. Only createElement / textContent /
 * setAttribute are used: no innerHTML, so nothing from the server can inject markup.
 */
import type { AskResponse } from "./api";
import { CitationIndex, numberMarkers } from "./citations";
import { parseMarkdown, type Block, type Inline } from "./markdown";

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  attrs: Record<string, string> = {},
  children: (Node | string)[] = [],
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  for (const c of children) node.append(typeof c === "string" ? document.createTextNode(c) : c);
  return node;
}

function externalLink(href: string, children: (Node | string)[], attrs: Record<string, string> = {}): HTMLAnchorElement {
  return el("a", { href, target: "_blank", rel: "noopener noreferrer", ...attrs }, children);
}

export function renderInline(nodes: Inline[]): Node[] {
  return nodes.map((n): Node => {
    switch (n.t) {
      case "text":
        return document.createTextNode(n.v);
      case "code":
        return el("code", {}, [n.v]);
      case "strong":
        return el("strong", {}, renderInline(n.c));
      case "em":
        return el("em", {}, renderInline(n.c));
      case "link":
        return externalLink(n.href, renderInline(n.c));
      case "cite": {
        const label = `[${n.n}]`;
        const inner = n.href
          ? externalLink(n.href, [label], { class: "cite", title: n.title })
          : el("span", { class: "cite", title: n.title }, [label]);
        return el("sup", {}, [inner]);
      }
    }
  });
}

export function renderBlocks(blocks: Block[]): Node[] {
  return blocks.map((b): Node => {
    switch (b.t) {
      case "p":
        return el("p", {}, renderInline(b.c));
      case "h": {
        // Answer headings are scaled down: h1 -> h3 ... keeps the panel readable.
        const level = Math.min(6, b.level + 2) as 3 | 4 | 5 | 6;
        return el(`h${level}`, {}, renderInline(b.c));
      }
      case "ul":
      case "ol": {
        const list = b.t === "ol" ? el("ol", b.start !== 1 ? { start: String(b.start) } : {}) : el("ul");
        for (const item of b.items) {
          const li = el("li", {}, renderInline(item.c));
          if (item.sub) li.append(...renderBlocks(item.sub));
          list.append(li);
        }
        return list;
      }
      case "pre":
        return el("pre", {}, [el("code", b.lang ? { "data-lang": b.lang } : {}, [b.v])]);
      case "quote":
        return el("blockquote", {}, renderBlocks(b.c));
      case "hr":
        return el("hr");
      case "table": {
        const thead = el("thead", {}, [el("tr", {}, b.head.map((c) => el("th", {}, renderInline(c))))]);
        const tbody = el(
          "tbody",
          {},
          b.rows.map((r) => el("tr", {}, r.map((c) => el("td", {}, renderInline(c))))),
        );
        return el("div", { class: "table-wrap" }, [el("table", {}, [thead, tbody])]);
      }
    }
  });
}

export interface RenderedAnswer {
  node: HTMLElement;
  /** Plain-text answer with [n] numbers plus the source list, for copying. */
  plainText: string;
}

/** Render an answer with numbered citation links and the numbered source list. */
export function renderAnswer(base: string, res: AskResponse): RenderedAnswer {
  const index = new CitationIndex(base, res.citations);
  const blocks = parseMarkdown(res.answer, { base, cite: (ref) => index.cite(ref) });
  const body = el("div", { class: "answer-body" }, renderBlocks(blocks));
  const wrap = el("div", { class: "answer" }, [body]);

  const entries = index.entries();
  const lines: string[] = [numberMarkers(res.answer, index).trim()];
  if (entries.length) {
    const list = el("ol", { class: "sources" });
    lines.push("", "Sources:");
    for (const e of entries) {
      const li = el("li", { value: String(e.n) });
      if (!e.cited) li.classList.add("uncited");
      li.append(e.href ? externalLink(e.href, [e.title]) : el("span", {}, [e.title]));
      const meta = [e.kind, ...e.notebooks].filter(Boolean).join(" · ");
      if (meta) li.append(el("span", { class: "meta" }, [` ${meta}`]));
      list.append(li);
      lines.push(`[${e.n}] ${e.title}${e.href ? ` <${e.href}>` : ""}`);
    }
    wrap.append(el("div", { class: "sources-title" }, ["Sources"]), list);
  }
  return { node: wrap, plainText: lines.join("\n") };
}

export { el, externalLink };
