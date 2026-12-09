import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Agent } from "../api/types";
import { mockFetch, org, payload, renderApp, signedIn, type Call } from "../test/helpers";

type H = (c: Call) => { status?: number; body?: unknown } | undefined;
const me = (role: "owner" | "admin" | "member" | "viewer" = "owner"): H => (c) =>
  c.url.endsWith("/me/") && c.method === "GET" ? { body: payload({ organizations: [org("o1", "Alpha", role)] }) } : undefined;

const voiceCfg = {
  stt_provider: "demo", stt_model: "demo-stt", tts_provider: "demo", tts_model: "demo-tts", tts_voice: "alpha", accent: "", speed: 1, greeting: "Hello",
  conversation_flow: "", fallback_message: "Sorry?", call_behavior: { max_duration_seconds: 600, silence_timeout_seconds: 10, allow_interruptions: true },
  transfer: { enabled: false, phone: "" }, business_hours: { mode: "always", outside_hours_message: "Closed" },
};
const agent = (over: Partial<Agent> = {}): Agent => ({
  id: "a1", public_key: "pk_1", website: "w1", website_name: "Shop", name: "Helper", description: "", agent_type: "chatbot", status: "published", published_at: null,
  llm_provider: "demo", model: "demo-1", temperature: 0.4, max_tokens: 500, system_instructions: "x", personality: "", tone: "", language: "en", knowledge_bases: [],
  welcome_message: "Hi there", conversation_rules: "", business_information: "", faqs: [], restricted_topics: [], escalation_rules: [],
  handoff_config: { enabled: false, method: "contact_form", triggers: [], email: "", phone: "", form_url: "", crm_webhook_url: "", message: "" } as Agent["handoff_config"],
  lead_config: { enabled: false, fields: [], required_fields: [], prompt: "", success_message: "" } as Agent["lead_config"],
  widget_config: { name: "", avatar_url: "", theme: { primary_color: "#2563eb", mode: "light" }, position: "bottom-right", size: "medium", suggested_questions: ["What are your hours?"], show_branding: true } as unknown as Agent["widget_config"],
  voice_config: voiceCfg, conversations_count: 0, leads_count: 0, created_at: "", updated_at: "", ...over,
});
const catalog = { providers: { llm: [], stt: [{ kind: "stt", name: "demo", display_name: "Demo STT", implemented: true, configured: true, enabled: true, is_default: true, models: [], default_model: "demo-stt", voices: [] }, { kind: "stt", name: "other", display_name: "Other STT", implemented: true, configured: true, enabled: true, is_default: false, models: [], default_model: "o-stt", voices: [] }],
  tts: [{ kind: "tts", name: "demo", display_name: "Demo TTS", implemented: true, configured: true, enabled: true, is_default: true, models: [], default_model: "demo-tts", voices: ["alpha", "beta"] }] }, defaults: {} };
const base = (a: Agent, role: "owner" | "admin" | "member" | "viewer" = "owner"): H[] => [
  me(role),
  (c) => (c.url.endsWith("agents/a1/") && c.method === "GET" ? { body: a } : undefined),
  (c) => (c.url.includes("readiness") ? { body: { ready: true, errors: [], warnings: [] } } : undefined),
  (c) => (c.url.includes("ai/providers/") ? { body: catalog } : undefined),
  (c) => (c.url.includes("knowledge-bases/") ? { body: { count: 0, next: null, previous: null, results: [] } } : undefined),
];
const reply = (text: string, extra = {}) => ({ conversation_id: "c1", reply: { id: "m", role: "assistant", content: text, created_at: "" }, sources: [], handoff: false, ...extra });

