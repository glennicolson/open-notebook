import { describe, expect, it } from "vitest";
import {
  buildAnswerMarkdown,
  buildFrontmatter,
  buildPulledFile,
  describeHttpError,
  extractErrorDetail,
  isInFolder,
  joinUrl,
  linkCitations,
  normalizeServerUrl,
  notebookWebUrl,
  parseFrontmatter,
  parseRetryAfter,
  sanitizeFileName,
  stripFrontmatter,
  uniqueFileName,
} from "../src/helpers";
import type { Citation } from "../src/helpers";

const SERVER = "https://notebook.example.com";

describe("normalizeServerUrl", () => {
  it("strips trailing slashes and whitespace", () => {
    expect(normalizeServerUrl("  https://notebook.example.com///  ")).toBe(SERVER);
  });
  it("strips a trailing /api", () => {
    expect(normalizeServerUrl("http://localhost:5055/api/")).toBe("http://localhost:5055");
  });
  it("adds http for local hosts and https otherwise", () => {
    expect(normalizeServerUrl("localhost:8502")).toBe("http://localhost:8502");
    expect(normalizeServerUrl("127.0.0.1:3000")).toBe("http://127.0.0.1:3000");
    expect(normalizeServerUrl("notebook.example.com")).toBe(SERVER);
  });
  it("keeps an explicit scheme and path prefix, drops query and fragment", () => {
    expect(normalizeServerUrl("http://192.0.2.10:8502/notebook/?x=1#y")).toBe("http://192.0.2.10:8502/notebook");
  });
  it("returns empty string for empty input", () => {
    expect(normalizeServerUrl("")).toBe("");
    expect(normalizeServerUrl(undefined)).toBe("");
  });
});

describe("joinUrl / notebookWebUrl", () => {
  it("joins with exactly one slash", () => {
    expect(joinUrl(`${SERVER}/`, "/api/clients/ping")).toBe(`${SERVER}/api/clients/ping`);
    expect(joinUrl(SERVER, "sources/x")).toBe(`${SERVER}/sources/x`);
  });
  it("passes absolute URLs through", () => {
    expect(joinUrl(SERVER, "https://other.example.com/x")).toBe("https://other.example.com/x");
  });
  it("encodes notebook ids", () => {
    expect(notebookWebUrl(SERVER, "notebook:abc")).toBe(`${SERVER}/notebooks/notebook%3Aabc`);
  });
});

describe("linkCitations", () => {
  const citations: Citation[] = [
    {
      ref: "source:abc123",
      kind: "source",
      id: "source:abc123",
      title: "Paper [draft] title",
      notebooks: [{ id: "notebook:abc", name: "Research" }],
      web_path: "/sources/source%3Aabc123",
    },
    {
      ref: "note:xyz",
      kind: "note",
      id: "note:xyz",
      title: "My note",
      notebooks: [{ id: "notebook:abc", name: "Research" }],
      web_path: "/notebooks/notebook%3Aabc",
    },
  ];

  it("numbers markers in order of first appearance and links them", () => {
    const { markdown, sources } = linkCitations(
      "First [note:xyz]. Then [source:abc123] and again [note:xyz].",
      citations,
      SERVER,
    );
    expect(markdown).toBe(
      `First [\\[1\\]](${SERVER}/notebooks/notebook%3Aabc). Then [\\[2\\]](${SERVER}/sources/source%3Aabc123) and again [\\[1\\]](${SERVER}/notebooks/notebook%3Aabc).`,
    );
    expect(sources.map((s) => [s.n, s.ref])).toEqual([
      [1, "note:xyz"],
      [2, "source:abc123"],
    ]);
    expect(sources[1].notebooks).toEqual(["Research"]);
  });

  it("expands multi-ref markers", () => {
    const { markdown } = linkCitations("Both [source:abc123, note:xyz].", citations, SERVER);
    expect(markdown).toBe(
      `Both [\\[1\\]](${SERVER}/sources/source%3Aabc123)[\\[2\\]](${SERVER}/notebooks/notebook%3Aabc).`,
    );
  });

  it("falls back to a /sources link for unknown source refs and plain numbers otherwise", () => {
    const { markdown, sources } = linkCitations("A [source:zzz] B [note:unknown]", [], SERVER);
    expect(markdown).toBe(`A [\\[1\\]](${SERVER}/sources/source%3Azzz) B \\[2\\]`);
    expect(sources[1].url).toBeNull();
  });

  it("leaves existing links and unrelated brackets alone", () => {
    const text = "See [source:abc123](https://x.example.com) and [TODO] and [http://x]";
    expect(linkCitations(text, citations, SERVER).markdown).toBe(text);
  });

  it("appends uncited citations to the source list", () => {
    const { sources } = linkCitations("No markers here.", citations, SERVER);
    expect(sources.map((s) => s.n)).toEqual([1, 2]);
  });

  it("builds a copyable Markdown answer with an escaped sources list", () => {
    const md = buildAnswerMarkdown("Claim [source:abc123].", citations, SERVER);
    expect(md).toContain("**Sources**");
    expect(md).toContain(`1. [Paper \\[draft\\] title](${SERVER}/sources/source%3Aabc123) (Research)`);
    expect(md).toContain(`2. [My note](${SERVER}/notebooks/notebook%3Aabc) (Research)`);
  });
});

