import {
  ArrowUpRight,
  Clock,
  ExternalLink,
  MessageCircle,
  Search,
  Star,
  UserCheck,
  Users,
} from "lucide-react";
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import type { Agent, ConversationDetail as Detail, ConversationRow, Paged } from "../api/types";
import {
  Avatar,
  Badge,
  Button,
  EmptyState,
  ErrorNote,
  Field,
  PageHeader,
  Pagination,
  Select,
  Skeleton,
  SkeletonTable,
} from "../components/ui";
import { cn } from "../lib/cn";
import { CHANNEL_LABEL, label, seconds, when } from "../lib/format";
import { useDebounced } from "../lib/useDebounced";
import { useResource } from "../lib/useResource";

export const OUTCOMES = [
  "resolved",
  "lead_captured",
  "handoff",
  "abandoned",
  "unresolved",
  "completed",
  "outside_hours",
  "no_response",
  "time_limit",
  "transferred",
  "too_long",
  "error",
  "failed",
];

export const outcomeTone = (o: string) =>
  (["resolved", "completed", "lead_captured"].includes(o)
    ? "green"
    : ["handoff", "transferred"].includes(o)
      ? "blue"
      : ["error", "failed", "unresolved"].includes(o)
        ? "red"
        : "slate") as "green" | "blue" | "red" | "slate";

/** Shared navigation tabs connecting Conversations and Leads. */
export function InboxNavTabs({ active }: { active: "conversations" | "leads" }) {
  return (
    <div className="flex gap-1 border-b border-border">
      <Link
        to="/conversations"
        className={cn(
          "-mb-px inline-flex items-center gap-2 border-b-2 px-3 py-2.5 text-sm font-medium transition-colors",
          active === "conversations"
            ? "border-primary text-primary-text"
            : "border-transparent text-ink-secondary hover:border-border-strong hover:text-ink",
        )}
      >
        <MessageCircle className="size-4" aria-hidden />
        Conversations
      </Link>
      <Link
        to="/leads"
        className={cn(
          "-mb-px inline-flex items-center gap-2 border-b-2 px-3 py-2.5 text-sm font-medium transition-colors",
          active === "leads"
            ? "border-primary text-primary-text"
            : "border-transparent text-ink-secondary hover:border-border-strong hover:text-ink",
        )}
      >
        <Users className="size-4" aria-hidden />
        Leads
      </Link>
    </div>
  );
}

function StarRating({ rating }: { rating: number }) {
  return (
    <span className="inline-flex items-center gap-0.5" aria-label={`${rating} out of 5 stars`}>
      {[1, 2, 3, 4, 5].map((n) => (
        <Star
          key={n}
          className={cn("size-3.5", n <= rating ? "fill-warning text-warning" : "text-border-strong")}
          aria-hidden
        />
      ))}
    </span>
  );
}

