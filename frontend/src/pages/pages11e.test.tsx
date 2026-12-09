import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { session } from "../api/client";
import { mockFetch, org, payload, renderApp, signedIn, type Call } from "../test/helpers";

type H = (c: Call) => { status?: number; body?: unknown; headers?: Record<string, string> } | undefined;
type Role = "owner" | "admin" | "member" | "viewer";
const me = (role: Role = "owner", admin = false): H => (c) => {
  if (!(c.url.endsWith("/me/") && c.method === "GET")) return undefined;
  const p = payload({ organizations: [org("o1", "Alpha", role)] });
  return { body: { ...p, user: { ...p.user, is_platform_admin: admin } } };
};
const paged = (results: unknown[]) => ({ count: results.length, next: null, previous: null, results });
const user = (over = {}) => ({ id: "u1", email: "a@a.com", full_name: "Ada Lovelace", phone: "", avatar_url: "", timezone: "UTC", email_verified: true, date_joined: "", ...over });
const member = (id: string, email: string, role: Role) => ({ id, role, created_at: "2026-01-01T00:00:00Z", user: user({ id: `u-${id}`, email, full_name: email.split("@")[0] }) });
const dash: H = (c) => (c.url.includes("dashboard/") ? { body: { agents: { total: 1, active: 1, by_status: {}, by_type: {} }, totals: { conversations: 0, calls: 0, leads: 0, handoffs: 0 }, today: { conversations: 0, leads: 0 }, usage: { month_start: "", ai_replies: 0, tokens: 0 }, recent_conversations: [] } } : undefined);
const tab = async (name: string) => userEvent.click(await screen.findByRole("tab", { name }));

describe("settings: organization", () => {
  it("saves, keeping other settings and turning the retention box into a number", async () => {
    signedIn();
    const { calls } = mockFetch(me("admin"), (c) => (c.method === "PATCH" && c.url.endsWith("organization/") ? { body: {} } : undefined));
    renderApp("/settings");
    const days = await screen.findByLabelText(/Keep conversations/);
    await userEvent.type(days, "90");
    await userEvent.clear(screen.getByLabelText("Name"));
    await userEvent.type(screen.getByLabelText("Name"), "Alpha Two");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH")).toBe(true));
    expect(calls.find((c) => c.method === "PATCH")!.body).toMatchObject({ name: "Alpha Two", config: { retention_days: 90 } });
  });

  it("clears the retention setting when the box is emptied, keeping other settings", async () => {
    signedIn();
    const withCfg: H = (c) => {
      if (!(c.url.endsWith("/me/") && c.method === "GET")) return undefined;
      const p = payload({ organizations: [org("o1", "Alpha", "owner")] });
      p.organizations[0].organization.config = { retention_days: 30, keep_me: true };
      return { body: p };
    };
    const { calls } = mockFetch(withCfg, (c) => (c.method === "PATCH" ? { body: {} } : undefined));
    renderApp("/settings");
    const days = await screen.findByLabelText(/Keep conversations/);
    expect(days).toHaveValue(30);
    await userEvent.clear(days);
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH")).toBe(true));
    expect((calls.find((c) => c.method === "PATCH")!.body as { config: object }).config).toEqual({ keep_me: true });
  });

  it("shows the server's message for a bad retention value, and members cannot edit", async () => {
    signedIn();
    mockFetch(me("admin"), (c) => (c.method === "PATCH" ? { status: 400, body: { config: ["Use a whole number of days from 7 to 3650."] } } : undefined));
    const first = renderApp("/settings");
    await userEvent.type(await screen.findByLabelText(/Keep conversations/), "3");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText(/from 7 to 3650/)).toBeInTheDocument();
    first.unmount();
    mockFetch(me("member"));
    renderApp("/settings");
    expect(await screen.findByLabelText("Name")).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
  });
});