describe("sanitizeFileName", () => {
  it("removes characters that are illegal in file names or Obsidian links", () => {
    expect(sanitizeFileName('Chapter 1: "Intro" / part [a] #2 ^x | y?')).toBe("Chapter 1 - Intro - part a 2 x y");
  });
  it("trims dots and spaces and falls back to Untitled", () => {
    expect(sanitizeFileName("  ..hidden.  ")).toBe("hidden");
    expect(sanitizeFileName("   ")).toBe("Untitled");
    expect(sanitizeFileName(null)).toBe("Untitled");
  });
  it("avoids reserved Windows names", () => {
    expect(sanitizeFileName("CON")).toBe("CON_");
  });
  it("limits length without splitting emoji", () => {
    const long = "😀".repeat(150);
    const out = sanitizeFileName(long, 100);
    expect(Array.from(out)).toHaveLength(100);
  });
  it("strips control characters", () => {
    expect(sanitizeFileName("a\u0000b\nc")).toBe("a b c");
  });
});

describe("uniqueFileName / isInFolder", () => {
  it("adds a numeric suffix when the name is taken", () => {
    const taken = new Set(["note.md", "note (2).md"]);
    expect(uniqueFileName("note", (n) => taken.has(n))).toBe("note (3).md");
    expect(uniqueFileName("fresh", (n) => taken.has(n))).toBe("fresh.md");
  });
  it("checks folder membership", () => {
    expect(isInFolder("a/b/c.md", "a")).toBe(true);
    expect(isInFolder("ab/c.md", "a")).toBe(false);
    expect(isInFolder("c.md", "/")).toBe(true);
  });
});

describe("frontmatter", () => {
  it("builds quoted YAML and skips empty values", () => {
    expect(
      buildFrontmatter({ open_notebook_id: "note:x", notebook: 'He said "hi": yes', updated: undefined, n: 3 }),
    ).toBe('---\nopen_notebook_id: "note:x"\nnotebook: "He said \\"hi\\": yes"\nn: 3\n---\n');
  });

  it("round-trips through parseFrontmatter", () => {
    const file = buildPulledFile(
      {
        open_notebook_id: "note:x",
        notebook: "Research: 2026",
        updated: "2026-12-15T10:00:00Z",
        source_url: `${SERVER}/notebooks/notebook%3Aabc`,
      },
      "# Body\n\ntext",
    );
    const fm = parseFrontmatter(file);
    expect(fm.open_notebook_id).toBe("note:x");
    expect(fm.notebook).toBe("Research: 2026");
    expect(fm.updated).toBe("2026-12-15T10:00:00Z");
    expect(fm.source_url).toBe(`${SERVER}/notebooks/notebook%3Aabc`);
    expect(stripFrontmatter(file)).toBe("\n# Body\n\ntext\n");
  });

  it("parses single-quoted and bare values, and returns {} without frontmatter", () => {
    expect(parseFrontmatter("---\na: 'it''s'\nb: bare # comment\n---\nbody")).toEqual({ a: "it's", b: "bare" });
    expect(parseFrontmatter("no frontmatter")).toEqual({});
  });

  it("strips frontmatter only at the start", () => {
    expect(stripFrontmatter("---\ntags: [a]\n---\nHello")).toBe("Hello");
    expect(stripFrontmatter("Hello\n---\nx\n---\n")).toBe("Hello\n---\nx\n---\n");
  });
});

describe("HTTP error helpers", () => {
  it("extracts FastAPI detail strings and validation lists", () => {
    expect(extractErrorDetail('{"detail":"Notebook not found"}')).toBe("Notebook not found");
    expect(extractErrorDetail('{"detail":[{"msg":"field required"},{"msg":"too long"}]}')).toBe(
      "field required; too long",
    );
    expect(extractErrorDetail("<!DOCTYPE html><html></html>")).toBe("the server returned an HTML page");
  });
  it("parses Retry-After", () => {
    expect(parseRetryAfter("12")).toBe(12);
    expect(parseRetryAfter(new Date(1_000_000 + 5_000).toUTCString(), 1_000_000)).toBe(5);
    expect(parseRetryAfter("soon")).toBeNull();
  });
  it("describes 401 and 429 clearly", () => {
    expect(describeHttpError(401, "")).toMatch(/access key/);
    expect(describeHttpError(429, "", 30)).toMatch(/30 s/);
  });
});
