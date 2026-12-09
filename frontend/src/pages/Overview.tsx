import {
  ArrowUpRight,
  Bot,
  CheckSquare,
  ChevronRight,
  Filter,
  MessageCircle,
  Mic,
  Plus,
  Square,
  type LucideIcon,
} from "lucide-react";
import { Link } from "react-router-dom";
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { DashboardData, DayPoint, KnowledgeBase, Paged, Website } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import {
  Avatar,
  Badge,
  Button,
  Card,
  EmptyState,
  ErrorNote,
  IconTile,
  PageHeader,
  ProgressBar,
  Skeleton,
  SkeletonCards,
  SkeletonTable,
  TD,
  TH,
  TR,
  TBody,
  THead,
  Table,
} from "../components/ui";
import { CHANNEL_LABEL, label, num, when } from "../lib/format";
import { useResource } from "../lib/useResource";
import { outcomeTone } from "./Conversations";

function KpiCard({
  label: title,
  value,
  subtext,
  icon,
  subtextTone = "neutral",
}: {
  label: string;
  value: string;
  subtext: string;
  icon: LucideIcon;
  subtextTone?: "success" | "warning" | "neutral";
}) {
  const toneClass = {
    success: "text-success-text",
    warning: "text-warning-text",
    neutral: "text-ink-secondary",
  }[subtextTone];

  return (
    <div className="rounded-card border border-border bg-surface p-5 shadow-card">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-sm font-medium text-ink-secondary">{title}</p>
          <p className="mt-2 text-3xl font-semibold tracking-tight text-ink">{value}</p>
        </div>
        <IconTile icon={icon} tone="primary" />
      </div>
      <p className={`mt-3 flex items-center gap-1 text-xs font-medium ${toneClass}`}>
        {subtextTone !== "neutral" && <ArrowUpRight className="size-3.5 shrink-0" aria-hidden />}
        <span className="truncate">{subtext}</span>
      </p>
    </div>
  );
}

function shortWeekday(isoDate: string): string {
  const dt = new Date(`${isoDate}T00:00:00`);
  if (Number.isNaN(dt.getTime())) return isoDate;
  return dt.toLocaleDateString(undefined, { weekday: "short" });
}

