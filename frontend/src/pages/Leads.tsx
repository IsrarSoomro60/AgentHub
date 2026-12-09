import { Download, Plus, Search, Users } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ApiError, api, download } from "../api/client";
import type { Agent, Lead, Paged } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { ConfirmDialog, Modal } from "../components/Modal";
import {
  Alert,
  Avatar,
  Badge,
  Button,
  EmptyState,
  ErrorNote,
  Field,
  PageHeader,
  Pagination,
  Select,
  SkeletonTable,
  Textarea,
} from "../components/ui";
import { when } from "../lib/format";
import { can } from "../lib/roles";
import { useToast } from "../lib/toast";
import { useDebounced } from "../lib/useDebounced";
import { useResource } from "../lib/useResource";
import { InboxNavTabs } from "./Conversations";

const SOURCES: [string, string][] = [
  ["chatbot", "Website chat"],
  ["voice", "Voice call"],
  ["playground", "Test chat"],
  ["api", "API"],
  ["manual", "Added by hand"],
];
const BLANK = { agent: "", name: "", email: "", phone: "", company: "", requirements: "" };

function LeadForm({ lead, agents, onDone, onClose }: { lead: Lead | null; agents: Agent[]; onDone: () => void; onClose: () => void }) {
  const [f, setF] = useState(lead ? { ...BLANK, ...lead } : { ...BLANK, agent: agents[0]?.id ?? "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const fields = error instanceof ApiError ? error.fields : {};
  const fe = (k: string) => fields[k]?.[0] ?? (k === "name" ? fields.non_field_errors?.[0] : undefined);
  const up = (k: string) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const body = {
      name: f.name.trim(),
      email: f.email.trim(),
      phone: f.phone.trim(),
      company: f.company.trim(),
      requirements: f.requirements.trim(),
    };
    try {
      if (lead) await api(`leads/${lead.id}/`, { method: "PATCH", body });
      else await api("leads/", { method: "POST", body: { ...body, agent: f.agent } });
      onDone();
    } catch (err) {
      setError(err);
      setBusy(false);
    }
  }

  return (
    <Modal
      title={lead ? "Edit contact" : "Add a contact"}
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button type="submit" form="lead-form" loading={busy} disabled={!lead && !f.agent}>
            {lead ? "Save" : "Add"}
          </Button>
        </>
      }
    >
      <form id="lead-form" onSubmit={submit} className="space-y-3">
        {!Object.keys(fields).length && <ErrorNote error={error} />}
        {!lead && (
          <Select label="Agent" value={f.agent} onChange={up("agent")} error={fe("agent")}>
            {agents.map((a) => (
              <option key={a.id} value={a.id}>
                {a.name}
              </option>
            ))}
          </Select>
        )}
        <Field label="Name" value={f.name} onChange={up("name")} error={fe("name")} />
        <Field label="Email" type="email" value={f.email} onChange={up("email")} error={fe("email")} />
        <Field label="Phone" value={f.phone} onChange={up("phone")} error={fe("phone")} />
        <Field label="Company" value={f.company} onChange={up("company")} error={fe("company")} />
        <Textarea label="What they need" rows={3} value={f.requirements} onChange={up("requirements")} error={fe("requirements")} />
        {!fields.non_field_errors && <p className="text-xs text-ink-secondary">Give at least a name, an email or a phone number.</p>}
      </form>
    </Modal>
  );
}

