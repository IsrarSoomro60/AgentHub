import { useEffect, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError, api } from "../api/client";
import type { ApiKeyRow, Member, Organization, Paged, PlanReport, Role } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { ConfirmDialog, Modal } from "../components/Modal";
import { Alert, Badge, Button, Card, Checkbox, ErrorNote, Field, PageHeader, Spinner, Tabs } from "../components/ui";
import { label, when } from "../lib/format";
import { can } from "../lib/roles";
import { useToast } from "../lib/toast";
import { useResource } from "../lib/useResource";

type TabId = "organization" | "team" | "keys" | "plan" | "danger";
const SCOPES: [string, string][] = [["chat", "Chat with agents"], ["agents:read", "Read agents"], ["conversations:read", "Read conversations"], ["conversations:write", "Edit conversations"], ["leads:read", "Read leads"], ["leads:write", "Edit leads"], ["analytics:read", "Read analytics"]];
const ROLES: Role[] = ["viewer", "member", "admin", "owner"];
const ROLE_HELP: Record<string, string> = { viewer: "Can look, cannot change", member: "Can work with agents, knowledge and leads", admin: "Can also manage the team, keys and deletions", owner: "Everything, including the organization itself" };

function OrganizationTab({ org, editable }: { org: Organization; editable: boolean }) {
  const { reload } = useAuth();
  const toast = useToast();
  const initial = { name: org.name, business_name: org.business_name, industry: org.industry, website_url: org.website_url, retention: String(org.config?.retention_days ?? "") };
  const [f, setF] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => setF({ name: org.name, business_name: org.business_name, industry: org.industry, website_url: org.website_url, retention: String(org.config?.retention_days ?? "") }), [org]);
  const fields = error instanceof ApiError ? error.fields : {};
  const up = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  async function submit(e: FormEvent) {
    e.preventDefault(); setBusy(true); setError(null);
    const config = { ...org.config } as Record<string, unknown>;
    if (f.retention.trim() === "") delete config.retention_days; else config.retention_days = Number(f.retention);
    try {
      await api("organization/", { method: "PATCH", body: { name: f.name.trim(), business_name: f.business_name.trim(), industry: f.industry.trim(), website_url: f.website_url.trim(), config } });
      await reload(); toast("success", "Saved.");
    } catch (err) { setError(err); } finally { setBusy(false); }
  }
  return (
    <form onSubmit={submit} noValidate>
      <Card title="Organization">
        {!Object.keys(fields).length && <ErrorNote error={error} />}
        <fieldset disabled={!editable} className="space-y-4">
          <Field label="Name" value={f.name} onChange={up("name")} error={fields.name?.[0]} />
          <Field label="Business name" value={f.business_name} onChange={up("business_name")} error={fields.business_name?.[0]} />
          <Field label="Industry" value={f.industry} onChange={up("industry")} error={fields.industry?.[0]} />
          <Field label="Website" value={f.website_url} onChange={up("website_url")} error={fields.website_url?.[0]} />
          <Field label="Keep conversations for (days)" type="number" min={7} max={3650} value={f.retention} onChange={up("retention")} error={fields.config?.[0] ?? fields.retention_days?.[0]}
            hint="Older conversations, messages and contact details are deleted automatically. Leave empty to keep everything." />
        </fieldset>
        {editable ? <Button type="submit" loading={busy}>Save changes</Button> : <p className="text-sm text-slate-500">Only admins can change these.</p>}
      </Card>
    </form>
  );
}

