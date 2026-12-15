import { describe, expect, it } from "vitest";
import {
  cleanPageUrl,
  isCapturableUrl,
  joinUrl,
  normaliseServerUrl,
  permissionPatternFor,
  sourceWebPath,
  webLink,
} from "../src/lib/url";

describe("normaliseServerUrl", () => {
  it("strips trailing slashes", () => {
    expect(normaliseServerUrl("https://notebook.example.com///").base).toBe("https://notebook.example.com");
  });

  it("keeps the port in the base and origin but not in the permission pattern", () => {
    const n = normaliseServerUrl("http://localhost:8502/");
    expect(n.base).toBe("http://localhost:8502");
    expect(n.origin).toBe("http://localhost:8502");
    expect(n.pattern).toBe("http://localhost/*");
  });

  it("adds http:// for localhost and IP addresses, https:// otherwise", () => {
    expect(normaliseServerUrl("localhost:3000").base).toBe("http://localhost:3000");
    expect(normaliseServerUrl("192.0.2.10:5055").base).toBe("http://192.0.2.10:5055");
    expect(normaliseServerUrl("notebook.example.com").base).toBe("https://notebook.example.com");
  });

  it("drops credentials, query and fragment", () => {
    const n = normaliseServerUrl("https://user:pw@notebook.example.com/?x=1#top");
    expect(n.base).toBe("https://notebook.example.com");
  });

  it("strips a trailing /api so paths are not doubled", () => {
    expect(normaliseServerUrl("http://localhost:5055/api/").base).toBe("http://localhost:5055");
  });

  it("keeps a sub-path for servers behind a path prefix", () => {
    const n = normaliseServerUrl("https://example.com/notebook/");
    expect(n.base).toBe("https://example.com/notebook");
    expect(n.pattern).toBe("https://example.com/*");
  });

  it("lower-cases the host", () => {
    expect(normaliseServerUrl("HTTPS://Notebook.Example.COM").base).toBe("https://notebook.example.com");
  });

  it("rejects empty input and non-http schemes", () => {
    expect(() => normaliseServerUrl("  ")).toThrow(/server URL/);
    expect(() => normaliseServerUrl("ftp://notebook.example.com")).toThrow(/http/);
    expect(() => normaliseServerUrl("javascript:alert(1)")).toThrow();
  });

  it("handles IPv6 loopback", () => {
    const n = normaliseServerUrl("http://[::1]:8502");
    expect(n.base).toBe("http://[::1]:8502");
    expect(n.pattern).toBe("http://[::1]/*");
  });
});

describe("permissionPatternFor", () => {
  it("returns empty string for missing or bad input", () => {
    expect(permissionPatternFor("")).toBe("");
    expect(permissionPatternFor(undefined)).toBe("");
    expect(permissionPatternFor("ftp://x")).toBe("");
  });
  it("returns the host pattern", () => {
    expect(permissionPatternFor("https://notebook.example.com")).toBe("https://notebook.example.com/*");
  });
});

describe("cleanPageUrl", () => {
  it("removes fragments and tracking parameters", () => {
    expect(cleanPageUrl("https://example.com/a?utm_source=x&id=5&fbclid=abc#section")).toBe("https://example.com/a?id=5");
  });
  it("removes a dangling question mark", () => {
    expect(cleanPageUrl("https://example.com/a?utm_medium=mail")).toBe("https://example.com/a");
  });
  it("keeps other parameters untouched", () => {
    expect(cleanPageUrl("https://example.com/search?q=open+notebook&page=2")).toBe(
      "https://example.com/search?q=open+notebook&page=2",
    );
  });
  it("returns unparsable input as is", () => {
    expect(cleanPageUrl("not a url")).toBe("not a url");
  });
});

describe("isCapturableUrl", () => {
  it("accepts http and https only", () => {
    expect(isCapturableUrl("https://example.com")).toBe(true);
    expect(isCapturableUrl("http://localhost:8000/x")).toBe(true);
    expect(isCapturableUrl("chrome://extensions")).toBe(false);
    expect(isCapturableUrl("about:debugging")).toBe(false);
    expect(isCapturableUrl("file:///tmp/a.html")).toBe(false);
    expect(isCapturableUrl(undefined)).toBe(false);
  });
});

describe("web links", () => {
  it("joins base and path", () => {
    expect(joinUrl("https://notebook.example.com/", "/api/x")).toBe("https://notebook.example.com/api/x");
    expect(joinUrl("https://notebook.example.com", "api/x")).toBe("https://notebook.example.com/api/x");
  });
  it("only accepts relative web paths", () => {
    expect(webLink("https://notebook.example.com", "/sources/source%3Aabc")).toBe(
      "https://notebook.example.com/sources/source%3Aabc",
    );
    expect(webLink("https://notebook.example.com", "https://evil.example/x")).toBeNull();
    expect(webLink("https://notebook.example.com", "//evil.example/x")).toBeNull();
    expect(webLink("https://notebook.example.com", undefined)).toBeNull();
  });
  it("encodes source ids", () => {
    expect(sourceWebPath("source:abc123")).toBe("/sources/source%3Aabc123");
  });
});
