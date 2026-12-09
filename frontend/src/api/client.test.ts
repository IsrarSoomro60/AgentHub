import { describe, expect, it, vi } from "vitest";
import { ApiError, SESSION_ENDED, api, parseError, session } from "./client";
import { mockFetch } from "../test/helpers";

describe("parseError", () => {
  it("reads {detail}", () => {
    const e = parseError(403, { detail: "Nope." });
    expect([e.status, e.message]).toEqual([403, "Nope."]);
  });
  it("reads field errors and uses the first as the message", () => {
    const e = parseError(400, { email: ["Already used."], password: ["Too short.", "Too common."] });
    expect(e.field("email")).toBe("Already used.");
    expect(e.fields.password).toHaveLength(2);
    expect(e.message).toBe("Already used.");
  });
  it("reads a plain list and nested objects", () => {
    expect(parseError(400, ["a", "b"]).message).toBe("a b");
    expect(parseError(400, { config: { retention_days: ["Use 7 to 3650."] } }).field("config")).toBe("Use 7 to 3650.");
  });
  it("keeps the request id from the body or the header", () => {
    expect(parseError(500, { detail: "x", request_id: "r1" }).requestId).toBe("r1");
    expect(parseError(500, null, new Headers({ "X-Request-ID": "r2" })).requestId).toBe("r2");
  });
  it("has friendly defaults when the server says nothing", () => {
    expect(parseError(0, null).message).toMatch(/reach the server/i);
    expect(parseError(429, null).message).toMatch(/too many/i);
    expect(parseError(502, null).message).toMatch(/went wrong/i);
    expect(parseError(403, null).message).toMatch(/permission/i);
  });
  it("reads Retry-After only when it is a number", () => {
    expect(parseError(429, null, new Headers({ "Retry-After": "900" })).retryAfter).toBe(900);
    expect(parseError(429, null, new Headers({ "Retry-After": "soon" })).retryAfter).toBeUndefined();
  });
});

describe("api", () => {
  it("sends the token and organization, and builds the query", async () => {
    session.setTokens({ access: "A", refresh: "R" });
    session.setOrg("org-1");
    const { calls } = mockFetch(() => ({ body: { ok: true } }));
    await api("agents/", { query: { page: 2, search: "a b", empty: "", none: undefined } });
    expect(calls[0].url).toBe("/api/v1/agents/?page=2&search=a+b");
    expect(calls[0].headers.Authorization).toBe("Bearer A");
    expect(calls[0].headers["X-Organization"]).toBe("org-1");
  });
  it("sends JSON bodies and returns undefined for 204", async () => {
    const { calls } = mockFetch(() => ({ status: 204 }));
    expect(await api("x/", { method: "DELETE", body: { password: "p" }, auth: false })).toBeUndefined();
    expect(calls[0].headers["Content-Type"]).toBe("application/json");
    expect(calls[0].body).toEqual({ password: "p" });
  });
  it("sends no credentials on public calls", async () => {
    session.setTokens({ access: "A", refresh: "R" });
    session.setOrg("o");
    const { calls } = mockFetch(() => ({ body: {} }));
    await api("auth/login/", { method: "POST", body: {}, auth: false });
    expect(calls[0].headers.Authorization).toBeUndefined();
    expect(calls[0].headers["X-Organization"]).toBeUndefined();
  });
  it("renews the token once on 401 and repeats the call", async () => {
    session.setTokens({ access: "old", refresh: "R1" });
    const { calls } = mockFetch(
      (c) => (c.url.endsWith("auth/refresh/") ? { body: { access: "new", refresh: "R2" } } : undefined),
      (c) => (c.headers.Authorization === "Bearer old" ? { status: 401, body: { detail: "expired" } } : { body: { fine: 1 } }),
    );
    expect(await api("me/")).toEqual({ fine: 1 });
    expect(calls.map((c) => c.url)).toEqual(["/api/v1/me/", "/api/v1/auth/refresh/", "/api/v1/me/"]);
    expect(calls[1].body).toEqual({ refresh: "R1" });
    expect(session.tokens()).toEqual({ access: "new", refresh: "R2" }); // the rotated refresh token is kept
  });
  it("shares ONE refresh between calls that fail together", async () => {
    session.setTokens({ access: "old", refresh: "R1" });
    const { calls } = mockFetch(
      (c) => (c.url.endsWith("auth/refresh/") ? { body: { access: "new", refresh: "R2" } } : undefined),
      (c) => (c.headers.Authorization === "Bearer old" ? { status: 401 } : { body: { ok: 1 } }),
    );
    await Promise.all([api("a/"), api("b/"), api("c/")]);
    expect(calls.filter((c) => c.url.endsWith("auth/refresh/"))).toHaveLength(1);
  });
  it("signs out when the refresh fails", async () => {
    session.setTokens({ access: "old", refresh: "R1" });
    session.setOrg("o");
    const ended = vi.fn();
    window.addEventListener(SESSION_ENDED, ended);
    mockFetch((c) => (c.url.endsWith("auth/refresh/") ? { status: 401 } : { status: 401, body: { detail: "expired" } }));
    await expect(api("me/")).rejects.toMatchObject({ status: 401 });
    expect(session.tokens()).toBeNull();
    expect(session.org()).toBeNull();
    expect(ended).toHaveBeenCalledTimes(1);
    window.removeEventListener(SESSION_ENDED, ended);
  });
  it("does not try to renew a wrong login password", async () => {
    session.setTokens({ access: "A", refresh: "R" });
    const { calls } = mockFetch(() => ({ status: 401, body: { detail: "No active account found." } }));
    await expect(api("auth/login/", { method: "POST", body: {}, auth: false })).rejects.toMatchObject({ message: "No active account found." });
    expect(calls).toHaveLength(1);
    expect(session.tokens()).not.toBeNull();
  });
  it("only repeats once: a second 401 after renewing is an error and a sign-out", async () => {
    session.setTokens({ access: "old", refresh: "R1" });
    const { calls } = mockFetch(
      (c) => (c.url.endsWith("auth/refresh/") ? { body: { access: "new" } } : undefined),
      () => ({ status: 401 }),
    );
    await expect(api("me/")).rejects.toBeInstanceOf(ApiError);
    expect(calls.filter((c) => c.url.endsWith("me/"))).toHaveLength(2);
    expect(session.tokens()).toBeNull();
  });
  it("reports a network failure as status 0", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));
    await expect(api("x/")).rejects.toMatchObject({ status: 0 });
  });
  it("passes through errors with the request id", async () => {
    mockFetch(() => ({ status: 500, body: { detail: "Something went wrong.", request_id: "abc" } }));
    await expect(api("x/", { auth: false })).rejects.toMatchObject({ status: 500, requestId: "abc" });
  });
});
