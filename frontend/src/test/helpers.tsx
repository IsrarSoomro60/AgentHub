import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { vi } from "vitest";
import { AppRoutes } from "../App";
import { AuthProvider } from "../auth/AuthContext";
import type { AuthPayload, Membership } from "../api/types";

export interface Call { method: string; url: string; headers: Record<string, string>; body: unknown }
type Handler = (call: Call) => { status?: number; body?: unknown; headers?: Record<string, string> } | undefined;

/** Replaces fetch with a scripted fake. Handlers are tried in order; the first that answers wins. */
export function mockFetch(...handlers: Handler[]) {
  const calls: Call[] = [];
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const call: Call = {
      method: init?.method ?? "GET",
      url: String(input),
      headers: (init?.headers ?? {}) as Record<string, string>,
      body: typeof init?.body === "string" ? JSON.parse(init.body) : init?.body,
    };
    calls.push(call);
    for (const h of handlers) {
      const r = h(call);
      if (r) {
        const status = r.status ?? 200;
        const text = r.body === undefined ? "" : JSON.stringify(r.body);
        return new Response(status === 204 ? null : text, { status, headers: r.headers });
      }
    }
    return new Response(JSON.stringify({ detail: `unexpected ${call.method} ${call.url}` }), { status: 599 });
  });
  vi.stubGlobal("fetch", fn);
  return { calls, fn };
}

export const org = (id: string, name: string, role: Membership["role"] = "owner"): Membership => ({
  role,
  organization: { id, name, slug: name.toLowerCase(), business_name: "", industry: "", website_url: "", plan: { code: "free", name: "Free" }, config: {}, created_at: "2026-01-01" },
});

export const payload = (over: Partial<AuthPayload> = {}): AuthPayload => ({
  user: { id: "u1", email: "a@a.com", full_name: "Ada Lovelace", phone: "", avatar_url: "", timezone: "UTC", email_verified: true, date_joined: "2026-01-01" },
  organizations: [org("o1", "Alpha")],
  ...over,
});

export function signedIn() {
  localStorage.setItem("aip.access", "acc1");
  localStorage.setItem("aip.refresh", "ref1");
}

export function renderApp(path = "/") {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  );
}
