import { useState, type FormEvent } from "react";
import { Navigate, NavLink, Route, Routes } from "react-router-dom";
import { ApiError, api } from "../api/client";
import type { AdminOrg, AdminOverview, AdminPlan, AdminUser, ErrorKind, Paged, PlatformLogRow, UsageRow } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { StatTile, TimeChart } from "../components/charts";
import { ConfirmDialog, Modal } from "../components/Modal";
import { Alert, Badge, Button, Card, Checkbox, EmptyState, ErrorNote, Field, PageHeader, Pagination, Select, Spinner, Tabs } from "../components/ui";
import { label, num, when } from "../lib/format";
import { useToast } from "../lib/toast";
import { useDebounced } from "../lib/useDebounced";
import { useResource } from "../lib/useResource";

const LINKS: [string, string, boolean][] = [["/platform", "Overview", true], ["/platform/users", "Users", false], ["/platform/organizations", "Organizations", false], ["/platform/plans", "Plans", false], ["/platform/usage", "Usage", false], ["/platform/logs", "Problems and logs", false]];
const RANGES: [string, string][] = [["today", "Today"], ["7d", "Last 7 days"], ["30d", "Last 30 days"], ["90d", "Last 90 days"]];
const LIMIT_KEYS: [string, string][] = [["agents", "Agents"], ["websites", "Websites"], ["messages_per_month", "Messages per month"], ["voice_minutes", "Voice minutes per month"]];
const levelTone = (l: string) => (l === "error" ? "red" : l === "warning" ? "amber" : "slate") as "red" | "amber" | "slate";

