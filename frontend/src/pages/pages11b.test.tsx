import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { Agent } from "../api/types";
import { mockFetch, org, payload, renderApp, signedIn, type Call } from "../test/helpers";

type H = (c: Call) => { status?: number; body?: unknown } | undefined;
const me = (role: "owner" | "admin" | "member" | "viewer" = "owner"): H => (c) =>
  c.url.endsWith("/me/") && c.method === "GET" ? { body: payload({ organizations: [org("o1", "Alpha", role)] }) } : undefined;
const paged = (results: unknown[]) => ({ count: results.length, next: null, previous: null, results });

const agentFixture = (over: Partial<Agent> = {}): Agent => ({
  id: "a1", public_key: "pk", website: "w1", website_name: "Shop", name: "Helper", description: "", agent_type: "chatbot", status: "draft", published_at: null,
  llm_provider: "demo", model: "demo-1", temperature: 0.4, max_tokens: 500, system_instructions: "Be kind", personality: "", tone: "friendly", language: "en",
  knowledge_bases: [], welcome_message: "Hi", conversation_rules: "", business_information: "", faqs: [], restricted_topics: [], escalation_rules: [],
  handoff_config: { enabled: false, method: "contact_form", triggers: [], email: "", phone: "", form_url: "", crm_webhook_url: "", message: "" } as Agent["handoff_config"],
  lead_config: { enabled: false, fields: ["name", "email"], required_fields: ["email"], prompt: "", success_message: "" } as Agent["lead_config"],
  widget_config: { name: "", avatar_url: "", theme: { primary_color: "#2563eb", mode: "light" }, position: "bottom-right", size: "medium", suggested_questions: [], show_branding: true } as unknown as Agent["widget_config"],
  voice_config: { voice: "x" }, conversations_count: 0, leads_count: 0, created_at: "", updated_at: "", ...over,
});
const catalog = { providers: { llm: [{ kind: "llm", name: "demo", display_name: "Demo", implemented: true, configured: true, enabled: true, is_default: true, models: [{ id: "demo-1", label: "Demo" }], default_model: "demo-1", voices: [] }], stt: [], tts: [] }, defaults: {} };

function agentApi(initial: Agent, extra: H[] = []) {
  let agent = initial;
  const handlers: H[] = [
    me(),
    (c) => (c.url.includes("agents/a1/readiness/") ? { body: { ready: true, errors: [], warnings: [] } } : undefined),
    (c) => (c.url.includes("ai/providers/") ? { body: catalog } : undefined),
    (c) => (c.url.includes("knowledge-bases/") ? { body: paged([{ id: "k1", name: "Docs", sources_count: 2, chunks_count: 9 }]) } : undefined),
    ...extra,
    (c) => (c.url.endsWith("agents/a1/") && c.method === "PATCH" ? { body: (agent = { ...agent, ...(c.body as object) }) } : undefined),
    (c) => (c.url.endsWith("agents/a1/") && c.method === "GET" ? { body: agent } : undefined),
  ];
  return handlers;
}

describe("websites", () => {
  it("shows an empty state with a way to add the first website", async () => {
    signedIn();
    mockFetch(me(), (c) => (c.url.includes("websites/") ? { body: paged([]) } : undefined));
    renderApp("/websites");
    expect(await screen.findByText("No websites yet")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: /Add (a|your first) website/ }).length).toBeGreaterThan(0);
  });

  it("hides the add button from viewers", async () => {
    signedIn();
    mockFetch(me("viewer"), (c) => (c.url.includes("websites/") ? { body: paged([]) } : undefined));
    renderApp("/websites");
    await screen.findByText("No websites yet");
    expect(screen.queryByRole("link", { name: /Add (a|your first) website/ })).toBeNull();
  });

  it("creates a website and shows a field error from the server", async () => {
    signedIn();
    let first = true;
    const { calls } = mockFetch(me(), (c) => {
      if (c.method === "POST" && c.url.endsWith("websites/")) {
        if (first) { first = false; return { status: 400, body: { url: ["Enter a valid URL."] } }; }
        return { status: 201, body: { id: "w9", name: "Shop", url: "https://shop.example" } };
      }
      if (c.url.includes("websites/w9/")) return { body: { id: "w9", name: "Shop", url: "https://shop.example", business_hours: {}, faqs: [], allowed_domains: [], products_services: [], social_links: {} } };
      return undefined;
    });
    renderApp("/websites/new");
    await userEvent.type(await screen.findByLabelText("Website name"), "Shop");
    await userEvent.type(screen.getByLabelText(/Website URL/i), "nope");
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    await userEvent.click(screen.getByRole("button", { name: /Add website/i }));
    expect(await screen.findByText("Enter a valid URL.")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull(); // field error only, no duplicate banner
    await userEvent.click(screen.getByRole("button", { name: "Skip for now" }));
    await waitFor(() => expect(calls.filter((c) => c.method === "POST")).toHaveLength(2));
  });
});