describe("settings: team", () => {
  const team = [member("m1", "boss@a.com", "owner"), member("m2", "dev@a.com", "member")];
  const base = (role: Role = "owner", extra: H[] = []) => [me(role), ...extra, (c: Call) => (c.url.includes("organization/members/") && c.method === "GET" ? { body: paged(team) } : undefined)];

  it("changes a role, and shows the server's refusal", async () => {
    signedIn();
    let refuse = false;
    const { calls } = mockFetch(...base("owner", [(c) => (c.method === "PATCH" ? (refuse ? { status: 403, body: { detail: "An organization must keep at least one owner." } } : { body: {} }) : undefined)]));
    renderApp("/settings");
    await tab("Team");
    await userEvent.selectOptions(await screen.findByLabelText("Role of dev@a.com"), "admin");
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH" && c.url.endsWith("members/m2/"))).toBe(true));
    expect(calls.find((c) => c.method === "PATCH")!.body).toEqual({ role: "admin" });
    refuse = true;
    await userEvent.selectOptions(screen.getByLabelText("Role of boss@a.com"), "member");
    expect(await screen.findByRole("alert")).toHaveTextContent("at least one owner");
  });

  it("removes a person only after confirming", async () => {
    signedIn();
    const { calls } = mockFetch(...base("admin", [(c) => (c.method === "DELETE" ? { status: 204 } : undefined)]));
    renderApp("/settings");
    await tab("Team");
    await userEvent.click(await screen.findByRole("button", { name: "Remove dev@a.com" }));
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE" && c.url.endsWith("members/m2/"))).toBe(true));
  });

  it("is look-only for members", async () => {
    signedIn();
    mockFetch(...base("member"));
    renderApp("/settings");
    await tab("Team");
    await screen.findByText("dev@a.com");
    expect(screen.queryByLabelText("Role of dev@a.com")).toBeNull();
    expect(screen.queryByRole("button", { name: /Remove/ })).toBeNull();
  });
});

describe("settings: API keys", () => {
  const key = (over = {}) => ({ id: "k1", name: "Backend", prefix: "sk_abc1234", scopes: ["chat"], status: "active", created_at: "", last_used_at: null, revoked_at: null, ...over });
  beforeEach(() => { Object.defineProperty(navigator, "clipboard", { value: { writeText: vi.fn().mockResolvedValue(undefined) }, configurable: true }); });

  it("hides the tab from members", async () => {
    signedIn();
    mockFetch(me("member"));
    renderApp("/settings");
    await screen.findByLabelText("Name");
    expect(screen.queryByRole("tab", { name: "API keys" })).toBeNull();
  });

  it("creates a key and shows the secret once", async () => {
    signedIn();
    const { calls } = mockFetch(me("admin"), (c) => (c.method === "POST" ? { status: 201, body: { ...key(), key: "sk_SECRET_VALUE" } } : undefined), (c) => (c.url.includes("api-keys/") ? { body: paged([key()]) } : undefined));
    renderApp("/settings");
    await tab("API keys");
    await userEvent.click(await screen.findByRole("button", { name: "Create a key" }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByRole("button", { name: "Create" })).toBeDisabled();
    await userEvent.type(within(dialog).getByLabelText("Name"), "Website backend");
    await userEvent.click(within(dialog).getByLabelText("Read leads"));
    await userEvent.click(within(dialog).getByRole("button", { name: "Create" }));
    expect(await screen.findByLabelText("New key")).toHaveTextContent("sk_SECRET_VALUE");
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({ name: "Website backend", scopes: ["chat", "leads:read"] });
    await userEvent.click(screen.getByRole("button", { name: "I have saved it" }));
    expect(screen.queryByText("sk_SECRET_VALUE")).toBeNull(); // gone for good
    expect(screen.getByText("sk_abc1234...")).toBeInTheDocument();
  });

  it("revokes only after confirming, and revoked keys have no button", async () => {
    signedIn();
    const { calls } = mockFetch(me("owner"), (c) => (c.method === "DELETE" ? { status: 204 } : undefined), (c) => (c.url.includes("api-keys/") ? { body: paged([key(), key({ id: "k2", name: "Old", status: "revoked" })]) } : undefined));
    renderApp("/settings");
    await tab("API keys");
    expect(await screen.findByText("Old")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Revoke Old" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Revoke Backend" }));
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Revoke" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE" && c.url.endsWith("api-keys/k1/"))).toBe(true));
  });
});