function RangeSelect({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return <Select label="Period" value={value} onChange={(e) => onChange(e.target.value)}>{RANGES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select>;
}

function Overview() {
  const [range, setRange] = useState("7d");
  const res = useResource<AdminOverview>("platform/overview/", { range });
  const o = res.data;
  return (
    <div className="space-y-6">
      <div className="max-w-xs"><RangeSelect value={range} onChange={setRange} /></div>
      {res.error != null && <ErrorNote error={res.error} />}
      {res.loading && !o && <Spinner />}
      {o && (
        <div className="space-y-6">
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <StatTile label="People" value={num(o.users.total)} hint={`${o.users.suspended} suspended`} />
            <StatTile label="Organizations" value={num(o.organizations.total)} hint={`${o.organizations.suspended} suspended`} />
            <StatTile label="Agents" value={num(o.agents.total)} hint={`${o.agents.by_status.published ?? 0} live`} />
            <StatTile label="Websites" value={num(o.websites)} />
            <StatTile label="Conversations in the period" value={num(o.conversations.in_period)} hint={`${num(o.conversations.total)} in total, ${o.conversations.calls_in_period} calls`} />
            <StatTile label="AI replies in the period" value={num(o.usage_in_period.ai_replies)} hint={`${num(o.usage_in_period.tokens)} tokens`} />
            <StatTile label="Leads" value={num(o.leads)} />
            <StatTile label="Errors in the last 24 hours" value={num(o.errors_last_24h.agent_errors + o.errors_last_24h.platform_errors)} hint={`${o.errors_last_24h.agent_errors} agents, ${o.errors_last_24h.platform_errors} platform`} />
          </div>
          <Card><TimeChart title="Per day" data={o.daily} series={[{ key: "new_users", name: "New people" }, { key: "new_organizations", name: "New organizations" }, { key: "conversations", name: "Conversations" }]} /></Card>
        </div>
      )}
    </div>
  );
}

function Users() {
  const toast = useToast();
  const [search, setSearch] = useState("");
  const q = useDebounced(search.trim());
  const [active, setActive] = useState("");
  const [page, setPage] = useState(1);
  const res = useResource<Paged<AdminUser>>("platform/users/", { search: q, is_active: active, page });
  const [target, setTarget] = useState<AdminUser | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  async function act(u: AdminUser, action: "suspend" | "unsuspend") {
    setBusy(true); setError(null);
    try { await api(`platform/users/${u.id}/${action}/`, { method: "POST" }); setTarget(null); toast("success", action === "suspend" ? "Suspended." : "Allowed to sign in again."); await res.reload(); }
    catch (e) { setError(e); } finally { setBusy(false); }
  }
  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Field label="Search" value={search} onChange={(e) => { setSearch(e.target.value); setPage(1); }} placeholder="Email or name" />
        <Select label="Status" value={active} onChange={(e) => { setActive(e.target.value); setPage(1); }}><option value="">Everyone</option><option value="true">Active</option><option value="false">Suspended</option></Select>
      </div>
      {res.error != null && <ErrorNote error={res.error} />}
      {res.loading && !res.data ? <Spinner /> : (res.data?.results ?? []).length === 0 ? <EmptyState title="No people match" /> : (
        <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white shadow-sm"><table className="relative w-full min-w-[40rem] text-left text-sm">
          <thead className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-400"><tr><th className="p-3">Person</th><th className="p-3">Joined</th><th className="p-3">Last sign-in</th><th className="p-3">Status</th><th className="p-3"><span className="sr-only">Actions</span></th></tr></thead>
          <tbody>{(res.data?.results ?? []).map((u) => (
            <tr key={u.id} className="border-b border-slate-100 last:border-0">
              <td className="p-3"><div className="font-medium">{u.full_name || u.email}</div><div className="text-xs text-slate-500">{u.email}{!u.email_verified && " (not verified)"}</div></td>
              <td className="whitespace-nowrap p-3">{when(u.date_joined)}</td><td className="whitespace-nowrap p-3">{u.last_login ? when(u.last_login) : "Never"}</td>
              <td className="space-x-1 p-3">{u.is_active ? <Badge tone="green">Active</Badge> : <Badge tone="red">Suspended</Badge>}{u.is_superuser && <Badge tone="blue">Platform admin</Badge>}</td>
              <td className="p-3 text-right">{u.is_active ? !u.is_superuser && <button className="text-red-600 hover:underline" aria-label={`Suspend ${u.email}`} onClick={() => { setError(null); setTarget(u); }}>Suspend</button> : <button className="text-brand-600 hover:underline" aria-label={`Allow ${u.email}`} onClick={() => void act(u, "unsuspend")}>Allow again</button>}</td>
            </tr>))}</tbody></table></div>
      )}
      <Pagination page={page} count={res.data?.count ?? 0} onPage={setPage} />
      {target && <ConfirmDialog title="Suspend this person?" confirmLabel="Suspend" busy={busy} error={error != null ? <ErrorNote error={error} /> : null} onConfirm={() => void act(target, "suspend")} onClose={() => setTarget(null)} message={<p>{target.email} is signed out now and cannot sign in until you allow it again.</p>} />}
    </div>
  );
}

function OrgDetail({ id, onClose, onChanged }: { id: string; onClose: () => void; onChanged: () => void }) {
  const toast = useToast();
  const org = useResource<AdminOrg>(`platform/organizations/${id}/`);
  const plans = useResource<Paged<AdminPlan>>("platform/plans/");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const o = org.data;
  async function run(fn: () => Promise<AdminOrg>, done: string) {
    setBusy(true); setError(null);
    try { org.setData(await fn()); toast("success", done); onChanged(); } catch (e) { setError(e); } finally { setBusy(false); }
  }
  return (
    <Modal title={o?.name ?? "Organization"} onClose={onClose} footer={<Button onClick={onClose}>Close</Button>}>
      {org.loading && !o && <Spinner />}
      {org.error != null && <ErrorNote error={org.error} />}
      {error != null && <ErrorNote error={error} />}
      {o && (
        <div className="space-y-4 text-sm">
          <div className="flex items-center gap-2">{o.is_active ? <Badge tone="green">Active</Badge> : <Badge tone="red">Suspended</Badge>}<span className="text-slate-500">{o.members_count} people, {o.agents_count} agents, {o.conversations_count} conversations</span></div>
          <Select label="Plan" value={o.plan?.code ?? ""} disabled={busy} onChange={(e) => void run(() => api<AdminOrg>(`platform/organizations/${id}/`, { method: "PATCH", body: { plan: e.target.value || null } }), "Plan changed.")}>
            <option value="">No plan (no limits)</option>{(plans.data?.results ?? []).filter((p) => p.is_active || p.code === o.plan?.code).map((p) => <option key={p.code} value={p.code}>{p.name}</option>)}
          </Select>
          <div><div className="mb-1 font-medium">People</div><ul className="space-y-1">{(o.members ?? []).map((m) => <li key={m.id} className="flex justify-between"><span>{m.full_name || m.email}{!m.is_active && " (suspended)"}</span><Badge>{label(m.role)}</Badge></li>)}</ul></div>
          {o.usage && <div><div className="mb-1 font-medium">Usage this month</div><ul className="space-y-1">{o.usage.items.map((i) => <li key={i.key} className="flex justify-between"><span>{i.label}</span><span className="tabular-nums">{i.used}{i.limit !== null ? ` of ${i.limit}` : ""}</span></li>)}</ul></div>}
          {o.is_active
            ? <Button variant="secondary" loading={busy} onClick={() => void run(() => api<AdminOrg>(`platform/organizations/${id}/suspend/`, { method: "POST" }), "Suspended.")}>Suspend organization</Button>
            : <Button loading={busy} onClick={() => void run(() => api<AdminOrg>(`platform/organizations/${id}/unsuspend/`, { method: "POST" }), "Active again.")}>Reactivate organization</Button>}
        </div>
      )}
    </Modal>
  );
}

function Organizations() {
  const [search, setSearch] = useState("");
  const q = useDebounced(search.trim());
  const [plan, setPlan] = useState("");
  const [active, setActive] = useState("");
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<string | null>(null);
  const plans = useResource<Paged<AdminPlan>>("platform/plans/");
  const res = useResource<Paged<AdminOrg>>("platform/organizations/", { search: q, plan, is_active: active, page });
  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Field label="Search" value={search} onChange={(e) => { setSearch(e.target.value); setPage(1); }} placeholder="Name" />
        <Select label="Plan" value={plan} onChange={(e) => { setPlan(e.target.value); setPage(1); }}><option value="">Any plan</option><option value="none">No plan</option>{(plans.data?.results ?? []).map((p) => <option key={p.code} value={p.code}>{p.name}</option>)}</Select>
        <Select label="Status" value={active} onChange={(e) => { setActive(e.target.value); setPage(1); }}><option value="">Any</option><option value="true">Active</option><option value="false">Suspended</option></Select>
      </div>
      {res.error != null && <ErrorNote error={res.error} />}
      {res.loading && !res.data ? <Spinner /> : (res.data?.results ?? []).length === 0 ? <EmptyState title="No organizations match" /> : (
        <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white shadow-sm"><table className="w-full min-w-[40rem] text-left text-sm">
          <thead className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-400"><tr><th className="p-3">Name</th><th className="p-3">Plan</th><th className="p-3">People</th><th className="p-3">Agents</th><th className="p-3">Conversations</th><th className="p-3">Status</th></tr></thead>
          <tbody>{(res.data?.results ?? []).map((o) => (
            <tr key={o.id} className="border-b border-slate-100 last:border-0">
              <td className="p-3"><button className="font-medium text-brand-700 hover:underline" onClick={() => setOpen(o.id)}>{o.name}</button><div className="text-xs text-slate-400">{when(o.created_at)}</div></td>
              <td className="p-3">{o.plan?.name ?? "None"}</td><td className="p-3 tabular-nums">{o.members_count}</td><td className="p-3 tabular-nums">{o.agents_count}</td><td className="p-3 tabular-nums">{o.conversations_count}</td>
              <td className="p-3">{o.is_active ? <Badge tone="green">Active</Badge> : <Badge tone="red">Suspended</Badge>}</td>
            </tr>))}</tbody></table></div>
      )}
      <Pagination page={page} count={res.data?.count ?? 0} onPage={setPage} />
      {open && <OrgDetail id={open} onClose={() => setOpen(null)} onChanged={() => void res.reload()} />}
    </div>
  );
}

