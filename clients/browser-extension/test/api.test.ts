import { describe, expect, it, vi } from "vitest";
import {
  ApiError,
  apiRequest,
  ask,
  capture,
  extractDetail,
  httpError,
  parseRetryAfter,
  selectionCaptureBody,
  validateQuestion,
} from "../src/lib/api";

const conn = { base: "https://notebook.example.com", accessKey: "onk_test" };

function jsonResponse(status: number, body: unknown, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json", ...headers } });
}

describe("error mapping", () => {
  it("parses Retry-After seconds and HTTP dates", () => {
    expect(parseRetryAfter("30")).toBe(30);
    const now = Date.parse("2026-12-15T10:00:00Z");
    expect(parseRetryAfter("Tue, 15 Dec 2026 10:01:00 GMT", now)).toBe(60);
    expect(parseRetryAfter("soon")).toBeUndefined();
    expect(parseRetryAfter(null)).toBeUndefined();
  });

  it("extracts FastAPI details", () => {
    expect(extractDetail({ detail: "Nope" })).toBe("Nope");
    expect(extractDetail({ detail: [{ msg: "field required" }, { msg: "too long" }] })).toBe("field required; too long");
    expect(extractDetail("x")).toBeUndefined();
  });

  it("gives clear messages for 401 and 429", () => {
    const e401 = httpError(401, "bad token");
    expect(e401.kind).toBe("auth");
    expect(e401.message).toMatch(/access key/);
    const e429 = httpError(429, undefined, 12);
    expect(e429.kind).toBe("rate_limited");
    expect(e429.retryAfterSeconds).toBe(12);
    expect(e429.message).toMatch(/12 s/);
    expect(httpError(503, "down").kind).toBe("server");
  });
});

describe("apiRequest", () => {
  it("sends the bearer token and JSON body", async () => {
    const fetchImpl = vi.fn(async (_url: RequestInfo | URL, _init?: RequestInit) => jsonResponse(200, { ok: true }));
    await apiRequest(conn, "/api/clients/capture", { method: "POST", body: { a: 1 }, fetchImpl });
    const [url, init] = fetchImpl.mock.calls[0];
    expect(url).toBe("https://notebook.example.com/api/clients/capture");
    const headers = init!.headers as Record<string, string>;
    expect(headers.Authorization).toBe("Bearer onk_test");
    expect(headers["Content-Type"]).toBe("application/json");
    expect(init!.body).toBe('{"a":1}');
    expect(init!.credentials).toBe("omit");
  });

  it("omits Authorization when no key is set", async () => {
    const fetchImpl = vi.fn(async (_url: RequestInfo | URL, _init?: RequestInit) => jsonResponse(200, []));
    await apiRequest({ ...conn, accessKey: "" }, "/api/notebooks", { fetchImpl });
    expect((fetchImpl.mock.calls[0][1]!.headers as Record<string, string>).Authorization).toBeUndefined();
  });

  it("maps 401 and 429 responses", async () => {
    await expect(
      apiRequest(conn, "/x", { fetchImpl: async () => jsonResponse(401, { detail: "Invalid token" }) }),
    ).rejects.toMatchObject({ kind: "auth", status: 401 });
    await expect(
      apiRequest(conn, "/x", { fetchImpl: async () => jsonResponse(429, { detail: "slow" }, { "Retry-After": "7" }) }),
    ).rejects.toMatchObject({ kind: "rate_limited", retryAfterSeconds: 7 });
  });

  it("reports network failures", async () => {
    await expect(
      apiRequest(conn, "/x", {
        fetchImpl: async () => {
          throw new TypeError("Failed to fetch");
        },
      }),
    ).rejects.toMatchObject({ kind: "network" });
  });

  it("times out", async () => {
    const fetchImpl = (_u: RequestInfo | URL, init?: RequestInit) =>
      new Promise<Response>((_res, rej) => {
        init!.signal!.addEventListener("abort", () => rej(new DOMException("aborted", "AbortError")));
      });
    await expect(apiRequest(conn, "/x", { fetchImpl, timeoutMs: 20 })).rejects.toMatchObject({ kind: "timeout" });
  });

  it("can be cancelled by the caller", async () => {
    const outer = new AbortController();
    const fetchImpl = (_u: RequestInfo | URL, init?: RequestInit) =>
      new Promise<Response>((_res, rej) => {
        init!.signal!.addEventListener("abort", () => rej(new DOMException("aborted", "AbortError")));
      });
    const p = apiRequest(conn, "/x", { fetchImpl, signal: outer.signal });
    outer.abort();
    await expect(p).rejects.toMatchObject({ kind: "aborted" });
  });

  it("rejects non-JSON success responses", async () => {
    await expect(
      apiRequest(conn, "/x", { fetchImpl: async () => new Response("<html></html>", { status: 200 }) }),
    ).rejects.toMatchObject({ kind: "bad_response" });
  });

  it("requires a configured server", async () => {
    await expect(apiRequest({ base: "", accessKey: "" }, "/x")).rejects.toBeInstanceOf(ApiError);
  });
});

describe("ask and capture", () => {
  it("sends notebook_ids only when a notebook is chosen", async () => {
    const bodies: unknown[] = [];
    const fetchImpl = async (_u: RequestInfo | URL, init?: RequestInit) => {
      bodies.push(JSON.parse(String(init!.body)));
      return jsonResponse(200, { answer: "x", citations: [] });
    };
    await ask(conn, " What? ", [], { fetchImpl });
    await ask(conn, "What?", ["notebook:a"], { fetchImpl });
    expect(bodies).toEqual([{ question: "What?" }, { question: "What?", notebook_ids: ["notebook:a"] }]);
  });

  it("validates questions", () => {
    expect(() => validateQuestion("   ")).toThrow(ApiError);
    expect(() => validateQuestion("x".repeat(4001))).toThrow(/too long/);
  });

  it("validates capture bodies before sending", () => {
    expect(() => capture(conn, { notebook_id: "", url: "https://example.com" })).toThrow(/notebook/);
    expect(() => capture(conn, { notebook_id: "notebook:a", text: "  " })).toThrow(/selected text/);
  });

  it("builds selection bodies with page URL and title", () => {
    expect(selectionCaptureBody("notebook:a", "hello", "https://example.com/p", "A page")).toEqual({
      notebook_id: "notebook:a",
      text: "hello",
      title: "Selection: A page",
      page_url: "https://example.com/p",
    });
    expect(selectionCaptureBody("notebook:a", "hello", undefined, undefined)).toEqual({
      notebook_id: "notebook:a",
      text: "hello",
    });
  });
});
