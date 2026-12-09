import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { mockFetch, org, payload, renderApp, signedIn, type Call } from "../test/helpers";

type H = (c: Call) => { status?: number; body?: unknown; headers?: Record<string, string> } | undefined;
type Role = "owner" | "admin" | "member" | "viewer";
const me = (role: Role = "owner"): H => (c) => (c.url.endsWith("/me/") && c.method === "GET" ? { body: payload({ organizations: [org("o1", "Alpha", role)] }) } : undefined);
const paged = (results: unknown[], count = results.length) => ({ count, next: null, previous: null, results });
const agentsH: H = (c) => (c.url.includes("/agents/") && !c.url.includes("analytics") && c.method === "GET" ? { body: paged([{ id: "a1", name: "Helper" }, { id: "a2", name: "Seller" }]) } : undefined);

const conv = (over = {}) => ({ id: "c1", agent: "a1", agent_name: "Helper", channel: "widget", status: "ended", started_at: "2026-10-20T10:00:00Z", ended_at: null, duration_seconds: 125, visitor_name: "Sam", visitor_email: "", message_count: 4, first_question: "Do you ship abroad?", lead_count: 0, has_lead: false, handoff_requested: false, handoff_reason: "", outcome: "resolved", rating: 5, ...over });
const detail = (over = {}) => ({ ...conv(), page_url: "https://shop.example/pricing", rating_comment: "Great", summary: "", total_tokens: 321, average_response_ms: 900, leads: [{ id: "l1", name: "Sam", email: "sam@x.com", phone: "", company: "", created_at: "" }],
  messages: [{ id: "m1", role: "user", content: "Do you ship abroad?", created_at: "2026-10-20T10:00:00Z" }, { id: "m2", role: "assistant", content: "Yes, worldwide.", created_at: "2026-10-20T10:00:02Z", sources: [{ chunk_id: "1", score: 0.8, source_id: "s", source_title: "Shipping", source_url: "" }] }], ...over });
const lead = (over = {}) => ({ id: "l1", agent: "a1", agent_name: "Helper", conversation: "c1", name: "Sam Buyer", email: "sam@x.com", phone: "", company: "Acme", requirements: "Bulk order", source: "chatbot", created_at: "2026-10-20T10:00:00Z", updated_at: "", ...over });