function PlanForm({ plan, onDone, onClose }: { plan: AdminPlan | null; onDone: () => void; onClose: () => void }) {
  const [f, setF] = useState({ code: plan?.code ?? "", name: plan?.name ?? "", price: plan?.price_monthly ?? "0", active: plan?.is_active ?? true });
  const [limits, setLimits] = useState<Record<string, string>>(Object.fromEntries(LIMIT_KEYS.map(([k]) => [k, plan?.limits?.[k] != null ? String(plan.limits[k]) : ""])));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const fields = error instanceof ApiError ? error.fields : {};
  async function submit(e: FormEvent) {
    e.preventDefault(); setBusy(true); setError(null);
    const lim: Record<string, number> = {};
    for (const [k, v] of Object.entries(limits)) if (v.trim() !== "") lim[k] = Number(v); // an empty box means no limit
    const body = { name: f.name.trim(), price_monthly: f.price, is_active: f.active, limits: lim, ...(plan ? {} : { code: f.code.trim() }) };
    try { await api(plan ? `platform/plans/${plan.id}/` : "platform/plans/", { method: plan ? "PATCH" : "POST", body }); onDone(); } catch (err) { setError(err); setBusy(false); }
  }
  return (
    <Modal title={plan ? `Edit ${plan.name}` : "New plan"} onClose={onClose} footer={<><Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button><Button type="submit" form="plan-form" loading={busy}>Save</Button></>}>
      <form id="plan-form" onSubmit={submit} className="space-y-3">
        {!Object.keys(fields).length && <ErrorNote error={error} />}
        {!plan && <Field label="Code" value={f.code} onChange={(e) => setF({ ...f, code: e.target.value })} error={fields.code?.[0]} hint="Short and lowercase, for example pro. It cannot be changed later." />}
        <Field label="Name" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} error={fields.name?.[0]} />
        <Field label="Price per month" type="number" min={0} step="0.01" value={f.price} onChange={(e) => setF({ ...f, price: e.target.value })} error={fields.price_monthly?.[0]} />
        <fieldset className="space-y-3"><legend className="text-sm font-medium text-slate-700">Limits (leave empty for no limit)</legend>
          {LIMIT_KEYS.map(([k, l]) => <Field key={k} label={l} type="number" min={0} value={limits[k]} onChange={(e) => setLimits({ ...limits, [k]: e.target.value })} />)}
          {fields.limits && <p className="text-xs text-red-600">{fields.limits[0]}</p>}
        </fieldset>
        <Checkbox label="Available to choose" checked={f.active} onChange={(e) => setF({ ...f, active: e.target.checked })} />
        {fields.is_active && <p className="text-xs text-red-600">{fields.is_active[0]}</p>}
      </form>
    </Modal>
  );
}

