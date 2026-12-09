import { Bot, Code2, Globe, MessageCircle, Mic, Play, Plus, Search, Users } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import type { Agent, AgentStatus, Paged } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import {
  Badge,
  Button,
  EmptyState,
  ErrorNote,
  IconTile,
  PageHeader,
  Pagination,
  SelectControl,
  SkeletonCards,
} from "../components/ui";
import { can } from "../lib/roles";
import { useResource } from "../lib/useResource";

export const STATUS_TONE: Record<AgentStatus, "green" | "amber" | "slate"> = {
  published: "green",
  testing: "amber",
  paused: "slate",
  draft: "slate",
  archived: "slate",
};
export const STATUS_LABEL: Record<AgentStatus, string> = {
  published: "Published",
  paused: "Paused",
  testing: "Testing",
  draft: "Draft",
  archived: "Archived",
};
export const TYPE_LABEL: Record<string, string> = {
  chatbot: "Chatbot",
  voice: "Voice agent",
  conversational: "Conversational agent",
};

export default function Agents() {
  const { active } = useAuth();
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const list = useResource<Paged<Agent>>("agents/", {
    search,
    status,
    page,
    include_archived: status === "archived" ? true : undefined,
  });
  const canAdd = can(active?.role, "member");

  return (
    <div className="space-y-6">
      <PageHeader
        title="Agents"
        subtitle="Build, test, and publish AI chatbots and voice agents for your websites."
        actions={
          canAdd && (
            <Button asChild>
              <Link to="/agents/new">
                <Plus aria-hidden />
                Create Agent
              </Link>
            </Button>
          )
        }
      />

      <div className="flex flex-wrap items-center gap-3">
        <div className="relative w-full max-w-xs">
          <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-ink-muted" aria-hidden />
          <input
            type="search"
            aria-label="Search agents"
            className="input pl-9"
            placeholder="Search by agent name..."
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
            }}
          />
        </div>
        <div className="w-44">
          <SelectControl
            aria-label="Status"
            value={status}
            onChange={(e) => {
              setStatus(e.target.value);
              setPage(1);
            }}
          >
            <option value="">All active</option>
            <option value="draft">Draft</option>
            <option value="testing">Testing</option>
            <option value="published">Published</option>
            <option value="paused">Paused</option>
            <option value="archived">Archived</option>
          </SelectControl>
        </div>
      </div>

      {list.loading && !list.data && <SkeletonCards count={4} />}
      {list.error != null && <ErrorNote error={list.error} />}

      {list.data && list.data.results.length === 0 &&
        (search || status ? (
          <EmptyState
            compact
            icon={Search}
            title="No agents match your filters"
            text="Try clearing the search or status filter."
            action={
              <Button
                variant="secondary"
                size="sm"
                onClick={() => {
                  setSearch("");
                  setStatus("");
                }}
              >
                Clear filters
              </Button>
            }
          />
        ) : (
          <EmptyState
            icon={Bot}
            title="No agents yet"
            text="Create your first AI chatbot or voice agent, connect your knowledge base, test it in the Playground, and publish it on your site."
            action={
              canAdd && (
                <Button asChild>
                  <Link to="/agents/new">
                    <Plus aria-hidden />
                    Create your first agent
                  </Link>
                </Button>
              )
            }
          />
        ))}

      {list.data && list.data.results.length > 0 && (
        <>
          <ul className="grid gap-4 md:grid-cols-2">
            {list.data.results.map((a) => {
              const TypeIcon = a.agent_type === "voice" ? Mic : Bot;
              const supportsVoice = a.agent_type === "voice" || a.agent_type === "conversational";
              return (
                <li
                  key={a.id}
                  className="flex flex-col justify-between rounded-card border border-border bg-surface p-5 shadow-card transition-all hover:border-primary/40 hover:shadow-popover"
                >
                  <div>
                    <div className="flex items-start justify-between gap-3">
                      <Link to={`/agents/${a.id}`} className="group flex min-w-0 items-start gap-3">
                        <IconTile icon={TypeIcon} tone="primary" />
                        <div className="min-w-0">
                          <h2 className="truncate text-base font-semibold text-ink group-hover:text-primary-text">
                            {a.name}
                          </h2>
                          <p className="mt-0.5 flex items-center gap-1.5 truncate text-xs text-ink-secondary">
                            <span>{TYPE_LABEL[a.agent_type] ?? a.agent_type}</span>
                            <span>·</span>
                            <Globe className="size-3 shrink-0 text-ink-muted" aria-hidden />
                            <span className="truncate">{a.website_name}</span>
                          </p>
                        </div>
                      </Link>
                      <Badge tone={STATUS_TONE[a.status]} dot>
                        {STATUS_LABEL[a.status]}
                      </Badge>
                    </div>

                    <div className="mt-4 flex flex-wrap gap-3 text-xs text-ink-secondary">
                      <span className="inline-flex items-center gap-1">
                        <MessageCircle className="size-3.5 text-ink-muted" aria-hidden />
                        {a.conversations_count} conversations
                      </span>
                      <span className="inline-flex items-center gap-1">
                        <Users className="size-3.5 text-ink-muted" aria-hidden />
                        {a.leads_count} leads
                      </span>
                      <span className="truncate text-ink-muted">
                        {a.llm_provider} / {a.model}
                      </span>
                    </div>
                  </div>

                  <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-border/70 pt-3">
                    <Button asChild variant="secondary" size="sm">
                      <Link to={`/agents/${a.id}`}>Configure</Link>
                    </Button>
                    <Button asChild variant="ghost" size="sm">
                      <Link to={`/agents/${a.id}/playground`}>
                        <Play aria-hidden />
                        Test chat
                      </Link>
                    </Button>
                    {supportsVoice && (
                      <Button asChild variant="ghost" size="sm">
                        <Link to={`/agents/${a.id}/call`}>
                          <Mic aria-hidden />
                          Voice test
                        </Link>
                      </Button>
                    )}
                    <Button asChild variant="ghost" size="sm">
                      <Link to={`/agents/${a.id}/embed`}>
                        <Code2 aria-hidden />
                        Embed
                      </Link>
                    </Button>
                  </div>
                </li>
              );
            })}
          </ul>
          <Pagination page={page} count={list.data.count} onPage={setPage} />
        </>
      )}
    </div>
  );
}