describe("overview", () => {
  it("shows today's numbers and the latest conversations", async () => {
    signedIn();
    mockFetch(me(), (c) => (c.url.includes("dashboard/") ? { body: { agents: { total: 3, active: 2, by_status: { draft: 1 }, by_type: {} }, totals: { conversations: 40, calls: 2, leads: 9, handoffs: 3 }, today: { conversations: 5, leads: 1 }, usage: { month_start: "2026-10-01", ai_replies: 120, tokens: 5000 }, recent_conversations: [conv()] } } : undefined));
    renderApp("/");
    expect(await screen.findByText("2 active · 1 draft")).toBeInTheDocument();
    expect(screen.getByText("40")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Do you ship abroad?" })).toHaveAttribute("href", "/conversations/c1");
  });
});

describe("conversations", () => {
  it("lists conversations, filters through the server, and can clear the filters", async () => {
    signedIn();
    const { calls } = mockFetch(me(), agentsH, (c) => (c.url.includes("conversations/") ? { body: paged([conv()]) } : undefined));
    renderApp("/conversations");
    expect(await screen.findByText("Do you ship abroad?")).toBeInTheDocument();
    expect(screen.getByText("Resolved", { selector: "span" })).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Outcome"), "handoff");
    await userEvent.selectOptions(screen.getByLabelText("Agent"), "a2");
    await waitFor(() => expect(calls.some((c) => c.url.includes("outcome=handoff") && c.url.includes("agent=a2"))).toBe(true));
    await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    await waitFor(() => expect(calls.at(-1)!.url).not.toContain("outcome="));
  });

  it("searches after a short pause, not on every key", async () => {
    signedIn();
    const { calls } = mockFetch(me(), agentsH, (c) => (c.url.includes("conversations/") ? { body: paged([conv()]) } : undefined));
    renderApp("/conversations");
    await screen.findByText("Do you ship abroad?");
    await userEvent.type(screen.getByLabelText("Search"), "refund");
    await waitFor(() => expect(calls.some((c) => c.url.includes("search=refund"))).toBe(true));
    expect(calls.filter((c) => c.url.includes("search=")).every((c) => c.url.includes("search=refund"))).toBe(true);
  });

  it("tells an empty list from an empty search", async () => {
    signedIn();
    mockFetch(me(), agentsH, (c) => (c.url.includes("conversations/") ? { body: paged([]) } : undefined));
    const first = renderApp("/conversations");
    expect(await screen.findByText("No conversations yet")).toBeInTheDocument();
    first.unmount();
    renderApp("/conversations?outcome=handoff");
    expect(await screen.findByText("No conversations match")).toBeInTheDocument();
  });

  it("shows the transcript with sources and saves only what changed", async () => {
    signedIn();
    const { calls } = mockFetch(me(), (c) => (c.method === "PATCH" ? { body: detail({ summary: "Asked about shipping", outcome: "resolved" }) } : undefined), (c) => (c.url.endsWith("conversations/c1/") ? { body: detail() } : undefined));
    renderApp("/conversations/c1");
    const log = await screen.findByRole("list", { name: "Transcript" });
    expect(within(log).getByText(/Yes, worldwide/)).toBeInTheDocument();
    expect(screen.getByText("sam@x.com")).toBeInTheDocument();
    const save = screen.getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Summary"), "Asked about shipping");
    await userEvent.click(save);
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH")).toBe(true));
    expect(calls.find((c) => c.method === "PATCH")!.body).toEqual({ summary: "Asked about shipping" });
  });

  it("sends only the outcome when only the outcome was corrected", async () => {
    signedIn();
    const { calls } = mockFetch(me(), (c) => (c.method === "PATCH" ? { body: detail({ outcome: "handoff" }) } : undefined), (c) => (c.url.endsWith("conversations/c1/") ? { body: detail() } : undefined));
    renderApp("/conversations/c1");
    await userEvent.selectOptions(await screen.findByLabelText("Outcome"), "handoff");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH")).toBe(true));
    expect(calls.find((c) => c.method === "PATCH")!.body).toEqual({ outcome: "handoff" });
  });

  it("only lets people delete their own test conversations", async () => {
    signedIn();
    const { calls } = mockFetch(me(), (c) => (c.method === "DELETE" ? { status: 204 } : undefined), (c) => (c.url.endsWith("conversations/c1/") ? { body: detail({ channel: "playground" }) } : undefined), (c) => (c.url.includes("conversations/") ? { body: paged([]) } : undefined), agentsH);
    const first = renderApp("/conversations/c1");
    await userEvent.click(await screen.findByRole("button", { name: "Delete test" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE")).toBe(true));
    first.unmount();
    mockFetch(me(), (c) => (c.url.endsWith("conversations/c1/") ? { body: detail({ channel: "widget" }) } : undefined));
    renderApp("/conversations/c1");
    await screen.findByRole("list", { name: "Transcript" });
    expect(screen.queryByRole("button", { name: "Delete test" })).toBeNull();
  });

  it("is read-only for viewers", async () => {
    signedIn();
    mockFetch(me("viewer"), (c) => (c.url.endsWith("conversations/c1/") ? { body: detail() } : undefined));
    renderApp("/conversations/c1");
    await screen.findByRole("list", { name: "Transcript" });
    expect(screen.getByLabelText("Summary")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
  });
});

describe("leads", () => {
  it("lists leads and filters by conversation from the link", async () => {
    signedIn();
    const { calls } = mockFetch(me(), agentsH, (c) => (c.url.includes("leads/") ? { body: paged([lead()]) } : undefined));
    renderApp("/leads?conversation=c1");
    expect(await screen.findByText("Sam Buyer")).toBeInTheDocument();
    expect(calls.some((c) => c.url.includes("conversation=c1"))).toBe(true);
    expect(screen.getByText(/Showing contacts from one conversation/)).toBeInTheDocument();
  });

  it("adds a contact, showing the server's message when nothing identifies the person", async () => {
    signedIn();
    let first = true;
    const { calls } = mockFetch(me(), agentsH, (c) => {
      if (c.method === "POST" && c.url.endsWith("leads/")) { if (first) { first = false; return { status: 400, body: { non_field_errors: ["Give at least a name, an email or a phone number."] } }; } return { status: 201, body: lead() }; }
      return c.url.includes("leads/") ? { body: paged([]) } : undefined;
    });
    renderApp("/leads");
    await userEvent.click(await screen.findByRole("button", { name: "Add a contact" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Add" }));
    expect(await screen.findByText(/Give at least a name/)).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Name"), "Sam");
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Add" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(calls.filter((c) => c.method === "POST").at(-1)!.body).toMatchObject({ agent: "a1", name: "Sam" });
  });

  it("edits without resending the agent, and deletes only after confirming", async () => {
    signedIn();
    const { calls } = mockFetch(me(), agentsH, (c) => (c.method === "PATCH" ? { body: lead() } : c.method === "DELETE" ? { status: 204 } : undefined), (c) => (c.url.includes("leads/") ? { body: paged([lead()]) } : undefined));
    renderApp("/leads");
    await userEvent.click(await screen.findByRole("button", { name: "Edit Sam Buyer" }));
    await userEvent.clear(screen.getByLabelText("Company"));
    await userEvent.type(screen.getByLabelText("Company"), "Globex");
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH")).toBe(true));
    expect(calls.find((c) => c.method === "PATCH")!.body).not.toHaveProperty("agent");
    expect((calls.find((c) => c.method === "PATCH")!.body as { company: string }).company).toBe("Globex");
    await userEvent.click(await screen.findByRole("button", { name: "Delete Sam Buyer" }));
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE")).toBe(true));
  });

  describe("export", () => {
    beforeEach(() => { URL.createObjectURL = vi.fn(() => "blob:x"); URL.revokeObjectURL = vi.fn(); });
    it("downloads the filtered list as a file and warns when it was cut", async () => {
      signedIn();
      const { calls } = mockFetch(me(), agentsH, (c) => (c.url.includes("leads/export/") ? { body: undefined, headers: { "Content-Disposition": 'attachment; filename="leads-2026-10-23.csv"', "X-Truncated": "true" } } : undefined), (c) => (c.url.includes("leads/") ? { body: paged([lead()]) } : undefined));
      renderApp("/leads?source=voice");
      await userEvent.click(await screen.findByRole("button", { name: "Download CSV" }));
      expect(await screen.findByText(/newest 10,000/)).toBeInTheDocument();
      const exp = calls.find((c) => c.url.includes("leads/export/"))!;
      expect(exp.url).toContain("source=voice");
      expect(exp.url).not.toContain("page=");
      expect(URL.createObjectURL).toHaveBeenCalled();
    });
  });

  it("keeps the table's hidden column title inside its scroll box (it widened the whole page on phones)", async () => {
    signedIn();
    mockFetch(me(), agentsH, (c) => (c.url.includes("leads/") ? { body: paged([lead()]) } : undefined));
    renderApp("/leads");
    const hidden = await screen.findByText("Actions");
    const box = hidden.closest(".overflow-x-auto")!;
    expect(box).toHaveClass("relative"); // sr-only text is absolutely positioned, so only a positioned box can clip it
  });

  it("gives viewers no buttons that change or download data", async () => {
    signedIn();
    mockFetch(me("viewer"), agentsH, (c) => (c.url.includes("leads/") ? { body: paged([lead()]) } : undefined));
    renderApp("/leads");
    await screen.findByText("Sam Buyer");
    for (const n of ["Download CSV", "Add a contact", "Edit Sam Buyer", "Delete Sam Buyer"]) expect(screen.queryByRole("button", { name: n })).toBeNull();
  });
});

describe("analytics", () => {
  const totals = { conversations: 30, messages_from_visitors: 90, average_messages_per_conversation: 3, average_duration_seconds: 60, unique_users: 20, calls: 0, total_call_seconds: 0, average_call_seconds: null, leads: 6, conversion_events: 6, lead_conversion_rate: 0.2, handoffs: 3, handoff_rate: 0.1, resolution_rate: 0.8, rated_conversations: 4, average_rating: 4.5, answered_questions: 50, unanswered_questions: 5, unanswered_rate: 0.1, tokens_used: 999, average_response_ms: 1500 };
  const api = (extra: H[] = []): H[] => [me(), agentsH, ...extra,
    (c) => (c.url.includes("analytics/overview/") ? { body: { period: { from: "2026-10-17", to: "2026-10-23", days: 7 }, totals, previous: { conversations: 20, leads: 6, handoffs: 5, average_rating: 4 }, outcomes: { resolved: 20, handoff: 3 }, channels: { widget: 28, playground: 2 }, ratings: { "5": 3, "4": 1 } } } : undefined),
    (c) => (c.url.includes("analytics/timeseries/") ? { body: { days: [{ date: "2026-10-22", conversations: 3, calls: 0, messages: 9, leads: 1, handoffs: 0 }, { date: "2026-10-23", conversations: 7, calls: 0, messages: 20, leads: 2, handoffs: 1 }] } } : undefined),
    (c) => (c.url.includes("analytics/questions/") ? { body: { results: c.url.includes("unanswered") ? [{ question: "Do you sell gift cards?", count: 4, last_asked: "2026-10-23T10:00:00Z", agents: ["Helper"] }] : [{ question: "What are your hours?", count: 9, last_asked: "2026-10-23T10:00:00Z", agents: ["Helper"] }] } } : undefined),
    (c) => (c.url.includes("analytics/agents/") ? { body: { agents: [{ agent: "a1", agent_name: "Helper", conversations: 30, handoffs: 3, resolution_rate: 0.8, average_rating: 4.5, rated_conversations: 4, leads: 6, unanswered_rate: 0.1 }] } } : undefined)];

  it("shows the numbers with how they changed", async () => {
    signedIn();
    mockFetch(...api());
    renderApp("/analytics");
    expect(await screen.findByText("4.5 / 5")).toBeInTheDocument();
    expect(screen.getByText(/up 10 \(\+50%\) vs previous period/)).toBeInTheDocument(); // conversations 20 -> 30
    const handoff = screen.getByText("Handed to a person", { selector: "div" }).parentElement!;
    expect(within(handoff).getByText(/down 2/)).toHaveClass("text-green-700"); // fewer hand-overs is good
    expect(await screen.findByText("What are your hours?")).toBeInTheDocument();
    expect(screen.getByText("Helper", { selector: "td" })).toBeInTheDocument();
  });

  it("asks again when the period, agent or question list changes", async () => {
    signedIn();
    const { calls } = mockFetch(...api());
    renderApp("/analytics");
    await screen.findByText("4.5 / 5");
    await userEvent.click(screen.getByRole("button", { name: "30 days" }));
    await waitFor(() => expect(calls.some((c) => c.url.includes("overview") && c.url.includes("range=30d"))).toBe(true));
    await userEvent.selectOptions(screen.getByLabelText("Agent"), "a2");
    await waitFor(() => expect(calls.some((c) => c.url.includes("timeseries") && c.url.includes("agent=a2"))).toBe(true));
    await userEvent.click(screen.getByRole("tab", { name: "Could not answer" }));
    expect(await screen.findByText("Do you sell gift cards?")).toBeInTheDocument();
    expect(calls.some((c) => c.url.includes("kind=unanswered"))).toBe(true);
  });

  it("waits for a first day before loading a custom period", async () => {
    signedIn();
    const { calls } = mockFetch(...api());
    renderApp("/analytics");
    await screen.findByText("4.5 / 5");
    const before = calls.length;
    await userEvent.click(screen.getByRole("button", { name: "Custom" }));
    expect(screen.getByText(/Choose the first day/)).toBeInTheDocument();
    expect(calls.length).toBe(before);
    fireEvent.change(screen.getByLabelText("From"), { target: { value: "2026-10-01" } });
    await waitFor(() => expect(calls.some((c) => c.url.includes("date_from=2026-10-01"))).toBe(true));
  });

  it("shows the chart's values on hover and as a table", async () => {
    signedIn();
    mockFetch(...api());
    renderApp("/analytics");
    const area = await screen.findByTestId("chart-area");
    vi.spyOn(area, "getBoundingClientRect").mockReturnValue({ left: 0, top: 0, width: 672, height: 200, right: 672, bottom: 200, x: 0, y: 0, toJSON() {} });
    fireEvent.mouseMove(area, { clientX: 600 });
    const tip = await screen.findByRole("tooltip");
    expect(tip).toHaveTextContent("2026-10-23");
    expect(tip).toHaveTextContent("Conversations: 7");
    fireEvent.mouseLeave(area);
    await userEvent.click(screen.getByRole("button", { name: "Show table" }));
    expect(screen.getByRole("cell", { name: "2026-10-22" })).toBeInTheDocument();
  });
});