describe("test chat", () => {
  it("sends a message, shows the answer with its sources, and continues the same conversation", async () => {
    signedIn();
    let n = 0;
    const { calls } = mockFetch((c) => (c.url.endsWith("agents/a1/chat/") ? { body: reply(`answer ${++n}`, { sources: [{ chunk_id: "1", score: 0.9, source_id: "s", source_title: "Hours page", source_url: "" }] }) } : undefined), ...base(agent()));
    renderApp("/agents/a1/playground");
    expect(await screen.findByText("Hi there")).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Your message"), "hello{enter}");
    expect(await screen.findByText("answer 1")).toBeInTheDocument();
    expect(screen.getAllByText("Hours page", { exact: false }).length).toBeGreaterThan(0);
    await userEvent.type(screen.getByLabelText("Your message"), "again{enter}");
    await screen.findByText("answer 2");
    const posts = calls.filter((c) => c.url.endsWith("agents/a1/chat/"));
    expect(posts[0].body).toEqual({ message: "hello" });
    expect(posts[1].body).toEqual({ message: "again", conversation_id: "c1" });
  });

  it("starts a fresh conversation after New conversation", async () => {
    signedIn();
    const { calls } = mockFetch((c) => (c.url.endsWith("agents/a1/chat/") ? { body: reply("ok") } : undefined), ...base(agent()));
    renderApp("/agents/a1/playground");
    await userEvent.type(await screen.findByLabelText("Your message"), "one{enter}");
    await screen.findByText("ok");
    await userEvent.click(screen.getByRole("button", { name: "New conversation" }));
    await userEvent.type(screen.getByLabelText("Your message"), "two{enter}");
    await waitFor(() => expect(calls.filter((c) => c.url.endsWith("chat/"))).toHaveLength(2));
    expect(calls.filter((c) => c.url.endsWith("chat/"))[1].body).toEqual({ message: "two" });
  });

  it("keeps what was typed and explains when the server cannot answer", async () => {
    signedIn();
    mockFetch((c) => (c.url.endsWith("agents/a1/chat/") ? { status: 503, body: { detail: "The AI service is not available." } } : undefined), ...base(agent()));
    renderApp("/agents/a1/playground");
    await userEvent.type(await screen.findByLabelText("Your message"), "hello{enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent("not available");
    expect(screen.getByLabelText("Your message")).toHaveValue("hello");
  });

  it("stops the conversation when the agent hands over to a person", async () => {
    signedIn();
    mockFetch((c) => (c.url.endsWith("agents/a1/chat/") ? { body: reply("A person will contact you.", { handoff: true }) } : undefined), ...base(agent()));
    renderApp("/agents/a1/playground");
    await userEvent.type(await screen.findByLabelText("Your message"), "human please{enter}");
    expect(await screen.findByText(/handed this conversation over/)).toBeInTheDocument();
    expect(screen.getByLabelText("Your message")).toBeDisabled();
  });

  it("uses a suggested question and blocks viewers", async () => {
    signedIn();
    const { calls } = mockFetch((c) => (c.url.endsWith("agents/a1/chat/") ? { body: reply("9 to 5") } : undefined), ...base(agent()));
    const first = renderApp("/agents/a1/playground");
    await userEvent.click(await screen.findByRole("button", { name: "What are your hours?" }));
    await screen.findByText("9 to 5");
    expect(calls.find((c) => c.url.endsWith("chat/"))?.body).toEqual({ message: "What are your hours?" });
    first.unmount();
    mockFetch(...base(agent(), "viewer"));
    renderApp("/agents/a1/playground");
    expect(await screen.findByLabelText("Your message")).toBeDisabled();
  });
});

describe("install code", () => {
  const embed = { public_key: "pk_1", script_url: "https://x/widget.js", snippet: '<script src="https://x/widget.js" data-agent="pk_1" async></script>', live: true, allowed_domains: [], notes: ["No allowed domains are set."] };
  const api = (role: "owner" | "member" = "owner", extra: H[] = []) => [...extra, (c: Call) => (c.url.endsWith("agents/a1/embed/") ? { body: embed } : undefined), ...base(agent(), role)];

  it("shows the code, the notes, and copies it", async () => {
    signedIn();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    mockFetch(...api());
    renderApp("/agents/a1/embed");
    expect(await screen.findByLabelText("Embed code")).toHaveTextContent('data-agent="pk_1"');
    expect(screen.getByText("No allowed domains are set.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Copy code" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(embed.snippet));
  });

  it("makes a new code only after confirmation, and only for admins", async () => {
    signedIn();
    const { calls } = mockFetch(...api("owner", [(c) => (c.url.endsWith("rotate-key/") ? { body: agent() } : undefined)]));
    const first = renderApp("/agents/a1/embed");
    await userEvent.click(await screen.findByRole("button", { name: "Create a new code" }));
    expect(calls.some((c) => c.url.endsWith("rotate-key/"))).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "Create new code" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url.endsWith("rotate-key/"))).toBe(true));
    first.unmount();
    mockFetch(...api("member"));
    renderApp("/agents/a1/embed");
    await screen.findByLabelText("Embed code");
    expect(screen.queryByRole("button", { name: "Create a new code" })).toBeNull();
  });
});

