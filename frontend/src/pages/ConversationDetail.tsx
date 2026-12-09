import { ArrowLeft, Star, Trash2, UserCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ApiError, api } from "../api/client";
import type { ConversationDetail as Detail } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { ConfirmDialog } from "../components/Modal";
import {
  Avatar,
  Badge,
  Button,
  Card,
  ErrorNote,
  PageHeader,
  Select,
  Skeleton,
  Textarea,
} from "../components/ui";
import { cn } from "../lib/cn";
import { CHANNEL_LABEL, label, num, seconds, when } from "../lib/format";
import { can } from "../lib/roles";
import { useToast } from "../lib/toast";
import { useResource } from "../lib/useResource";
import { OUTCOMES, outcomeTone } from "./Conversations";

export default function ConversationDetail() {
  const { id } = useParams();
  const { active } = useAuth();
  const toast = useToast();
  const navigate = useNavigate();
  const res = useResource<Detail>(`conversations/${id}/`);
  const c = res.data;
  const [outcome, setOutcome] = useState("");
  const [summary, setSummary] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [deleting, setDeleting] = useState(false);
  useEffect(() => {
    if (c) {
      setOutcome(c.outcome);
      setSummary(c.summary);
    }
  }, [c]);
  const writable = can(active?.role, "member");

  if (res.loading && !c) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-4 w-36" />
        <Skeleton className="h-8 w-72" />
        <div className="grid gap-6 lg:grid-cols-[1fr_20rem]">
          <Skeleton className="h-96 w-full" />
          <Skeleton className="h-96 w-full" />
        </div>
      </div>
    );
  }
  if (res.error != null) {
    return (
      <div className="space-y-4">
        <Link to="/conversations" className="inline-flex items-center gap-1.5 text-sm font-medium text-primary-text hover:underline">
          <ArrowLeft className="size-4" aria-hidden />
          Back to conversations
        </Link>
        <ErrorNote error={res.error} />
      </div>
    );
  }
  if (!c) return null;
  const dirty = outcome !== c.outcome || summary !== c.summary;
  const fields = error instanceof ApiError ? error.fields : {};

  async function save() {
    setBusy(true);
    setError(null);
    try {
      const body: Record<string, string> = {};
      if (outcome !== c!.outcome && outcome) body.outcome = outcome;
      if (summary !== c!.summary) body.summary = summary;
      res.setData(await api<Detail>(`conversations/${id}/`, { method: "PATCH", body }));
      toast("success", "Conversation notes saved.");
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    setBusy(true);
    setError(null);
    try {
      await api(`conversations/${id}/`, { method: "DELETE" });
      toast("success", "Test conversation deleted.");
      navigate("/conversations", { replace: true });
    } catch (e) {
      setError(e);
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <Link to="/conversations" className="inline-flex items-center gap-1.5 text-sm font-medium text-ink-secondary hover:text-ink">
        <ArrowLeft className="size-4" aria-hidden />
        Back to conversations
      </Link>

      <PageHeader
        title={`${CHANNEL_LABEL[c.channel]} with ${c.agent_name}`}
        subtitle={`Started ${when(c.started_at)}`}
        actions={
          <>
            {c.outcome ? (
              <Badge tone={outcomeTone(c.outcome)} dot>
                {label(c.outcome)}
              </Badge>
            ) : (
              <Badge tone={c.status === "active" ? "amber" : "slate"} dot>
                {c.status === "active" ? "In progress" : "No outcome"}
              </Badge>
            )}
            {writable && c.channel === "playground" && (
              <Button
                variant="danger-ghost"
                size="sm"
                onClick={() => {
                  setError(null);
                  setDeleting(true);
                }}
              >
                <Trash2 aria-hidden />
                Delete test
              </Button>
            )}
          </>
        }
      />

      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_21rem]">
        <Card title="Transcript">
          {c.messages.length === 0 && <p className="text-sm text-ink-secondary">No messages.</p>}
          <ol className="space-y-3" aria-label="Transcript">
            {c.messages.map((m) => (
              <li key={m.id} className={m.role === "user" ? "flex justify-end" : "flex justify-start"}>
                <div
                  className={cn(
                    "max-w-[85%] whitespace-pre-wrap rounded-card px-4 py-2.5 text-sm leading-relaxed shadow-sm",
                    m.role === "user"
                      ? "bg-primary text-primary-foreground"
                      : m.role === "system"
                        ? "border border-warning/30 bg-warning-soft/60 text-warning-text"
                        : "border border-border bg-surface text-ink",
                  )}
                >
                  <span className="sr-only">{m.role === "user" ? "Visitor: " : m.role === "system" ? "System: " : "Agent: "}</span>
                  {m.content}
                  <div className={cn("mt-1.5 text-[11px]", m.role === "user" ? "text-primary-foreground/75" : "text-ink-muted")}>
                    {when(m.created_at)}
                    {m.error ? " · the AI could not answer" : ""}
                  </div>
                  {m.sources && m.sources.length > 0 && (
                    <details className="mt-2 border-t border-border/70 pt-1.5 text-xs text-ink-secondary">
                      <summary className="cursor-pointer font-medium text-primary-text">
                        From {m.sources.length} passage(s)
                      </summary>
                      <ul className="mt-1 list-disc pl-4">
                        {m.sources.map((s) => (
                          <li key={s.chunk_id}>{s.source_title || "Untitled"}</li>
                        ))}
                      </ul>
                    </details>
                  )}
                </div>
              </li>
            ))}
          </ol>
        </Card>

        <div className="space-y-6">
          <Card title="Lead Information">
            <div className="flex items-center gap-3">
              <Avatar name={c.visitor_name || c.visitor_email || c.agent_name} size="md" />
              <div className="min-w-0">
                <p className="truncate text-sm font-semibold text-ink">{c.visitor_name || "Anonymous visitor"}</p>
                <p className="truncate text-xs text-ink-secondary">{c.visitor_email || "No email captured"}</p>
              </div>
            </div>

            <dl className="space-y-2 border-t border-border pt-3 text-sm">
              {[
                ["Length", seconds(c.duration_seconds)],
                ["Messages", String(c.message_count)],
                ["AI tokens", num(c.total_tokens)],
                ["Avg answer time", c.average_response_ms ? `${c.average_response_ms} ms` : "—"],
                ["Page", c.page_url || "—"],
              ].map(([k, v]) => (
                <div key={k} className="grid grid-cols-[7.5rem_1fr] gap-2">
                  <dt className="text-ink-secondary">{k}</dt>
                  <dd className="break-words font-medium text-ink">{v}</dd>
                </div>
              ))}
              <div className="grid grid-cols-[7.5rem_1fr] items-center gap-2">
                <dt className="text-ink-secondary">Rating</dt>
                <dd>
                  {c.rating ? (
                    <span className="inline-flex items-center gap-1.5 font-medium text-ink">
                      <Star className="size-3.5 fill-warning text-warning" aria-hidden />
                      {c.rating} / 5{c.rating_comment ? `: ${c.rating_comment}` : ""}
                    </span>
                  ) : (
                    <span className="text-ink-muted">Not rated</span>
                  )}
                </dd>
              </div>
              <div className="grid grid-cols-[7.5rem_1fr] gap-2">
                <dt className="text-ink-secondary">Handoff</dt>
                <dd className="font-medium text-ink">{c.handoff_requested ? c.handoff_reason || "Yes" : "No"}</dd>
              </div>
            </dl>

            {c.handoff_requested && (
              <div className="flex items-center gap-2 rounded-control bg-primary px-3 py-2 text-xs font-medium text-primary-foreground">
                <UserCheck className="size-3.5 shrink-0" aria-hidden />
                <span>Handed off to human</span>
              </div>
            )}
          </Card>

          <Card title="Contact details left">
            {c.leads.length === 0 ? (
              <p className="text-sm text-ink-secondary">None.</p>
            ) : (
              <div className="space-y-2">
                {c.leads.map((l) => (
                  <div key={l.id} className="rounded-control border border-border bg-background/60 p-3 text-sm">
                    <div className="font-medium text-ink">
                      {l.name || "No name"}
                      {l.company ? `, ${l.company}` : ""}
                    </div>
                    <div className="text-xs text-ink-secondary">{[l.email, l.phone].filter(Boolean).join(" · ")}</div>
                  </div>
                ))}
                <Link className="inline-block text-sm font-medium text-primary-text hover:underline" to={`/leads?conversation=${c.id}`}>
                  Open in leads
                </Link>
              </div>
            )}
          </Card>

          <Card title="Your notes">
            <Select
              label="Outcome"
              value={outcome}
              onChange={(e) => setOutcome(e.target.value)}
              disabled={!writable}
              error={fields.outcome?.[0]}
              hint="Update if the automatic outcome is wrong."
            >
              {!outcome && <option value="">No outcome yet</option>}
              {OUTCOMES.map((o) => (
                <option key={o} value={o}>
                  {label(o)}
                </option>
              ))}
            </Select>
            <Textarea
              label="Summary"
              rows={3}
              value={summary}
              onChange={(e) => setSummary(e.target.value)}
              disabled={!writable}
              error={fields.summary?.[0]}
            />
            {error != null && !Object.keys(fields).length && <ErrorNote error={error} />}
            {writable && (
              <Button onClick={save} loading={busy} disabled={!dirty}>
                Save
              </Button>
            )}
          </Card>
        </div>
      </div>

      {deleting && (
        <ConfirmDialog
          title="Delete this test conversation?"
          busy={busy}
          error={error != null ? <ErrorNote error={error} /> : null}
          onConfirm={remove}
          onClose={() => setDeleting(false)}
          message={<p>Only your own test chats can be deleted. Real conversations are kept.</p>}
        />
      )}
    </div>
  );
}