describe("agents", () => {
  it("creates an agent and opens it", async () => {
    signedIn();
    const { calls } = mockFetch(
      me(),
      (c) => (c.url.includes("websites/") ? { body: paged([{ id: "w1", name: "Shop" }]) } : undefined),
      (c) => (c.method === "POST" && c.url.endsWith("agents/") ? { status: 201, body: agentFixture() } : undefined),
      ...agentApi(agentFixture()),
    );
    renderApp("/agents/new");
    await userEvent.click(await screen.findByRole("button", { name: "Next" }));
    await userEvent.selectOptions(await screen.findByLabelText("Website"), "w1");
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Name"), "  Helper ");
    // Walk through Personality -> Knowledge -> Rules -> Review
    for (let i = 0; i < 4; i++) {
      await userEvent.click(screen.getByRole("button", { name: "Next" }));
    }
    await userEvent.click(screen.getByRole("button", { name: "Create agent" }));
    expect(await screen.findByRole("heading", { name: "Helper" })).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST" && c.url.endsWith("agents/"))?.body).toEqual({ website: "w1", name: "Helper", agent_type: "chatbot" });
  }, 15000);

  it("sends only editable fields when saving, and tracks unsaved changes", async () => {
    signedIn();
    const { calls } = mockFetch(...agentApi(agentFixture()));
    renderApp("/agents/a1");
    const name = await screen.findByLabelText("Name");
    expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled();
    await userEvent.clear(name);
    await userEvent.type(name, "Renamed");
    expect(screen.getByText("You have unsaved changes.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("All changes saved.")).toBeInTheDocument();
    const patch = calls.find((c) => c.method === "PATCH")!.body as Record<string, unknown>;
    expect(patch.name).toBe("Renamed");
    for (const k of ["voice_config", "website", "agent_type", "status", "id"]) expect(patch).not.toHaveProperty(k);
  });

  it("jumps to the tab holding a field the server rejected", async () => {
    signedIn();
    mockFetch(
      (c) => (c.method === "PATCH" ? { status: 400, body: { max_tokens: ["Ensure this value is less than or equal to 4000."] } } : undefined),
      ...agentApi(agentFixture()),
    );
    renderApp("/agents/a1");
    await userEvent.clear(await screen.findByLabelText("Name"));
    await userEvent.type(screen.getByLabelText("Name"), "X");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText(/less than or equal to 4000/)).toBeInTheDocument();
    expect(screen.getByLabelText(/Longest answer/)).toBeInTheDocument();
  });

  it("explains why publishing is refused", async () => {
    signedIn();
    mockFetch(
      (c) => (c.url.endsWith("agents/a1/publish/") ? { status: 400, body: { detail: "Agent is not ready." } } : undefined),
      (c) => (c.url.endsWith("agents/a1/readiness/") ? { body: { ready: false, errors: [{ code: "no_kb", message: "Attach a knowledge base." }], warnings: [] } } : undefined),
      ...agentApi(agentFixture()),
    );
    renderApp("/agents/a1");
    await userEvent.click(await screen.findByRole("button", { name: "Publish" }));
    expect(await screen.findByText("Not ready to go live")).toBeInTheDocument();
    expect(screen.getAllByText("Attach a knowledge base.").length).toBeGreaterThan(0);
  });

  it("publishes and shows the new status", async () => {
    signedIn();
    mockFetch(
      (c) => (c.url.endsWith("agents/a1/publish/") ? { body: agentFixture({ status: "published" }) } : undefined),
      ...agentApi(agentFixture()),
    );
    renderApp("/agents/a1");
    await userEvent.click(await screen.findByRole("button", { name: "Publish" }));
    expect(await screen.findByRole("button", { name: "Pause" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete" })).toBeNull(); // a live agent cannot be deleted
  });

  it("is read-only for viewers and for archived agents", async () => {
    signedIn();
    mockFetch(...agentApi(agentFixture()).map((h, i) => (i === 0 ? me("viewer") : h)));
    const first = renderApp("/agents/a1");
    expect(await screen.findByLabelText("Name")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Publish" })).toBeNull();
    first.unmount();
    mockFetch(...agentApi(agentFixture({ status: "archived" })));
    renderApp("/agents/a1");
    expect(await screen.findByText(/Restore it to make changes/)).toBeInTheDocument();
    expect(screen.getByLabelText("Name")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Restore" })).toBeInTheDocument();
  });

  it("lets a member start testing but not publish", async () => {
    signedIn();
    mockFetch(...agentApi(agentFixture()).map((h, i) => (i === 0 ? me("member") : h)));
    renderApp("/agents/a1");
    expect(await screen.findByRole("button", { name: "Start testing" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Publish" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
  });

  it("re-checks readiness after saving", async () => {
    signedIn();
    const { calls } = mockFetch(...agentApi(agentFixture()));
    renderApp("/agents/a1");
    await userEvent.type(await screen.findByLabelText("Name"), "!");
    const before = calls.filter((c) => c.url.includes("readiness")).length;
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(calls.filter((c) => c.url.includes("readiness")).length).toBe(before + 1));
  });

  it("filters the agent list by status", async () => {
    signedIn();
    const { calls } = mockFetch(me(), (c) => (c.url.includes("agents/") ? { body: paged([agentFixture()]) } : undefined));
    renderApp("/agents");
    await screen.findByText("Helper");
    await userEvent.selectOptions(screen.getByLabelText(/status/i), "published");
    await waitFor(() => expect(calls.some((c) => c.url.includes("status=published"))).toBe(true));
  });
});

describe("knowledge", () => {
  const base = { id: "k1", name: "Docs", description: "", website: null, sources_count: 1, chunks_count: 0, created_at: "" };
  const src = (over = {}) => ({ id: "s1", knowledge_base: "k1", source_type: "text", title: "Notes", url: "", status: "processing", error: "", chunk_count: 0, managed: false, updated_at: "", created_at: "", ...over });

  it("lists sources with their status and shows a failure reason", async () => {
    signedIn();
    mockFetch(me(), (c) => (c.url.endsWith("knowledge-bases/k1/") ? { body: base } : undefined),
      (c) => (c.url.includes("knowledge-sources/") ? { body: paged([src({ status: "failed", error: "Could not reach the site" })]) } : undefined));
    renderApp("/knowledge/k1");
    expect(await screen.findByText("Could not reach the site")).toBeInTheDocument();
  });

  it("adds a text source", async () => {
    signedIn();
    const { calls } = mockFetch(me(), (c) => (c.url.endsWith("knowledge-bases/k1/") ? { body: base } : undefined),
      (c) => (c.method === "POST" && c.url.endsWith("knowledge-sources/") ? { status: 201, body: src() } : undefined),
      (c) => (c.url.includes("knowledge-sources/") ? { body: paged([]) } : undefined));
    renderApp("/knowledge/k1");
    await userEvent.click(await screen.findByRole("button", { name: "Add knowledge" }));
    await userEvent.selectOptions(await screen.findByLabelText("What are you adding?"), "text");
    await userEvent.type(screen.getByLabelText(/Title/), "Notes");
    await userEvent.type(screen.getByLabelText(/Text/), "Opening hours are 9 to 5");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url.endsWith("knowledge-sources/"))).toBe(true));
  });
});
