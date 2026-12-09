/**
 * The one place that talks to the Django API.
 *
 * - Adds the access token and the active organization (X-Organization) to every call.
 * - When the server says 401, asks for a new access token ONCE (shared by all calls that failed at the same moment) and
 *   repeats the call. If that fails too, the person is signed out.
 * - Turns every error into an ApiError with the server's message, per-field messages and request id.
 */
import type { Tokens } from "./types";

export const API_BASE = "/api/v1";
const KEYS = { access: "aip.access", refresh: "aip.refresh", org: "aip.org" } as const;

function read(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null; // private windows can block storage; the app then works until the page is reloaded
  }
}
function write(key: string, value: string | null) {
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, value);
  } catch {
    /* ignore */
  }
}

export const session = {
  tokens(): Tokens | null {
    const access = read(KEYS.access);
    const refresh = read(KEYS.refresh);
    return access && refresh ? { access, refresh } : null;
  },
  setTokens(t: Tokens | null) {
    write(KEYS.access, t?.access ?? null);
    write(KEYS.refresh, t?.refresh ?? null);
  },
  org: () => read(KEYS.org),
  setOrg: (id: string | null) => write(KEYS.org, id),
  clear() {
    this.setTokens(null);
    write(KEYS.org, null);
  },
};

/** Fired when the session can no longer be renewed, so the app can show the login page. */
export const SESSION_ENDED = "aip:session-ended";

export class ApiError extends Error {
  status: number;
  fields: Record<string, string[]>;
  requestId?: string;
  retryAfter?: number;
  constructor(status: number, message: string, fields: Record<string, string[]> = {}, requestId?: string, retryAfter?: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.fields = fields;
    this.requestId = requestId;
    this.retryAfter = retryAfter;
  }
  /** First message for a field, or undefined. */
  field(name: string): string | undefined {
    return this.fields[name]?.[0];
  }
}

const asList = (v: unknown): string[] => (Array.isArray(v) ? v.map(String) : typeof v === "string" ? [v] : v && typeof v === "object" ? Object.values(v).flatMap(asList) : []);

/** Understands the shapes DRF produces: {detail}, {field: [msgs]}, [msgs], and our {detail, request_id}. */
export function parseError(status: number, body: unknown, headers?: Headers): ApiError {
  const requestId = (body as { request_id?: string } | null)?.request_id ?? headers?.get("X-Request-ID") ?? undefined;
  const retry = headers?.get("Retry-After");
  const retryAfter = retry && /^\d+$/.test(retry) ? Number(retry) : undefined;
  let message = "";
  const fields: Record<string, string[]> = {};
  if (body && typeof body === "object" && !Array.isArray(body)) {
    for (const [key, value] of Object.entries(body as Record<string, unknown>)) {
      if (key === "detail") message = asList(value).join(" ");
      else if (key !== "request_id") fields[key] = asList(value);
    }
  } else if (Array.isArray(body)) {
    message = asList(body).join(" ");
  }
  if (!message) {
    const first = Object.values(fields).find((m) => m.length);
    if (first) message = first[0];
  }
  if (!message) {
    message =
      status === 0 ? "Cannot reach the server. Check your connection." :
      status === 429 ? "Too many attempts. Please wait and try again." :
      status >= 500 ? "Something went wrong on the server. Please try again." :
      status === 403 ? "You do not have permission to do that." :
      status === 404 ? "Not found." : "The request could not be completed.";
  }
  return new ApiError(status, message, fields, requestId, retryAfter);
}

let refreshing: Promise<boolean> | null = null;

async function renewAccessToken(): Promise<boolean> {
  const tokens = session.tokens();
  if (!tokens) return false;
  try {
    const res = await fetch(`${API_BASE}/auth/refresh/`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh: tokens.refresh }),
    });
    if (!res.ok) return false;
    const data = (await res.json()) as { access: string; refresh?: string };
    session.setTokens({ access: data.access, refresh: data.refresh ?? tokens.refresh });
    return true;
  } catch {
    return false;
  }
}

function renewOnce(): Promise<boolean> {
  if (!refreshing) refreshing = renewAccessToken().finally(() => { refreshing = null; });
  return refreshing;
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  query?: Record<string, string | number | boolean | undefined | null>;
  /** Public calls (login, register ...) send no token and never trigger a refresh. */
  auth?: boolean;
  /** Pass a form to upload files; the browser sets the content type. */
  form?: FormData;
  signal?: AbortSignal;
}

function buildUrl(path: string, query?: RequestOptions["query"]) {
  const url = `${API_BASE}/${path.replace(/^\//, "")}`;
  if (!query) return url;
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(query)) if (v !== undefined && v !== null && v !== "") params.set(k, String(v));
  const s = params.toString();
  return s ? `${url}?${s}` : url;
}

async function send(path: string, opts: RequestOptions): Promise<Response> {
  const headers: Record<string, string> = {};
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";
  if (opts.auth !== false) {
    const t = session.tokens();
    if (t) headers.Authorization = `Bearer ${t.access}`;
    const org = session.org();
    if (org) headers["X-Organization"] = org;
  }
  try {
    return await fetch(buildUrl(path, opts.query), {
      method: opts.method ?? "GET",
      headers,
      body: opts.form ?? (opts.body !== undefined ? JSON.stringify(opts.body) : undefined),
      signal: opts.signal,
    });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw parseError(0, null);
  }
}

export async function api<T = unknown>(path: string, opts: RequestOptions = {}): Promise<T> {
  let res = await send(path, opts);
  if (res.status === 401 && opts.auth !== false && session.tokens()) {
    if (await renewOnce()) res = await send(path, opts);
    if (res.status === 401) {
      session.clear();
      window.dispatchEvent(new Event(SESSION_ENDED));
    }
  }
  if (res.status === 204) return undefined as T;
  let body: unknown = null;
  const text = await res.text();
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = null;
    }
  }
  if (!res.ok) throw parseError(res.status, body, res.headers);
  return body as T;
}

/** Downloads a file (for example the leads CSV) with the same sign-in and renewal rules as `api`. */
export async function download(path: string, query?: RequestOptions["query"]): Promise<{ blob: Blob; filename: string; truncated: boolean }> {
  let res = await send(path, { query });
  if (res.status === 401 && session.tokens()) {
    if (await renewOnce()) res = await send(path, { query });
    if (res.status === 401) { session.clear(); window.dispatchEvent(new Event(SESSION_ENDED)); }
  }
  if (!res.ok) {
    let body: unknown = null;
    try { body = JSON.parse(await res.text()); } catch { /* not JSON */ }
    throw parseError(res.status, body, res.headers);
  }
  const name = /filename="?([^";]+)"?/.exec(res.headers.get("Content-Disposition") ?? "")?.[1] ?? "download";
  return { blob: await res.blob(), filename: name, truncated: res.headers.get("X-Truncated") === "true" };
}