function Plans() {
  const toast = useToast();
  const res = useResource<Paged<AdminPlan>>("platform/plans/");
  const [editing, setEditing] = useState<AdminPlan | "new" | null>(null);
  const [removing, setRemoving] = useState<AdminPlan | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  async function remove() {
    if (!removing) return;
    setBusy(true); setError(null);
    try { await api(`platform/plans/${removing.id}/`, { method: "DELETE" }); setRemoving(null); toast("success", "Plan deleted."); await res.reload(); } catch (e) { setError(e); } finally { setBusy(false); }
  }
  return (
    <div className="space-y-4">
      <div className="flex justify-end"><Button onClick={() => setEditing("new")}>New plan</Button></div>
      {res.error != null && <ErrorNote error={res.error} />}
      {res.loading && !res.data ? <Spinner /> : (
        <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white shadow-sm"><table className="relative w-full min-w-[40rem] text-left text-sm">
          <thead className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-400"><tr><th className="p-3">Plan</th><th className="p-3">Price</th><th className="p-3">Limits</th><th className="p-3">Organizations</th><th className="p-3"><span className="sr-only">Actions</span></th></tr></thead>
          <tbody>{(res.data?.results ?? []).map((p) => (
            <tr key={p.id} className="border-b border-slate-100 align-top last:border-0">
              <td className="p-3"><div className="font-medium">{p.name} {!p.is_active && <Badge>Hidden</Badge>}</div><div className="text-xs text-slate-400">{p.code}</div></td>
              <td className="p-3">{Number(p.price_monthly) > 0 ? p.price_monthly : "Free"}</td>
              <td className="p-3 text-xs text-slate-600">{LIMIT_KEYS.map(([k, l]) => `${l}: ${p.limits?.[k] ?? "no limit"}`).join(" · ")}</td>
              <td className="p-3 tabular-nums">{p.organizations_count}</td>
              <td className="space-x-3 whitespace-nowrap p-3 text-right"><button className="text-brand-600 hover:underline" aria-label={`Edit ${p.name}`} onClick={() => setEditing(p)}>Edit</button><button className="text-red-600 hover:underline" aria-label={`Delete ${p.name}`} onClick={() => { setError(null); setRemoving(p); }}>Delete</button></td>
            </tr>))}</tbody></table></div>
      )}
      {editing && <PlanForm plan={editing === "new" ? null : editing} onClose={() => setEditing(null)} onDone={() => { setEditing(null); toast("success", "Saved."); void res.reload(); }} />}
      {removing && <ConfirmDialog title="Delete this plan?" busy={busy} error={error != null ? <ErrorNote error={error} /> : null} onConfirm={remove} onClose={() => setRemoving(null)} message={<p>{removing.name} is deleted. A plan that organizations use cannot be deleted; hide it instead.</p>} />}
    </div>
  );
}

