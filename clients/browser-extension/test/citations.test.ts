import { describe, expect, it } from "vitest";
import type { Citation } from "../src/lib/api";
import { CitationIndex, numberMarkers, splitMarkers, splitRefs } from "../src/lib/citations";

const BASE = "https://notebook.example.com";

const citations: Citation[] = [
  {
    ref: "source:abc123",
    kind: "source",
    id: "source:abc123",
    title: "Paper title",
    notebooks: [{ id: "notebook:n1", name: "Research" }],
    web_path: "/sources/source%3Aabc123",
  },
  {
    ref: "note:xyz",
    kind: "note",
    id: "note:xyz",
    title: "My note",
    notebooks: [],
    web_path: "/notebooks/notebook%3An1",
  },
  { ref: "source:unused", kind: "source", id: "source:unused", title: "Not cited", web_path: "/sources/source%3Aunused" },
];

describe("splitMarkers", () => {
  it("finds single and grouped markers", () => {
    expect(splitMarkers("A [source:abc123] b [note:xyz, source:abc123].")).toEqual([
      { type: "text", text: "A " },
      { type: "cite", refs: ["source:abc123"] },
      { type: "text", text: " b " },
      { type: "cite", refs: ["note:xyz", "source:abc123"] },
      { type: "text", text: "." },
    ]);
  });

  it("ignores ordinary brackets and Markdown links", () => {
    expect(splitMarkers("[1] and [link](https://example.com) and [source:x](y)")).toEqual([
      { type: "text", text: "[1] and [link](https://example.com) and [source:x](y)" },
    ]);
  });

  it("tolerates spaces around the colon", () => {
    expect(splitRefs("source : abc ; note:x")).toEqual(["source:abc", "note:x"]);
  });
});

describe("CitationIndex", () => {
  it("numbers refs by first appearance and reuses numbers", () => {
    const idx = new CitationIndex(BASE, citations);
    expect(idx.cite("note:xyz").n).toBe(1);
    expect(idx.cite("source:abc123").n).toBe(2);
    expect(idx.cite("note:xyz").n).toBe(1);
  });

  it("resolves titles and links from the API citations", () => {
    const idx = new CitationIndex(BASE, citations);
    const e = idx.cite("source:abc123");
    expect(e.title).toBe("Paper title");
    expect(e.href).toBe(`${BASE}/sources/source%3Aabc123`);
    expect(e.notebooks).toEqual(["Research"]);
  });

  it("builds a fallback link for unknown sources but not for unknown notes", () => {
    const idx = new CitationIndex(BASE, []);
    expect(idx.cite("source:zzz").href).toBe(`${BASE}/sources/source%3Azzz`);
    expect(idx.cite("note:zzz").href).toBeNull();
    expect(idx.cite("note:zzz").title).toBe("note:zzz");
  });

  it("never links to another host even if web_path is absolute", () => {
    const idx = new CitationIndex(BASE, [{ ref: "note:bad", kind: "note", title: "x", web_path: "https://evil.example/" }]);
    expect(idx.cite("note:bad").href).toBeNull();
  });

  it("lists cited entries first, then uncited API citations", () => {
    const idx = new CitationIndex(BASE, citations);
    idx.cite("source:abc123");
    const list = idx.entries();
    expect(list.map((e) => [e.n, e.ref, e.cited])).toEqual([
      [1, "source:abc123", true],
      [2, "note:xyz", false],
      [3, "source:unused", false],
    ]);
  });
});

describe("numberMarkers", () => {
  it("replaces markers with [n]", () => {
    const idx = new CitationIndex(BASE, citations);
    expect(numberMarkers("X [source:abc123]. Y [note:xyz, source:abc123]", idx)).toBe("X [1]. Y [2][1]");
  });
});