export default function Conversations() {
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
    channel: get("channel"),
    outcome: get("outcome"),
    handoff: get("handoff"),
    has_lead: get("has_lead"),
    date_from: get("date_from"),
    date_to: get("date_to"),
    ordering: get("ordering"),
    page,
  };
  const list = useResource<Paged<ConversationRow>>("conversations/", query);
  const filtered = Object.entries(query).some(([k, v]) => k !== "page" && v);
  const rows = list.data?.results ?? [];

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const activeId = selectedId && rows.some((r) => r.id === selectedId) ? selectedId : null;
  const detail = useResource<Detail>(activeId ? `conversations/${activeId}/` : null);
  const selectedRow = rows.find((r) => r.id === activeId) ?? null;

  return (
    <div className="space-y-5">
      <PageHeader
        title="Conversations"
        subtitle="Inspect every chat and voice session, including lead details and handoffs."
      />

      <InboxNavTabs active="conversations" />

      {/* Filter bar */}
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
          placeholder="Search names, email, or message..."
        />
        <Select label="Agent" value={get("agent")} onChange={(e) => set("agent", e.target.value)}>
          <option value="">All agents</option>
          {(agents.data?.results ?? []).map((a) => (
            <option key={a.id} value={a.id}>
              {a.name}
            </option>
          ))}
        </Select>
        <Select label="Where" value={get("channel")} onChange={(e) => set("channel", e.target.value)}>
          <option value="">Everywhere</option>
          {Object.entries(CHANNEL_LABEL).map(([v, l]) => (
            <option key={v} value={v}>
              {l}
            </option>
          ))}
        </Select>
        <Select label="Outcome" value={get("outcome")} onChange={(e) => set("outcome", e.target.value)}>
          <option value="">Any outcome</option>
          {OUTCOMES.map((o) => (
            <option key={o} value={o}>
              {label(o)}
            </option>
          ))}
        </Select>
        <Select label="Handed to a person" value={get("handoff")} onChange={(e) => set("handoff", e.target.value)}>
          <option value="">Either</option>
          <option value="true">Yes</option>
          <option value="false">No</option>
        </Select>
        <Select label="Left contact details" value={get("has_lead")} onChange={(e) => set("has_lead", e.target.value)}>
          <option value="">Either</option>
          <option value="true">Yes</option>
          <option value="false">No</option>
        </Select>
        <Field label="From" type="date" value={get("date_from")} onChange={(e) => set("date_from", e.target.value)} />
        <Field label="To" type="date" value={get("date_to")} onChange={(e) => set("date_to", e.target.value)} />
      </div>

      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="w-52">
          <Select label="Sort by" value={get("ordering")} onChange={(e) => set("ordering", e.target.value)}>
            <option value="">Newest first</option>
            <option value="started_at">Oldest first</option>
            <option value="-message_count">Most messages</option>
            <option value="-duration_seconds">Longest</option>
            <option value="rating">Lowest rated</option>
            <option value="-rating">Highest rated</option>
          </Select>
        </div>
        {filtered && (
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
      </div>

      {list.error != null && <ErrorNote error={list.error} />}

      {list.loading && !list.data ? (
        <SkeletonTable rows={6} columns={4} />
      ) : rows.length === 0 && !list.error ? (
        filtered ? (
          <EmptyState
            compact
            icon={Search}
            title="No conversations match"
            text="Try fewer filters or clear your search."
            action={
              <Button
                variant="secondary"
                size="sm"
                onClick={() => {
                  setSearch("");
                  setParams({}, { replace: true });
                }}
              >
                Clear filters
              </Button>
            }
          />
        ) : (
          <EmptyState
            icon={MessageCircle}
            title="No conversations yet"
            text="Conversations appear here as soon as someone chats with an agent, including your own tests in the Playground."
            action={
              <Button asChild>
                <Link to="/agents">Open Agents</Link>
              </Button>
            }
          />
        )
      ) : (
        /* 3-pane inbox layout matching the Conversations design */
        <div className="grid overflow-hidden rounded-card border border-border bg-surface shadow-card lg:grid-cols-[320px_minmax(0,1fr)_270px]">
          {/* Left pane: conversation list */}
          <div className="max-h-[38rem] divide-y divide-border overflow-y-auto border-b border-border lg:border-b-0 lg:border-r">
            {rows.map((c) => {
              const selected = c.id === activeId;
              const title = c.visitor_name || c.visitor_email || `Agent: ${c.agent_name}`;
              return (
                <div
                  key={c.id}
                  className={cn(
                    "group relative transition-colors",
                    selected ? "bg-primary text-primary-foreground" : "hover:bg-surface-muted/60",
                  )}
                >
                  <button
                    type="button"
                    onClick={() => setSelectedId(c.id)}
                    className="flex w-full items-start gap-3 p-3.5 text-left"
                  >
                    <Avatar name={title} size="md" className={selected ? "ring-2 ring-surface/40" : undefined} />
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className={cn("truncate text-sm font-semibold", selected ? "text-primary-foreground" : "text-ink")}>
                          {title}
                        </span>
                        <span className={cn("shrink-0 text-[11px]", selected ? "text-primary-foreground/80" : "text-ink-muted")}>
                          {when(c.started_at)}
                        </span>
                      </div>
                      <p className={cn("mt-0.5 truncate text-xs", selected ? "text-primary-foreground/90" : "text-ink-secondary")}>
                        {c.first_question || "(no question)"}
                      </p>
                      <div className="mt-2 flex flex-wrap items-center gap-1.5">
                        {c.outcome ? (
                          <Badge tone={outcomeTone(c.outcome)}>{label(c.outcome)}</Badge>
                        ) : (
                          <Badge tone={c.status === "active" ? "amber" : "slate"}>
                            {c.status === "active" ? "In progress" : "No outcome"}
                          </Badge>
                        )}
                        {c.has_lead && <Badge tone="green">Lead</Badge>}
                        <span className={cn("text-[11px]", selected ? "text-primary-foreground/75" : "text-ink-muted")}>
                          {CHANNEL_LABEL[c.channel]}
                        </span>
                      </div>
                    </div>
                  </button>
                  <Link
                    to={`/conversations/${c.id}`}
                    aria-label={`Open full conversation ${c.first_question || c.id}`}
                    className={cn(
                      "absolute bottom-2.5 right-2.5 rounded p-1 opacity-70 transition-opacity hover:opacity-100",
                      selected ? "text-primary-foreground" : "text-primary-text",
                    )}
                  >
                    <ArrowUpRight className="size-3.5" aria-hidden />
                  </Link>
                </div>
              );
            })}
          </div>

          {/* Center pane: transcript preview */}
          <div className="flex min-h-[26rem] max-h-[38rem] flex-col bg-background/40 lg:border-r lg:border-border">
            {!activeId ? (
              <div className="flex flex-1 flex-col items-center justify-center p-8 text-center">
                <MessageCircle className="size-10 text-ink-muted" aria-hidden />
                <p className="mt-3 text-sm font-semibold text-ink">Select a conversation</p>
                <p className="mt-1 max-w-xs text-xs text-ink-secondary">
                  Click any conversation on the left to inspect its messages, lead details, and timeline here.
                </p>
              </div>
            ) : detail.loading && !detail.data ? (
              <div className="space-y-3 p-5">
                <Skeleton className="h-10 w-56" />
                <Skeleton className="h-16 w-3/4" />
                <Skeleton className="ml-auto h-14 w-2/3" />
              </div>
            ) : detail.data ? (
              <>
                <div className="flex items-center justify-between gap-3 border-b border-border bg-surface px-4 py-3">
                  <div className="flex min-w-0 items-center gap-2.5">
                    <Avatar name={detail.data.visitor_name || detail.data.agent_name} size="sm" />
                    <div className="min-w-0">
                      <p className="truncate text-sm font-semibold text-ink">
                        {detail.data.visitor_name || detail.data.visitor_email || "Anonymous visitor"}
                      </p>
                      <p className="truncate text-xs text-ink-secondary">
                        Agent: {detail.data.agent_name} · {CHANNEL_LABEL[detail.data.channel]} · {seconds(detail.data.duration_seconds)}
                      </p>
                    </div>
                  </div>
                  <Button asChild variant="secondary" size="sm">
                    <Link to={`/conversations/${detail.data.id}`}>
                      Details
                      <ExternalLink aria-hidden />
                    </Link>
                  </Button>
                </div>

                <ol className="flex-1 space-y-3 overflow-y-auto p-4" aria-label="Conversation preview">
                  {detail.data.messages.map((m) => (
                    <li key={m.id} className={m.role === "user" ? "flex justify-end" : "flex justify-start"}>
                      <div
                        className={cn(
                          "max-w-[82%] whitespace-pre-wrap rounded-card px-3.5 py-2.5 text-sm leading-relaxed shadow-sm",
                          m.role === "user"
                            ? "bg-primary text-primary-foreground"
                            : "border border-border bg-surface text-ink",
                        )}
                      >
                        <p>{m.content}</p>
                        <p className={cn("mt-1 text-[11px]", m.role === "user" ? "text-primary-foreground/75" : "text-ink-muted")}>
                          {when(m.created_at)}
                        </p>
                      </div>
                    </li>
                  ))}
                </ol>
              </>
            ) : null}
          </div>

          {/* Right pane: Lead Information & Timeline */}
          <div className="hidden max-h-[38rem] flex-col overflow-y-auto bg-surface p-4 lg:flex">
            <h2 className="text-sm font-semibold text-ink">Lead Information</h2>
            {!selectedRow ? (
              <p className="mt-3 text-xs text-ink-muted">Select a conversation to inspect visitor and lead info.</p>
            ) : (
              <div className="mt-4 space-y-5">
                <div className="flex flex-col items-center text-center">
                  <Avatar name={selectedRow.visitor_name || selectedRow.visitor_email || selectedRow.agent_name} size="lg" />
                  <p className="mt-2.5 text-sm font-semibold text-ink">
                    {detail.data?.leads?.[0]?.name || selectedRow.visitor_name || "Anonymous visitor"}
                  </p>
                  {detail.data?.leads?.[0]?.company && (
                    <p className="text-xs text-ink-secondary">{detail.data.leads[0].company}</p>
                  )}
                </div>

                <dl className="space-y-2 text-xs">
                  <div className="flex justify-between gap-2">
                    <dt className="text-ink-secondary">Email</dt>
                    <dd className="truncate font-medium text-ink">
                      {detail.data?.leads?.[0]?.email || selectedRow.visitor_email || "—"}
                    </dd>
                  </div>
                  <div className="flex justify-between gap-2">
                    <dt className="text-ink-secondary">Phone</dt>
                    <dd className="truncate font-medium text-ink">{detail.data?.leads?.[0]?.phone || "—"}</dd>
                  </div>
                  <div className="flex justify-between gap-2">
                    <dt className="text-ink-secondary">Messages</dt>
                    <dd className="font-medium text-ink">{selectedRow.message_count}</dd>
                  </div>
                  <div className="flex items-center justify-between gap-2">
                    <dt className="text-ink-secondary">Rating</dt>
                    <dd>{selectedRow.rating ? <StarRating rating={selectedRow.rating} /> : <span className="text-ink-muted">Not rated</span>}</dd>
                  </div>
                </dl>

                {selectedRow.handoff_requested && (
                  <div className="flex items-center gap-2 rounded-control bg-primary px-3 py-2 text-xs font-medium text-primary-foreground">
                    <UserCheck className="size-3.5 shrink-0" aria-hidden />
                    <span>Handed off to human</span>
                  </div>
                )}

                <div className="border-t border-border pt-4">
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-ink-secondary">Timeline</h3>
                  <ol className="mt-3 space-y-3 text-xs">
                    <li className="flex items-start gap-2.5">
                      <span className="mt-1 size-2 shrink-0 rounded-full bg-primary" aria-hidden />
                      <div>
                        <p className="font-medium text-ink">Chat Started</p>
                        <p className="text-ink-muted">{when(selectedRow.started_at)}</p>
                      </div>
                    </li>
                    {selectedRow.has_lead && (
                      <li className="flex items-start gap-2.5">
                        <span className="mt-1 size-2 shrink-0 rounded-full bg-success" aria-hidden />
                        <div>
                          <p className="font-medium text-ink">Lead Captured</p>
                          <Link className="text-primary-text hover:underline" to={`/leads?conversation=${selectedRow.id}`}>
                            View in Leads
                          </Link>
                        </div>
                      </li>
                    )}
                    {selectedRow.outcome && (
                      <li className="flex items-start gap-2.5">
                        <Clock className="mt-0.5 size-3 shrink-0 text-ink-muted" aria-hidden />
                        <div>
                          <p className="font-medium text-ink">{label(selectedRow.outcome)}</p>
                          <p className="text-ink-muted">{seconds(selectedRow.duration_seconds)} duration</p>
                        </div>
                      </li>
                    )}
                  </ol>
                </div>
              </div>
            )}
          </div>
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
    </div>
  );
}