function TeamTab({ role, myId }: { role: Role | undefined; myId: string | undefined }) {
  const toast = useToast();
  const res = useResource<Paged<Member>>("organization/members/");
  const admin = can(role, "admin");
  const [removing, setRemoving] = useState<Member | null>(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState<unknown>(null);
  async function change(m: Member, next: string) {
    setBusy(m.id); setError(null);
    try { await api(`organization/members/${m.id}/`, { method: "PATCH", body: { role: next } }); toast("success", "Role changed."); await res.reload(); }
    catch (e) { setError(e); await res.reload(); } finally { setBusy(""); }
  }
  async function remove() {
    if (!removing) return;
    setBusy(removing.id); setError(null);
    try { await api(`organization/members/${removing.id}/`, { method: "DELETE" }); setRemoving(null); toast("success", "Removed from the team."); await res.reload(); }
    catch (e) { setError(e); } finally { setBusy(""); }
  }
  if (res.loading && !res.data) return <Spinner />;
  return (
    <Card title="Team">
      {res.error != null && <ErrorNote error={res.error} />}
      {error != null && !removing && <ErrorNote error={error} />}
      <div className="overflow-x-auto"><table className="w-full min-w-[30rem] text-left text-sm">
        <thead className="text-xs uppercase tracking-wide text-slate-400"><tr><th className="py-2 pr-3">Person</th><th className="pr-3">Role</th><th className="pr-3">Joined</th><th><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>{(res.data?.results ?? []).map((m) => (
          <tr key={m.id} className="border-t border-slate-100">
            <td className="py-2 pr-3"><div className="font-medium">{m.user.full_name || m.user.email}{m.user.id === myId && <span className="ml-2"><Badge>You</Badge></span>}</div><div className="text-xs text-slate-500">{m.user.email}</div></td>
            <td className="pr-3">{admin ? <select aria-label={`Role of ${m.user.email}`} className="input w-32 py-1" value={m.role} disabled={busy === m.id} onChange={(e) => void change(m, e.target.value)} title={ROLE_HELP[m.role]}>{ROLES.map((r) => <option key={r} value={r}>{label(r)}</option>)}</select> : <Badge>{label(m.role)}</Badge>}</td>
            <td className="whitespace-nowrap pr-3">{when(m.created_at)}</td>
            <td className="text-right">{admin && <button className="text-red-600 hover:underline" aria-label={`Remove ${m.user.email}`} onClick={() => { setError(null); setRemoving(m); }}>Remove</button>}</td>
          </tr>))}</tbody>
      </table></div>
      <p className="text-xs text-slate-500">New people join by registering and being added by support. Inviting people from here is not available yet.</p>
      <dl className="grid gap-1 text-xs text-slate-500 sm:grid-cols-2">{ROLES.map((r) => <div key={r}><dt className="inline font-medium text-slate-600">{label(r)}: </dt><dd className="inline">{ROLE_HELP[r]}</dd></div>)}</dl>
      {removing && <ConfirmDialog title="Remove from the team?" confirmLabel="Remove" busy={busy === removing.id} error={error != null ? <ErrorNote error={error} /> : null} onConfirm={remove} onClose={() => setRemoving(null)} message={<p>{removing.user.email} loses access to this organization at once. Their account is kept.</p>} />}
    </Card>
  );
}

function KeysTab() {
  const toast = useToast();
  const res = useResource<Paged<ApiKeyRow>>("organization/api-keys/");
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [scopes, setScopes] = useState<string[]>(["chat"]);
  const [created, setCreated] = useState<string | null>(null);
  const [revoking, setRevoking] = useState<ApiKeyRow | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const fields = error instanceof ApiError ? error.fields : {};
  async function create(e: FormEvent) {
    e.preventDefault(); setBusy(true); setError(null);
    try {
      const r = await api<ApiKeyRow & { key: string }>("organization/api-keys/", { method: "POST", body: { name: name.trim(), scopes } });
      setCreating(false); setName(""); setScopes(["chat"]); setCreated(r.key); await res.reload();
    } catch (err) { setError(err); } finally { setBusy(false); }
  }
  async function revoke() {
    if (!revoking) return;
    setBusy(true); setError(null);
    try { await api(`organization/api-keys/${revoking.id}/`, { method: "DELETE" }); setRevoking(null); toast("success", "Key revoked."); await res.reload(); }
    catch (e) { setError(e); } finally { setBusy(false); }
  }
  async function copy(text: string) { try { await navigator.clipboard.writeText(text); toast("success", "Copied."); } catch { toast("error", "Your browser blocked copying. Select the key and copy it by hand."); } }
  const rows = res.data?.results ?? [];
  return (
    <Card title="API keys" actions={<Button onClick={() => { setError(null); setCreating(true); }}>Create a key</Button>}>
      <p className="text-sm text-slate-500">Keys let your own software use the platform. Give each key only what it needs.</p>
      {res.error != null && <ErrorNote error={res.error} />}
      {res.loading && !res.data ? <Spinner /> : rows.length === 0 ? <p className="text-sm text-slate-500">No keys yet.</p> : (
        <div className="overflow-x-auto"><table className="w-full min-w-[32rem] text-left text-sm">
          <thead className="text-xs uppercase tracking-wide text-slate-400"><tr><th className="py-2 pr-3">Name</th><th className="pr-3">Key</th><th className="pr-3">Can</th><th className="pr-3">Last used</th><th><span className="sr-only">Actions</span></th></tr></thead>
          <tbody>{rows.map((k) => <tr key={k.id} className="border-t border-slate-100 align-top">
            <td className="py-2 pr-3 font-medium">{k.name} {k.status === "revoked" && <Badge tone="red">Revoked</Badge>}</td>
            <td className="pr-3 font-mono text-xs">{k.prefix}...</td>
            <td className="pr-3 text-xs text-slate-600">{k.scopes.join(", ")}</td>
            <td className="whitespace-nowrap pr-3">{k.last_used_at ? when(k.last_used_at) : "Never"}</td>
            <td className="text-right">{k.status === "active" && <button className="text-red-600 hover:underline" aria-label={`Revoke ${k.name}`} onClick={() => { setError(null); setRevoking(k); }}>Revoke</button>}</td>
          </tr>)}</tbody>
        </table></div>
      )}
      {creating && (
        <Modal title="Create an API key" onClose={() => setCreating(false)} footer={<><Button variant="secondary" onClick={() => setCreating(false)} disabled={busy}>Cancel</Button><Button type="submit" form="key-form" loading={busy} disabled={!name.trim() || scopes.length === 0}>Create</Button></>}>
          <form id="key-form" onSubmit={create} className="space-y-3">
            {!Object.keys(fields).length && <ErrorNote error={error} />}
            <Field label="Name" value={name} onChange={(e) => setName(e.target.value)} error={fields.name?.[0] ?? fields.detail?.[0]} hint="For example Website backend." />
            <fieldset className="space-y-2"><legend className="mb-1 text-sm font-medium text-slate-700">What it can do</legend>
              {SCOPES.map(([v, l]) => <Checkbox key={v} label={l} checked={scopes.includes(v)} onChange={() => setScopes(scopes.includes(v) ? scopes.filter((x) => x !== v) : [...scopes, v])} />)}
              {fields.scopes && <p className="text-xs text-red-600">{fields.scopes[0]}</p>}
            </fieldset>
          </form>
        </Modal>
      )}
      {created && (
        <Modal title="Your new key" onClose={() => setCreated(null)} footer={<Button onClick={() => setCreated(null)}>I have saved it</Button>}>
          <Alert kind="info">Copy it now. For safety it is shown only once and cannot be shown again.</Alert>
          <pre className="mt-3 overflow-x-auto rounded-lg bg-slate-900 p-3 text-xs text-slate-100" aria-label="New key"><code>{created}</code></pre>
          <div className="mt-3"><Button variant="secondary" onClick={() => void copy(created)}>Copy key</Button></div>
        </Modal>
      )}
      {revoking && <ConfirmDialog title="Revoke this key?" confirmLabel="Revoke" busy={busy} error={error != null ? <ErrorNote error={error} /> : null} onConfirm={revoke} onClose={() => setRevoking(null)} message={<p>Software using “{revoking.name}” stops working at once. This cannot be undone.</p>} />}
    </Card>
  );
}

function PlanTab() {
  const res = useResource<PlanReport>("organization/plan/");
  if (res.loading && !res.data) return <Spinner />;
  if (res.error != null) return <ErrorNote error={res.error} />;
  const p = res.data;
  if (!p) return null;
  return (
    <Card title={p.plan ? `${p.plan.name} plan` : "No plan"}>
      {p.plan && <p className="text-sm text-slate-500">{Number(p.plan.price_monthly) > 0 ? `${p.plan.price_monthly} per month` : "Free"}. Usage since {p.month_start}.</p>}
      {!p.enforced && <Alert kind="info">Limits are shown for your information. They are not blocking anything at the moment.</Alert>}
      <ul className="space-y-4">
        {p.items.map((i) => (
          <li key={i.key}>
            <div className="mb-1 flex justify-between text-sm"><span>{i.label}</span><span className="tabular-nums text-slate-600">{i.used}{i.limit !== null ? ` of ${i.limit}` : " (no limit)"}</span></div>
            {i.limit !== null && <div className="h-2 rounded-full bg-slate-100" role="progressbar" aria-label={i.label} aria-valuenow={Math.round(i.percent ?? 0)} aria-valuemin={0} aria-valuemax={100}><div className={`h-2 rounded-full ${i.status === "reached" ? "bg-red-600" : i.status === "near" ? "bg-amber-500" : "bg-brand-600"}`} style={{ width: `${Math.max(2, i.percent ?? 0)}%` }} /></div>}
            {i.status === "reached" && <p className="mt-1 text-xs text-red-700">Limit reached.</p>}
            {i.status === "near" && <p className="mt-1 text-xs text-amber-700">Close to the limit.</p>}
          </li>
        ))}
      </ul>
      <p className="text-xs text-slate-500">To change your plan, contact the platform team.</p>
    </Card>
  );
}

function DangerTab({ org }: { org: Organization }) {
  const { reload } = useAuth();
  const navigate = useNavigate();
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const fields = error instanceof ApiError ? error.fields : {};
  async function remove(e: FormEvent) {
    e.preventDefault(); setBusy(true); setError(null);
    try {
      await api("organization/", { method: "DELETE", body: { password } });
      toast("success", "Organization deleted.");
      await reload(); navigate("/", { replace: true });
    } catch (err) { setError(err); setBusy(false); }
  }
  return (
    <Card title="Delete this organization">
      <p className="text-sm text-slate-600">This deletes {org.name} for good: its websites, agents, knowledge, conversations, leads, keys and team access. It cannot be undone.</p>
      <Button variant="secondary" onClick={() => { setError(null); setTyped(""); setPassword(""); setOpen(true); }}>Delete organization</Button>
      {open && (
        <Modal title="Delete this organization?" onClose={() => setOpen(false)} footer={<><Button variant="secondary" onClick={() => setOpen(false)} disabled={busy}>Cancel</Button><Button type="submit" form="del-org" loading={busy} disabled={typed !== org.name || !password} className="btn bg-red-600 text-white hover:bg-red-700">Delete for good</Button></>}>
          <form id="del-org" onSubmit={remove} className="space-y-3">
            {!Object.keys(fields).length && <ErrorNote error={error} />}
            <Field label={`Type “${org.name}” to confirm`} value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" />
            <Field label="Your password" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} error={fields.password?.[0]} />
          </form>
        </Modal>
      )}
    </Card>
  );
}

export default function Settings() {
  const { active, user } = useAuth();
  const [tab, setTab] = useState<TabId>("organization");
  if (!active) return null;
  const role = active.role;
  const tabs: { id: TabId; label: string }[] = [{ id: "organization", label: "Organization" }, { id: "team", label: "Team" }, ...(can(role, "admin") ? [{ id: "keys" as const, label: "API keys" }] : []), { id: "plan", label: "Plan and usage" }, ...(role === "owner" ? [{ id: "danger" as const, label: "Delete" }] : [])];
  return (
    <div className="max-w-3xl space-y-4">
      <PageHeader title="Settings" subtitle={`Workspace of ${active.organization.name}.`} />
      <Tabs tabs={tabs} value={tab} onChange={setTab} />
      {tab === "organization" && <OrganizationTab org={active.organization} editable={can(role, "admin")} />}
      {tab === "team" && <TeamTab role={role} myId={user?.id} />}
      {tab === "keys" && can(role, "admin") && <KeysTab />}
      {tab === "plan" && <PlanTab />}
      {tab === "danger" && role === "owner" && <DangerTab org={active.organization} />}
    </div>
  );
}