export default function Overview() {
  const { user, active } = useAuth();
  const org = active?.organization;

  const res = useResource<DashboardData>("dashboard/", { recent: 8 });
  const trendRes = useResource<{ days: DayPoint[] }>("analytics/timeseries/", { range: "7d" });
  const websitesRes = useResource<Paged<Website>>("websites/", { page_size: 1 });
  const kbRes = useResource<Paged<KnowledgeBase>>("knowledge-bases/", { page_size: 1 });

  const d = res.data;
  const firstName = user?.full_name ? `, ${user.full_name.split(" ")[0]}` : "";

  const hasWebsite = (websitesRes.data?.count ?? 0) > 0;
  const hasKnowledge = (kbRes.data?.count ?? 0) > 0;
  const hasAgent = (d?.agents.total ?? 0) > 0;
  const hasTested = (d?.totals.conversations ?? 0) > 0;
  const hasPublished = (d?.agents.active ?? 0) > 0;

  const checklist = [
    { id: "website", label: "Add website", done: hasWebsite, to: "/websites/new" },
    { id: "knowledge", label: "Build knowledge base", done: hasKnowledge, to: "/knowledge" },
    { id: "agent", label: "Create agent", done: hasAgent, to: "/agents/new" },
    { id: "test", label: "Test agent", done: hasTested, to: "/agents" },
    { id: "publish", label: "Publish and embed", done: hasPublished, to: "/agents" },
  ];
  const doneCount = checklist.filter((item) => item.done).length;

  const trendData = (trendRes.data?.days ?? []).map((pt) => ({
    day: shortWeekday(pt.date),
    conversations: pt.conversations,
  }));

  return (
    <div className="space-y-6">
      <PageHeader
        title={`Welcome back${firstName}`}
        subtitle={org ? `${org.name} workspace · ${org.plan?.name ? `${org.plan.name} plan` : "Active workspace"}` : undefined}
        actions={
          <Button asChild>
            <Link to="/agents/new">
              <Plus aria-hidden />
              Create Agent
            </Link>
          </Button>
        }
      />

      {res.error != null && <ErrorNote error={res.error} />}

      {res.loading && !d && (
        <div className="space-y-6">
          <SkeletonCards count={4} />
          <div className="grid gap-6 lg:grid-cols-2">
            <div className="rounded-card border border-border bg-surface p-6 shadow-card">
              <Skeleton className="h-4 w-36" />
              <Skeleton className="mt-4 h-2 w-full" />
              <div className="mt-5 space-y-3">
                <Skeleton className="h-5 w-48" />
                <Skeleton className="h-5 w-52" />
                <Skeleton className="h-5 w-40" />
              </div>
            </div>
            <div className="rounded-card border border-border bg-surface p-6 shadow-card">
              <Skeleton className="h-4 w-48" />
              <Skeleton className="mt-4 h-48 w-full" />
            </div>
          </div>
          <SkeletonTable rows={4} columns={4} />
        </div>
      )}

      {d && (
        <>
          {/* 4 KPI cards */}
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <KpiCard
              label="Total Agents"
              value={num(d.agents.total)}
              subtext={`${d.agents.active} active · ${d.agents.by_status.draft ?? 0} draft`}
              icon={Bot}
              subtextTone={d.agents.active > 0 ? "success" : "neutral"}
            />
            <KpiCard
              label="Conversations"
              value={num(d.totals.conversations)}
              subtext={`${num(d.today.conversations)} today`}
              icon={MessageCircle}
              subtextTone={d.today.conversations > 0 ? "success" : "neutral"}
            />
            <KpiCard
              label="Leads"
              value={num(d.totals.leads)}
              subtext={`${num(d.today.leads)} today`}
              icon={Filter}
              subtextTone={d.today.leads > 0 ? "success" : "neutral"}
            />
            <KpiCard
              label="Voice Calls"
              value={num(d.totals.calls)}
              subtext={`${num(d.usage.ai_replies)} AI replies this month`}
              icon={Mic}
              subtextTone={d.totals.calls > 0 ? "warning" : "neutral"}
            />
          </div>

          {/* Middle row: Getting started + Conversation Trends */}
          <div className="grid gap-6 lg:grid-cols-2">
            <Card
              title="Getting started"
              actions={<span className="text-xs font-medium text-ink-secondary">{doneCount} of 5 done</span>}
            >
              <ProgressBar value={doneCount} max={5} label="Getting started progress" />
              <ul className="divide-y divide-border/60 pt-1">
                {checklist.map((step) => (
                  <li key={step.id}>
                    <Link
                      to={step.to}
                      className="group flex items-center justify-between gap-3 rounded-control px-2 py-2.5 text-sm transition-colors hover:bg-surface-muted/70"
                    >
                      <span className="flex items-center gap-3">
                        {step.done ? (
                          <CheckSquare className="size-4 shrink-0 text-primary" aria-hidden />
                        ) : (
                          <Square className="size-4 shrink-0 text-border-strong group-hover:text-ink-secondary" aria-hidden />
                        )}
                        <span className={step.done ? "font-medium text-ink" : "text-ink-secondary group-hover:text-ink"}>
                          {step.label}
                        </span>
                      </span>
                      <ChevronRight className="size-4 text-ink-muted opacity-0 transition-opacity group-hover:opacity-100" aria-hidden />
                    </Link>
                  </li>
                ))}
              </ul>
            </Card>

            <Card title="Conversation Trends (Last 7 days)">
              {trendData.length === 0 ? (
                <div className="flex h-[220px] flex-col items-center justify-center rounded-control bg-background/70 text-center">
                  <MessageCircle className="size-8 text-ink-muted" aria-hidden />
                  <p className="mt-2 text-sm font-medium text-ink">No trend data yet</p>
                  <p className="mt-1 text-xs text-ink-secondary">Conversation volume over the last 7 days will appear here.</p>
                </div>
              ) : (
                <div className="h-[220px] w-full">
                  <ResponsiveContainer width="100%" height="100%" minWidth={0}>
                    <AreaChart data={trendData} margin={{ top: 8, right: 8, left: -20, bottom: 0 }}>
                      <defs>
                        <linearGradient id="dashTrendFill" x1="0" y1="0" x2="0" y2="1">
                          <stop offset="5%" stopColor="rgb(var(--color-primary))" stopOpacity={0.22} />
                          <stop offset="95%" stopColor="rgb(var(--color-primary))" stopOpacity={0} />
                        </linearGradient>
                      </defs>
                      <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="rgb(var(--color-border))" />
                      <XAxis dataKey="day" axisLine={false} tickLine={false} tick={{ fill: "rgb(var(--color-ink-secondary))", fontSize: 12 }} />
                      <YAxis allowDecimals={false} axisLine={false} tickLine={false} tick={{ fill: "rgb(var(--color-ink-secondary))", fontSize: 12 }} />
                      <Tooltip
                        contentStyle={{
                          borderRadius: "8px",
                          border: "1px solid rgb(var(--color-border))",
                          backgroundColor: "rgb(var(--color-surface))",
                          fontSize: "12px",
                        }}
                      />
                      <Area
                        type="monotone"
                        dataKey="conversations"
                        name="Conversations"
                        stroke="rgb(var(--color-primary))"
                        strokeWidth={2}
                        fill="url(#dashTrendFill)"
                        dot={{ r: 3.5, fill: "rgb(var(--color-primary))", strokeWidth: 0 }}
                        activeDot={{ r: 5 }}
                      />
                    </AreaChart>
                  </ResponsiveContainer>
                </div>
              )}
            </Card>
          </div>

          {/* Bottom row: Recent conversations */}
          <Card
            title="Recent conversations"
            padded={false}
            actions={
              <Link className="text-sm font-medium text-primary-text hover:underline" to="/conversations">
                See all
              </Link>
            }
          >
            {d.recent_conversations.length === 0 ? (
              <div className="p-6 pt-0">
                <EmptyState
                  compact
                  icon={MessageCircle}
                  title="No conversations yet"
                  text="Try testing one of your agents in the Playground to see live conversations here."
                  action={
                    <Button asChild size="sm">
                      <Link to="/agents">Open Agents</Link>
                    </Button>
                  }
                />
              </div>
            ) : (
              <Table className="rounded-none border-x-0 border-b-0 shadow-none" label="Recent conversations">
                <THead>
                  <TR className="hover:bg-transparent">
                    <TH>Agent</TH>
                    <TH>Snippet</TH>
                    <TH>Channel</TH>
                    <TH>Time</TH>
                    <TH>Status</TH>
                  </TR>
                </THead>
                <TBody>
                  {d.recent_conversations.map((c) => (
                    <TR key={c.id}>
                      <TD>
                        <div className="flex items-center gap-2.5">
                          <Avatar name={c.agent_name} size="sm" />
                          <span className="font-medium text-ink">{c.agent_name}</span>
                        </div>
                      </TD>
                      <TD className="max-w-xs">
                        <Link
                          className="block truncate font-medium text-primary-text hover:underline"
                          to={`/conversations/${c.id}`}
                        >
                          {c.first_question || "(no question)"}
                        </Link>
                      </TD>
                      <TD className="text-ink-secondary">{CHANNEL_LABEL[c.channel]}</TD>
                      <TD className="whitespace-nowrap text-ink-secondary">{when(c.started_at)}</TD>
                      <TD>
                        {c.outcome ? (
                          <Badge tone={outcomeTone(c.outcome)}>{label(c.outcome)}</Badge>
                        ) : (
                          <Badge tone={c.status === "active" ? "amber" : "slate"}>
                            {c.status === "active" ? "In progress" : "No outcome"}
                          </Badge>
                        )}
                      </TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            )}
          </Card>
        </>
      )}
    </div>
  );
}
