import { BookOpen, Bot, ChevronRight, Globe, Plus, Search } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import type { Paged, Website } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import {
  Badge,
  Button,
  EmptyState,
  ErrorNote,
  IconTile,
  PageHeader,
  Pagination,
  SkeletonCards,
} from "../components/ui";
import { can } from "../lib/roles";
import { useResource } from "../lib/useResource";

export default function Websites() {
  const { active } = useAuth();
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const list = useResource<Paged<Website>>("websites/", { search, page });
  const canAdd = can(active?.role, "member");

  return (
    <div className="space-y-6">
      <PageHeader
        title="Websites"
        subtitle="Connect the websites and business profiles your AI agents represent."
        actions={
          canAdd && (
            <Button asChild>
              <Link to="/websites/new">
                <Plus aria-hidden />
                Add a website
              </Link>
            </Button>
          )
        }
      />

      <div className="relative max-w-sm">
        <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-ink-muted" aria-hidden />
        <input
          type="search"
          aria-label="Search websites"
          className="h-10 w-full rounded-control border border-border bg-surface pl-9 pr-3 text-sm text-ink shadow-sm placeholder:text-ink-muted transition-colors hover:border-border-strong focus:border-primary focus:outline-none focus:ring-4 focus:ring-primary/15"
          placeholder="Search by name or address..."
          value={search}
          onChange={(e) => {
            setSearch(e.target.value);
            setPage(1);
          }}
        />
      </div>

      {list.loading && !list.data && <SkeletonCards count={4} />}
      {list.error != null && <ErrorNote error={list.error} />}

      {list.data && list.data.results.length === 0 &&
        (search ? (
          <EmptyState
            compact
            icon={Search}
            title="No websites match your search"
            text="Try a different name or domain, or clear the search box."
            action={
              <Button variant="secondary" size="sm" onClick={() => setSearch("")}>
                Clear search
              </Button>
            }
          />
        ) : (
          <EmptyState
            icon={Globe}
            title="No websites yet"
            text="Add the website or business your agent will talk about. Its pages are read automatically so your agent can answer questions from them."
            action={
              canAdd && (
                <Button asChild>
                  <Link to="/websites/new">
                    <Plus aria-hidden />
                    Add your first website
                  </Link>
                </Button>
              )
            }
          />
        ))}

      {list.data && list.data.results.length > 0 && (
        <>
          <ul className="grid gap-4 md:grid-cols-2">
            {list.data.results.map((w) => (
              <li key={w.id}>
                <Link
                  to={`/websites/${w.id}`}
                  className="group flex flex-col justify-between rounded-card border border-border bg-surface p-5 shadow-card transition-all hover:border-primary/50 hover:shadow-popover"
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex min-w-0 items-start gap-3">
                      <IconTile icon={Globe} tone="primary" />
                      <div className="min-w-0">
                        <h2 className="truncate text-base font-semibold text-ink group-hover:text-primary-text">
                          {w.name}
                        </h2>
                        <p className="truncate text-sm text-ink-secondary">{w.url}</p>
                      </div>
                    </div>
                    <ChevronRight className="mt-1 size-4 shrink-0 text-ink-muted transition-transform group-hover:translate-x-0.5 group-hover:text-primary-text" aria-hidden />
                  </div>

                  <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-border/70 pt-3 text-xs text-ink-secondary">
                    <span className="inline-flex items-center gap-1.5 rounded-full bg-surface-muted px-2.5 py-1 font-medium text-ink">
                      <Bot className="size-3.5 text-primary" aria-hidden />
                      {w.agents_count} agent{w.agents_count === 1 ? "" : "s"}
                    </span>
                    <span className="inline-flex items-center gap-1.5 rounded-full bg-surface-muted px-2.5 py-1 font-medium text-ink">
                      <BookOpen className="size-3.5 text-primary" aria-hidden />
                      {w.knowledge_bases_count} knowledge base{w.knowledge_bases_count === 1 ? "" : "s"}
                    </span>
                    {w.industry && <Badge tone="indigo">{w.industry}</Badge>}
                  </div>
                </Link>
              </li>
            ))}
          </ul>
          <Pagination page={page} count={list.data.count} onPage={setPage} />
        </>
      )}

      {!canAdd && <p className="text-sm text-ink-secondary">You have view-only access in this organization.</p>}
    </div>
  );
}