export default function Leads() {
  const { active } = useAuth();
  const toast = useToast();
  const [params, setParams] = useSearchParams();
  const get = (k: string) => params.get(k) ?? "";
  const set = (k: string, v: string) =>
    setParams(
      (p) => {
        const n = new URLSearchParams(p);
        if (v) n.set(k, v);
        else n.delete(k);
        n.delete("page");
        return n;
      },
      { replace: true },
    );

  const [search, setSearch] = useState(get("search"));
  const q = useDebounced(search.trim());
  const page = Number(get("page") || 1);
  const agents = useResource<Paged<Agent>>("agents/");
  const query = {
    search: q,
    agent: get("agent"),
    source: get("source"),
    has_email: get("has_email"),
    has_phone: get("has_phone"),
    conversation: get("conversation"),
    date_from: get("date_from"),
    date_to: get("date_to"),
    ordering: get("ordering"),
    page,
  };
  const list = useResource<Paged<Lead>>("leads/", query);
  const [editing, setEditing] = useState<Lead | "new" | null>(null);
  const [removing, setRemoving] = useState<Lead | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [note, setNote] = useState("");
  const member = can(active?.role, "member");
  const rows = list.data?.results ?? [];
  const filtered = Object.entries(query).some(([k, v]) => k !== "page" && v);

  async function exportCsv() {
    setBusy(true);
    setError(null);
    setNote("");
    try {
      const { page: _p, ...filters } = query;
      void _p;
      const f = await download("leads/export/", filters);
      const url = URL.createObjectURL(f.blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = f.filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast("success", "Download started.");
      if (f.truncated) setNote("The file holds the newest 10,000 contacts. Narrow the filters to export the rest.");
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    if (!removing) return;
    setBusy(true);
    setError(null);
    try {
      await api(`leads/${removing.id}/`, { method: "DELETE" });
      setRemoving(null);
      toast("success", "Contact deleted.");
      await list.reload();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="Leads"
        subtitle="People who shared their contact details during a chat or voice call."
        actions={
          member && (
            <>
              <Button variant="secondary" onClick={exportCsv} loading={busy && !removing}>
                <Download aria-hidden />
                Download CSV
              </Button>
              <Button onClick={() => setEditing("new")} disabled={(agents.data?.results ?? []).length === 0}>
                <Plus aria-hidden />
                Add a contact
              </Button>
            </>
          )
        }
      />

      <InboxNavTabs active="leads" />

      <div className="grid gap-3 rounded-card border border-border bg-surface p-4 shadow-card sm:grid-cols-2 lg:grid-cols-4">
        <Field
          label="Search"
          value={search}
          onChange={(e) => {
            setSearch(e.target.value);
            setParams(
              (p) => {
                const n = new URLSearchParams(p);
                n.delete("page");
                return n;
              },
              { replace: true },
            );
          }}
          placeholder="Name, email, phone, company"
        />
        <Select label="Agent" value={get("agent")} onChange={(e) => set("agent", e.target.value)}>
          <option value="">All agents</option>
          {(agents.data?.results ?? []).map((a) => (
            <option key={a.id} value={a.id}>
              {a.name}
            </option>
          ))}
        </Select>
        <Select label="Where from" value={get("source")} onChange={(e) => set("source", e.target.value)}>
          <option value="">Anywhere</option>
          {SOURCES.map(([v, l]) => (
            <option key={v} value={v}>
              {l}
            </option>
          ))}
        </Select>
        <Select label="Has an email" value={get("has_email")} onChange={(e) => set("has_email", e.target.value)}>
          <option value="">Either</option>
          <option value="true">Yes</option>
          <option value="false">No</option>
        </Select>
        <Select label="Has a phone" value={get("has_phone")} onChange={(e) => set("has_phone", e.target.value)}>
          <option value="">Either</option>
          <option value="true">Yes</option>
          <option value="false">No</option>
        </Select>
        <Field label="From" type="date" value={get("date_from")} onChange={(e) => set("date_from", e.target.value)} />
        <Field label="To" type="date" value={get("date_to")} onChange={(e) => set("date_to", e.target.value)} />
        <Select label="Sort by" value={get("ordering")} onChange={(e) => set("ordering", e.target.value)}>
          <option value="">Newest first</option>
          <option value="created_at">Oldest first</option>
          <option value="name">Name A to Z</option>
          <option value="-name">Name Z to A</option>
        </Select>
      </div>

      {get("conversation") && (
        <Alert kind="info">
          Showing contacts from one conversation.{" "}
          <button type="button" className="font-medium underline" onClick={() => set("conversation", "")}>
            Show all
          </button>
        </Alert>
      )}
      {filtered && !get("conversation") && (
        <Button
          variant="ghost"
          size="sm"
          onClick={() => {
            setSearch("");
            setParams({}, { replace: true });
          }}
        >
          Clear filters
        </Button>
      )}
      {note && <Alert kind="info">{note}</Alert>}
      {error != null && !removing && <ErrorNote error={error} />}
      {list.error != null && <ErrorNote error={list.error} />}

      {list.loading && !list.data ? (
        <SkeletonTable rows={5} columns={5} />
      ) : rows.length === 0 && !list.error ? (
        filtered ? (
          <EmptyState compact icon={Search} title="No contacts match" text="Try fewer filters." />
        ) : (
          <EmptyState
            icon={Users}
            title="No leads yet"
            text="Turn on contact collection in an agent's Handoff and leads settings. Captured leads will appear here."
          />
        )
      ) : (
        <div className="relative overflow-x-auto rounded-card border border-border bg-surface shadow-card">
          <table className="w-full min-w-[44rem] border-collapse text-left text-sm">
            <thead className="border-b border-border bg-surface-muted/60 text-xs font-semibold text-ink-secondary">
              <tr>
                <th className="px-4 py-3">Contact</th>
                <th className="px-4 py-3">Company</th>
                <th className="px-4 py-3">What they need</th>
                <th className="px-4 py-3">Agent</th>
                <th className="px-4 py-3">Date</th>
                <th className="px-4 py-3">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {rows.map((l) => (
                <tr key={l.id} className="align-top transition-colors hover:bg-surface-muted/50">
                  <td className="px-4 py-3.5">
                    <div className="flex items-center gap-2.5">
                      <Avatar name={l.name || l.email || "?"} size="sm" />
                      <div>
                        <div className="font-medium text-ink">{l.name || "No name"}</div>
                        <div className="text-xs text-ink-secondary">{[l.email, l.phone].filter(Boolean).join(" · ")}</div>
                      </div>
                    </div>
                  </td>
                  <td className="px-4 py-3.5 text-ink">{l.company || "—"}</td>
                  <td className="max-w-xs px-4 py-3.5 text-ink-secondary">
                    <div className="line-clamp-2" title={l.requirements}>
                      {l.requirements || "—"}
                    </div>
                  </td>
                  <td className="px-4 py-3.5">
                    <div className="font-medium text-ink">{l.agent_name}</div>
                    <div className="mt-1">
                      <Badge tone="indigo">{SOURCES.find(([v]) => v === l.source)?.[1] ?? l.source}</Badge>
                    </div>
                  </td>
                  <td className="whitespace-nowrap px-4 py-3.5 text-ink-secondary">
                    {when(l.created_at)}
                    {l.conversation && (
                      <div>
                        <Link className="text-xs font-medium text-primary-text hover:underline" to={`/conversations/${l.conversation}`}>
                          Conversation
                        </Link>
                      </div>
                    )}
                  </td>
                  <td className="space-x-3 whitespace-nowrap px-4 py-3.5 text-right">
                    {member && (
                      <button
                        type="button"
                        className="text-sm font-medium text-primary-text hover:underline"
                        aria-label={`Edit ${l.name || l.email || "contact"}`}
                        onClick={() => setEditing(l)}
                      >
                        Edit
                      </button>
                    )}
                    {member && (
                      <button
                        type="button"
                        className="text-sm font-medium text-danger-text hover:underline"
                        aria-label={`Delete ${l.name || l.email || "contact"}`}
                        onClick={() => {
                          setError(null);
                          setRemoving(l);
                        }}
                      >
                        Delete
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <Pagination
        page={page}
        count={list.data?.count ?? 0}
        onPage={(p) =>
          setParams(
            (s) => {
              const n = new URLSearchParams(s);
              n.set("page", String(p));
              return n;
            },
            { replace: true },
          )
        }
      />

      {editing && (
        <LeadForm
          lead={editing === "new" ? null : editing}
          agents={agents.data?.results ?? []}
          onClose={() => setEditing(null)}
          onDone={() => {
            setEditing(null);
            toast("success", editing === "new" ? "Contact added." : "Contact updated.");
            void list.reload();
          }}
        />
      )}

      {removing && (
        <ConfirmDialog
          title="Delete this contact?"
          busy={busy}
          error={error != null ? <ErrorNote error={error} /> : null}
          onConfirm={remove}
          onClose={() => setRemoving(null)}
          message={
            <p>
              Remove {removing.name || removing.email || "this contact"}? The conversation it came from is kept. This cannot be undone.
            </p>
          }
        />
      )}
    </div>
  );
}