function Usage() {
  const [range, setRange] = useState("30d");
  const res = useResource<{ organizations_with_activity: number; results: UsageRow[] }>("platform/usage/", { range, limit: 50 });
  return (
    <div className="space-y-4">
      <div className="max-w-xs"><RangeSelect value={range} onChange={setRange} /></div>
      {res.error != null && <ErrorNote error={res.error} />}
      {res.loading && !res.data ? <Spinner /> : (res.data?.results ?? []).length === 0 ? <EmptyState title="No activity in this period" /> : (
        <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white shadow-sm"><table className="w-full min-w-[40rem] text-left text-sm">
          <thead className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-400"><tr><th className="p-3">Organization</th><th className="p-3">Conversations</th><th className="p-3">Calls</th><th className="p-3">Call minutes</th><th className="p-3">AI replies</th><th className="p-3">Tokens</th><th className="p-3">Leads</th></tr></thead>
          <tbody>{(res.data?.results ?? []).map((r) => <tr key={r.organization.id} className="border-b border-slate-100 last:border-0"><td className="p-3 font-medium">{r.organization.name}{!r.organization.is_active && <span className="ml-2"><Badge tone="red">Suspended</Badge></span>}<div className="text-xs font-normal text-slate-400">{r.organization.plan ?? "no plan"}</div></td>
            {[r.conversations, r.calls, r.call_minutes, r.ai_replies, r.tokens, r.leads].map((v, i) => <td key={i} className="p-3 tabular-nums">{num(v)}</td>)}</tr>)}</tbody></table></div>
      )}
    </div>
  );
}

