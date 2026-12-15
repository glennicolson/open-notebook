import { describe, expect, it } from "vitest";
import { CitationIndex } from "../src/lib/citations";
import { inlineText, parseInline, parseMarkdown, safeHref, type Block, type Inline } from "../src/lib/markdown";

const BASE = "https://notebook.example.com";

function allInlines(blocks: Block[]): Inline[] {
  const out: Inline[] = [];
  const walk = (nodes: Inline[]) => {
    for (const n of nodes) {
      out.push(n);
      if ("c" in n) walk(n.c);
    }
  };
  for (const b of blocks) {
    if (b.t === "p" || b.t === "h") walk(b.c);
    if (b.t === "ul" || b.t === "ol") b.items.forEach((i) => walk(i.c));
    if (b.t === "quote") out.push(...allInlines(b.c));
  }
  return out;
}

describe("escaping: raw HTML is never interpreted", () => {
  it("keeps tags as literal text", () => {
    const blocks = parseMarkdown('<script>alert(1)</script> <img src=x onerror="alert(2)">');
    expect(blocks).toEqual([
      { t: "p", c: [{ t: "text", v: '<script>alert(1)</script> <img src=x onerror="alert(2)">' }] },
    ]);
  });

  it("keeps HTML inside bold/code as text", () => {
    const nodes = parseInline("**<b>x</b>** `<i>y</i>`");
    expect(nodes).toEqual([
      { t: "strong", c: [{ t: "text", v: "<b>x</b>" }] },
      { t: "text", v: " " },
      { t: "code", v: "<i>y</i>" },
    ]);
  });

  it("does not produce links for javascript: or data: URLs", () => {
    const nodes = parseInline("[click](javascript:alert(1)) [d](data:text/html,<b>x</b>)");
    expect(nodes.some((n) => n.t === "link")).toBe(false);
    expect(inlineText(nodes)).toContain("click");
  });

  it("does not load images, it shows their alt text", () => {
    const nodes = parseInline("![alt text](https://example.com/a.png)");
    expect(nodes).toEqual([{ t: "text", v: "alt text" }]);
  });

  it("code blocks keep content verbatim", () => {
    const blocks = parseMarkdown("```html\n<div onclick=\"x()\">**not bold**</div>\n```");
    expect(blocks).toEqual([{ t: "pre", v: '<div onclick="x()">**not bold**</div>', lang: "html" }]);
  });
});

describe("safeHref", () => {
  it("allows http, https and mailto", () => {
    expect(safeHref("https://example.com/a")).toBe("https://example.com/a");
    expect(safeHref("mailto:someone@example.com")).toBe("mailto:someone@example.com");
  });
  it("resolves server-relative paths against the base only", () => {
    expect(safeHref("/sources/x", BASE)).toBe(`${BASE}/sources/x`);
    expect(safeHref("/sources/x")).toBeNull();
    expect(safeHref("//evil.example/x", BASE)).toBeNull();
  });
  it("rejects other schemes", () => {
    expect(safeHref("javascript:alert(1)")).toBeNull();
    expect(safeHref("JaVaScRiPt:alert(1)")).toBeNull();
    expect(safeHref("vbscript:x")).toBeNull();
    expect(safeHref("data:text/html,x")).toBeNull();
  });
});

describe("block parsing", () => {
  it("parses headings, lists, quotes, rules and paragraphs", () => {
    const md = "# Title\n\nSome *em* and **strong**.\n\n- one\n- two\n  - nested\n\n1. first\n2. second\n\n> quoted\n\n---";
    const blocks = parseMarkdown(md);
    expect(blocks.map((b) => b.t)).toEqual(["h", "p", "ul", "ol", "quote", "hr"]);
    const ul = blocks[2] as Extract<Block, { t: "ul" }>;
    expect(ul.items).toHaveLength(2);
    expect(ul.items[1].sub?.[0].t).toBe("ul");
  });

  it("parses ordered list start numbers", () => {
    const [ol] = parseMarkdown("3. c\n4. d") as Extract<Block, { t: "ol" }>[];
    expect(ol.start).toBe(3);
  });

  it("parses simple tables", () => {
    const [table] = parseMarkdown("| a | b |\n|---|---|\n| 1 | **2** |");
    expect(table.t).toBe("table");
    if (table.t === "table") {
      expect(table.head.map(inlineText)).toEqual(["a", "b"]);
      expect(table.rows[0][1]).toEqual([{ t: "strong", c: [{ t: "text", v: "2" }] }]);
    }
  });

  it("autolinks bare URLs without trailing punctuation", () => {
    const nodes = parseInline("See https://example.com/page.");
    expect(nodes).toEqual([
      { t: "text", v: "See " },
      { t: "link", href: "https://example.com/page", c: [{ t: "text", v: "https://example.com/page" }] },
      { t: "text", v: "." },
    ]);
  });
});

describe("citations inside Markdown", () => {
  it("turns markers into numbered cite nodes, also inside lists and bold", () => {
    const idx = new CitationIndex(BASE, [
      { ref: "source:a", kind: "source", id: "source:a", title: "A", web_path: "/sources/source%3Aa" },
    ]);
    const blocks = parseMarkdown("- **Key point** [source:a]\n- Other [note:b, source:a]", {
      base: BASE,
      cite: (r) => idx.cite(r),
    });
    const cites = allInlines(blocks).filter((n): n is Extract<Inline, { t: "cite" }> => n.t === "cite");
    expect(cites.map((c) => c.n)).toEqual([1, 2, 1]);
    expect(cites[0].href).toBe(`${BASE}/sources/source%3Aa`);
    expect(cites[1].href).toBeNull();
  });

  it("leaves markers as text when no resolver is given", () => {
    expect(parseInline("x [source:a]")).toEqual([{ t: "text", v: "x [source:a]" }]);
  });

  it("does not treat markers inside code as citations", () => {
    const nodes = parseInline("`[source:a]`", { cite: () => ({ n: 1, href: null, title: "" }) });
    expect(nodes).toEqual([{ t: "code", v: "[source:a]" }]);
  });
});

describe("robustness", () => {
  it("terminates on awkward input", () => {
    const samples = [
      "```\nunclosed fence",
      "> a\n> b\n>\n> c",
      "- a\n\n- b\n\nparagraph after list",
      "1. a\n   continued\nlazy line\n\n2) b",
      "**unclosed bold and *em and `code",
      "| only | pipes |",
      "[[source:a]] [source:] []()",
      "_a_b_ __x__y *",
      "\t- tab indented\n\t\t- deeper",
    ];
    for (const s of samples) {
      expect(() => parseMarkdown(s, { cite: () => ({ n: 1, href: null, title: "" }) })).not.toThrow();
    }
  });

  it("parses multi-line quotes into one block", () => {
    const blocks = parseMarkdown("> line one\n> line two\n\nafter");
    expect(blocks.map((b) => b.t)).toEqual(["quote", "p"]);
  });
});