describe("settings: plan and usage", () => {
  it("shows usage against the limits and says when nothing is enforced", async () => {
    signedIn();
    mockFetch(me("viewer"), (c) => (c.url.includes("organization/plan/") ? { body: { plan: { code: "free", name: "Free", price_monthly: "0.00" }, enforced: false, month_start: "2026-10-01", items: [
      { key: "agents", label: "Agents", limit: 2, used: 2, remaining: 0, percent: 100, status: "reached" }, { key: "websites", label: "Websites", limit: 5, used: 4, remaining: 1, percent: 80, status: "near" }, { key: "voice_minutes", label: "Voice minutes this month", limit: null, used: 7, remaining: null, percent: null, status: "unlimited" }] } } : undefined));
    renderApp("/settings");
    await tab("Plan and usage");
    expect(await screen.findByText("Free plan")).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Agents" })).toHaveAttribute("aria-valuenow", "100");
    expect(screen.getByText("Limit reached.")).toBeInTheDocument();
    expect(screen.getByText("Close to the limit.")).toBeInTheDocument();
    expect(screen.getByText(/not blocking anything/)).toBeInTheDocument();
    expect(screen.getByText("7 (no limit)")).toBeInTheDocument();
  });
});

describe("settings: delete organization", () => {
  it("is for owners only", async () => {
    signedIn();
    mockFetch(me("admin"));
    renderApp("/settings");
    await screen.findByLabelText("Name");
    expect(screen.queryByRole("tab", { name: "Delete" })).toBeNull();
  });

  it("needs the exact name and the password, then deletes", async () => {
    signedIn();
    let wrong = true;
    const { calls } = mockFetch(me("owner"), dash, (c) => (c.method === "DELETE" && c.url.endsWith("organization/") ? (wrong ? { status: 400, body: { password: ["Password is incorrect."] } } : { status: 204 }) : undefined));
    renderApp("/settings");
    await tab("Delete");
    await userEvent.click(await screen.findByRole("button", { name: "Delete organization" }));
    const dialog = screen.getByRole("dialog");
    const go = within(dialog).getByRole("button", { name: "Delete for good" });
    await userEvent.type(within(dialog).getByLabelText("Your password"), "secret-pass");
    expect(go).toBeDisabled(); // the name is not typed yet
    await userEvent.type(within(dialog).getByLabelText(/Type/), "alpha");
    expect(go).toBeDisabled(); // wrong case
    await userEvent.clear(within(dialog).getByLabelText(/Type/));
    await userEvent.type(within(dialog).getByLabelText(/Type/), "Alpha");
    await userEvent.click(go);
    expect(await within(dialog).findByText("Password is incorrect.")).toBeInTheDocument();
    wrong = false;
    await userEvent.click(go);
    await waitFor(() => expect(calls.filter((c) => c.method === "DELETE")).toHaveLength(2));
    expect(calls.filter((c) => c.method === "DELETE")[1].body).toEqual({ password: "secret-pass" });
  });
});