describe("test call", () => {
  beforeEach(() => { window.HTMLMediaElement.prototype.play = vi.fn(() => Promise.resolve()); window.HTMLMediaElement.prototype.pause = vi.fn(); });
  const limits = { max_duration_seconds: 600, seconds_left: 590, silence_timeout_seconds: 10, allow_interruptions: true };
  const turn = (over = {}) => ({ call: { id: "call1", status: "active" }, text: "Hello, how can I help?", user_text: "", ended: false, outcome: "", handoff: false, transfer_phone: "", fallback: false, error: "", audio: null, sources: [], limits, ...over });
  const voice = () => agent({ agent_type: "conversational" });

  it("starts a call, shows the transcript and sends typed replies", async () => {
    signedIn();
    const { calls } = mockFetch(
      (c) => (c.url.endsWith("agents/a1/calls/") ? { status: 201, body: turn() } : undefined),
      (c) => (c.url.endsWith("calls/call1/turn/") ? { body: turn({ user_text: "my order", text: "Let me check." }) } : undefined),
      ...base(voice()),
    );
    renderApp("/agents/a1/call");
    await userEvent.click(await screen.findByRole("button", { name: "Start call" }));
    expect(await screen.findByText("Hello, how can I help?")).toBeInTheDocument();
    expect(calls.find((c) => c.url.endsWith("agents/a1/calls/"))?.body).toEqual({ ignore_business_hours: true });
    expect(screen.getByLabelText("Time left")).toHaveTextContent("9:50 left");
    await userEvent.type(screen.getByLabelText("Type your reply"), "my order");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("Let me check.")).toBeInTheDocument();
    expect(screen.getByText("my order", { selector: "li" })).toBeInTheDocument();
    expect(calls.find((c) => c.url.endsWith("turn/"))?.body).toEqual({ text: "my order" });
  });

  it("hangs up and offers another call; shows when the agent ends the call", async () => {
    signedIn();
    const { calls } = mockFetch(
      (c) => (c.url.endsWith("agents/a1/calls/") ? { status: 201, body: turn() } : undefined),
      (c) => (c.url.endsWith("calls/call1/end/") ? { body: {} } : undefined),
      ...base(voice()),
    );
    renderApp("/agents/a1/call");
    await userEvent.click(await screen.findByRole("button", { name: "Start call" }));
    await userEvent.click(await screen.findByRole("button", { name: "Hang up" }));
    expect(await screen.findByText(/Call ended/)).toBeInTheDocument();
    expect(calls.some((c) => c.url.endsWith("calls/call1/end/"))).toBe(true);
    expect(screen.queryByLabelText("Type your reply")).toBeNull();
    expect(screen.getByRole("button", { name: "Start another call" })).toBeInTheDocument();
  });

  it("explains a refusal to start (for example outside business hours)", async () => {
    signedIn();
    mockFetch((c) => (c.url.endsWith("agents/a1/calls/") ? { status: 503, body: { detail: "Speech service is not configured." } } : undefined), ...base(voice()));
    renderApp("/agents/a1/call");
    await userEvent.click(await screen.findByRole("button", { name: "Start call" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Speech service is not configured.");
  });

  it("does not offer calls for a chat agent", async () => {
    signedIn();
    mockFetch(...base(agent()));
    renderApp("/agents/a1/call");
    expect(await screen.findByText(/This is a chat agent/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start call" })).toBeNull();
  });
});

describe("voice settings", () => {
  const patchable = (a: Agent, role: "owner" | "viewer" = "owner"): H[] => [(c) => (c.method === "PATCH" ? { body: { ...a, ...(c.body as object) } } : undefined), ...base(a, role)];

  it("shows the Voice tab only for agents that can speak", async () => {
    signedIn();
    mockFetch(...patchable(agent()));
    const first = renderApp("/agents/a1");
    await screen.findByLabelText("Name");
    expect(screen.queryByRole("tab", { name: "Voice" })).toBeNull();
    first.unmount();
    mockFetch(...patchable(agent({ agent_type: "voice" })));
    renderApp("/agents/a1");
    expect(await screen.findByRole("tab", { name: "Voice" })).toBeInTheDocument();
  });

  it("saves changed voice settings and resets the voice when the provider changes", async () => {
    signedIn();
    const { calls } = mockFetch(...patchable(agent({ agent_type: "voice" })));
    renderApp("/agents/a1");
    await userEvent.click(await screen.findByRole("tab", { name: "Voice" }));
    await userEvent.selectOptions(screen.getByLabelText("Speech to text"), "other");
    await userEvent.clear(screen.getByLabelText("Greeting"));
    await userEvent.type(screen.getByLabelText("Greeting"), "Welcome!");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await screen.findByText("All changes saved.");
    const sent = (calls.find((c) => c.method === "PATCH")!.body as { voice_config: Record<string, unknown> }).voice_config;
    expect(sent).toMatchObject({ stt_provider: "other", stt_model: "o-stt", greeting: "Welcome!" });
  });

  it("only asks for a phone number when transfer is on", async () => {
    signedIn();
    mockFetch(...patchable(agent({ agent_type: "voice" })));
    renderApp("/agents/a1");
    await userEvent.click(await screen.findByRole("tab", { name: "Voice" }));
    expect(screen.queryByLabelText("Phone number to transfer to")).toBeNull();
    await userEvent.click(screen.getByLabelText("Transfer to a person on request"));
    expect(screen.getByLabelText("Phone number to transfer to")).toBeInTheDocument();
  });
});