function Logs() {
  const [tab, setTab] = useState<"errors" | "log">("errors");
  const [range, setRange] = useState("7d");
  const [level, setLevel] = useState("");
  const [search, setSearch] = useState("");
  const q = useDebounced(search.trim());
  const [page, setPage] = useState(1);
  const errors = useResource<{ total: number; results: ErrorKind[] }>(tab === "errors" ? "platform/errors/" : null, { range });
  const logs = useResource<Paged<PlatformLogRow>>(tab === "log" ? "platform/logs/" : null, { level, search: q, page });
  return (
    <div className="space-y-4">
      <Tabs tabs={[{ id: "errors", label: "What is going wrong" }, { id: "log", label: "Platform log" }]} value={tab} onChange={setTab} />
      {tab === "errors" && (
        <div className="space-y-4">
          <div className="max-w-xs"><RangeSelect value={range} onChange={setRange} /></div>
          {errors.error != null && <ErrorNote error={errors.error} />}
          {errors.loading && !errors.data ? <Spinner /> : (errors.data?.results ?? []).length === 0 ? <Alert kind="success">No errors in this period.</Alert> : (
            <ul className="space-y-3">{(errors.data?.results ?? []).map((e) => (
              <li key={`${e.kind}:${e.name}`} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                <div className="flex flex-wrap items-center justify-between gap-2"><div className="font-medium">{label(e.name)} <Badge>{e.kind === "agent" ? "Agent" : "Platform"}</Badge></div><div className="text-sm text-slate-500">{e.count}x in {e.organizations} {e.organizations === 1 ? "organization" : "organizations"}, last {when(e.last_seen)}</div></div>
                {e.example && <p className="mt-2 break-words text-xs text-slate-600">{e.example}</p>}
              </li>))}</ul>
          )}
        </div>
      )}
      {tab === "log" && (
        <div className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Field label="Search" value={search} onChange={(e) => { setSearch(e.target.value); setPage(1); }} placeholder="Words in the message" />
            <Select label="Level" value={level} onChange={(e) => { setLevel(e.target.value); setPage(1); }}><option value="">All</option><option value="error">Errors</option><option value="warning">Warnings</option><option value="info">Information</option></Select>
          </div>
          {logs.error != null && <ErrorNote error={logs.error} />}
          {logs.loading && !logs.data ? <Spinner /> : (logs.data?.results ?? []).length === 0 ? <EmptyState title="Nothing logged" /> : (
            <ul className="divide-y divide-slate-100 rounded-xl border border-slate-200 bg-white shadow-sm">{(logs.data?.results ?? []).map((l) => (
              <li key={l.id} className="space-y-1 p-3 text-sm"><div className="flex flex-wrap items-center gap-2"><Badge tone={levelTone(l.level)}>{label(l.level)}</Badge><span className="font-medium">{label(l.source)}</span><span className="text-xs text-slate-400">{when(l.created_at)}{l.organization ? ` · ${l.organization.name}` : ""}</span></div><p className="break-words text-slate-700">{l.message}</p></li>))}</ul>
          )}
          <Pagination page={page} count={logs.data?.count ?? 0} onPage={setPage} />
        </div>
      )}
    </div>
  );
}

export default function Admin() {
  const { user } = useAuth();
  if (!user?.is_platform_admin) return <Navigate to="/" replace />;
  return (
    <div className="space-y-4">
      <PageHeader title="Platform admin" subtitle="Everything across all customers. Changes here are recorded." />
      <nav className="mb-2 flex gap-1 overflow-x-auto border-b border-slate-200" aria-label="Platform admin">
        {LINKS.map(([to, text, end]) => <NavLink key={to} to={to} end={end} className={({ isActive }) => `whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium ${isActive ? "border-brand-600 text-brand-700" : "border-transparent text-slate-500 hover:text-slate-800"}`}>{text}</NavLink>)}
      </nav>
      <Routes>
        <Route index element={<Overview />} />
        <Route path="users" element={<Users />} />
        <Route path="organizations" element={<Organizations />} />
        <Route path="plans" element={<Plans />} />
        <Route path="usage" element={<Usage />} />
        <Route path="logs" element={<Logs />} />
        <Route path="*" element={<Navigate to="/platform" replace />} />
      </Routes>
    </div>
  );
}