describe("a person with no organization", () => {
  const none: H = (c) => (c.url.endsWith("/me/") && c.method === "GET" ? { body: payload({ organizations: [] }) } : undefined);

  it("sees a clear page, no broken dashboard calls, and can still reach the account", async () => {
    signedIn();
    const { calls } = mockFetch(none);
    renderApp("/");
    expect(await screen.findByRole("heading", { name: "You are not in an organization" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Websites" })).toBeNull();
    expect(calls.some((c) => c.url.includes("dashboard/"))).toBe(false);
    await userEvent.click(screen.getByRole("link", { name: "Open my account" }));
    expect(await screen.findByRole("button", { name: "Delete my account" })).toBeInTheDocument();
  });
});

describe("account deletion", () => {
  it("asks for the password and signs the person out", async () => {
    signedIn();
    const { calls } = mockFetch(me("owner"), (c) => (c.method === "DELETE" && c.url.endsWith("/me/") ? { status: 204 } : undefined));
    renderApp("/account");
    await userEvent.click(await screen.findByRole("button", { name: "Delete my account" }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByRole("button", { name: "Delete for good" })).toBeDisabled();
    await userEvent.type(within(dialog).getByLabelText("Your password"), "secret-pass");
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete for good" }));
    await waitFor(() => expect(session.tokens()).toBeNull());
    expect(calls.find((c) => c.method === "DELETE")!.body).toEqual({ password: "secret-pass" });
    expect(await screen.findByRole("heading", { name: /Sign in/i })).toBeInTheDocument();
  });

  it("shows the server's reason, for example the only owner of a shared organization", async () => {
    signedIn();
    mockFetch(me("owner"), (c) => (c.method === "DELETE" ? { status: 409, body: { detail: "You are the only owner of Alpha, which has other members. Make someone else an owner first." } } : undefined));
    renderApp("/account");
    await userEvent.click(await screen.findByRole("button", { name: "Delete my account" }));
    await userEvent.type(screen.getByLabelText("Your password"), "x");
    await userEvent.click(screen.getByRole("button", { name: "Delete for good" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("only owner");
    expect(session.tokens()).not.toBeNull();
  });
});

describe("platform admin", () => {
  const overview = { period: { from: "a", to: "b", days: 7 }, users: { total: 10, active: 9, suspended: 1 }, organizations: { total: 4, suspended: 0 }, websites: 5, agents: { total: 6, by_status: { published: 2 } }, conversations: { total: 100, in_period: 30, calls_in_period: 2 }, leads: 8, usage_in_period: { ai_replies: 50, tokens: 9000 }, errors_last_24h: { agent_errors: 2, platform_errors: 1 }, daily: [{ date: "2026-10-27", new_users: 1, new_organizations: 0, conversations: 3 }] };
  const aorg = (over = {}) => ({ id: "g1", name: "Globex", slug: "globex", is_active: true, plan: { code: "free", name: "Free" }, members_count: 2, websites_count: 1, agents_count: 1, conversations_count: 5, created_at: "2026-01-01T00:00:00Z", ...over });
  const aplan = (over = {}) => ({ id: "p1", code: "free", name: "Free", limits: { agents: 2 }, price_monthly: "0.00", is_active: true, organizations_count: 3, created_at: "", ...over });
  const adminBase = (extra: H[] = []): H[] => [me("owner", true), ...extra, (c) => (c.url.includes("platform/overview/") ? { body: overview } : undefined)];

  it("sends ordinary people back to the overview and hides the link", async () => {
    signedIn();
    mockFetch(me("owner", false), dash);
    renderApp("/platform");
    expect(await screen.findByText(/Welcome/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Platform admin" })).toBeNull();
  });

  it("shows platform numbers to admins", async () => {
    signedIn();
    mockFetch(...adminBase());
    renderApp("/platform");
    expect(await screen.findByText("Errors in the last 24 hours")).toBeInTheDocument();
    expect(screen.getByText("2 agents, 1 platform")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Platform admin" })).toBeInTheDocument();
  });

  it("suspends a person after confirming; admins cannot be suspended here", async () => {
    signedIn();
    const row = (id: string, email: string, over = {}) => ({ id, email, full_name: "", is_active: true, is_superuser: false, email_verified: true, date_joined: "", last_login: null, organizations: [], ...over });
    const { calls } = mockFetch(...adminBase([(c) => (c.method === "POST" && c.url.includes("suspend") ? { body: {} } : undefined), (c) => (c.url.includes("platform/users/") ? { body: paged([row("x1", "bob@x.com"), row("x2", "root@x.com", { is_superuser: true }), row("x3", "off@x.com", { is_active: false })]) } : undefined)]));
    renderApp("/platform/users");
    await userEvent.click(await screen.findByRole("button", { name: "Suspend bob@x.com" }));
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Suspend" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url.endsWith("platform/users/x1/suspend/"))).toBe(true));
    expect(screen.queryByRole("button", { name: "Suspend root@x.com" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Allow off@x.com" }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("platform/users/x3/unsuspend/"))).toBe(true));
  });

  it("changes an organization's plan, including to no plan", async () => {
    signedIn();
    const { calls } = mockFetch(...adminBase([
      (c) => (c.method === "PATCH" ? { body: aorg() } : undefined),
      (c) => (c.url.endsWith("platform/organizations/g1/") ? { body: { ...aorg(), members: [{ id: "u", email: "o@g.com", full_name: "Owen", role: "owner", is_active: true }], usage: { plan: null, enforced: false, month_start: "", items: [] } } } : undefined),
      (c) => (c.url.includes("platform/organizations/") ? { body: paged([aorg()]) } : undefined),
      (c) => (c.url.includes("platform/plans/") ? { body: paged([aplan(), aplan({ id: "p2", code: "pro", name: "Pro" })]) } : undefined)]));
    renderApp("/platform/organizations");
    await userEvent.click(await screen.findByRole("button", { name: "Globex" }));
    const plan = await screen.findByLabelText("Plan", { selector: "select" , exact: true }).catch(() => within(screen.getByRole("dialog")).getByLabelText("Plan"));
    await userEvent.selectOptions(within(screen.getByRole("dialog")).getByLabelText("Plan"), "pro");
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH")).toBe(true));
    expect(calls.find((c) => c.method === "PATCH")!.body).toEqual({ plan: "pro" });
    await userEvent.selectOptions(within(screen.getByRole("dialog")).getByLabelText("Plan"), "");
    await waitFor(() => expect(calls.filter((c) => c.method === "PATCH")).toHaveLength(2));
    expect(calls.filter((c) => c.method === "PATCH")[1].body).toEqual({ plan: null });
    void plan;
  });

  it("creates a plan sending only the limits that were filled in", async () => {
    signedIn();
    const { calls } = mockFetch(...adminBase([(c) => (c.method === "POST" ? { status: 201, body: aplan() } : undefined), (c) => (c.url.includes("platform/plans/") ? { body: paged([aplan()]) } : undefined)]));
    renderApp("/platform/plans");
    await userEvent.click(await screen.findByRole("button", { name: "New plan" }));
    const d = screen.getByRole("dialog");
    await userEvent.type(within(d).getByLabelText("Code"), "team");
    await userEvent.type(within(d).getByLabelText("Name"), "Team");
    await userEvent.type(within(d).getByLabelText("Agents"), "10");
    await userEvent.click(within(d).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST")).toBe(true));
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({ code: "team", name: "Team", price_monthly: "0", is_active: true, limits: { agents: 10 } });
  });

  it("does not let the code change on edit, and explains a refused delete", async () => {
    signedIn();
    const { calls } = mockFetch(...adminBase([(c) => (c.method === "PATCH" ? { body: aplan() } : undefined), (c) => (c.method === "DELETE" ? { status: 409, body: { detail: "Organizations are on this plan. Move them to another plan, or deactivate the plan instead." } } : undefined), (c) => (c.url.includes("platform/plans/") ? { body: paged([aplan()]) } : undefined)]));
    renderApp("/platform/plans");
    await userEvent.click(await screen.findByRole("button", { name: "Edit Free" }));
    expect(within(screen.getByRole("dialog")).queryByLabelText("Code")).toBeNull();
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH")).toBe(true));
    expect(calls.find((c) => c.method === "PATCH")!.body).not.toHaveProperty("code"); // a plan's code never changes
    await userEvent.click(await screen.findByRole("button", { name: "Delete Free" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete" }));
    expect(await screen.findByText(/Organizations are on this plan/)).toBeInTheDocument();
  });

  it("lists what is going wrong, or says nothing is", async () => {
    signedIn();
    mockFetch(...adminBase([(c) => (c.url.includes("platform/errors/") ? { body: { total: 3, results: [{ kind: "agent", name: "llm_error", count: 3, organizations: 2, last_seen: "2026-10-27T10:00:00Z", example: "Provider timed out" }] } } : undefined)]));
    renderApp("/platform/logs");
    expect(await screen.findByText("Provider timed out")).toBeInTheDocument();
    expect(screen.getByText(/3x in 2 organizations/)).toBeInTheDocument();
  });
});
