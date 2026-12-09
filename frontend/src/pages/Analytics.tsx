import { BarChart3, Calendar, MessageCircle, Send, Smile, Timer } from "lucide-react";
import { useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { Agent, AgentStat, DayPoint, Overview, Paged, QuestionRow } from "../api/types";
import { BarList, StatTile, TimeChart } from "../components/charts";
import {
  Card,
  ErrorNote,
  Field,
  PageHeader,
  ProgressBar,
  Select,
  Skeleton,
  SkeletonCards,
  TD,
  TH,
  TR,
  TBody,
  THead,
  Table,
  Tabs,
} from "../components/ui";
import { cn } from "../lib/cn";
import { CHANNEL_LABEL, label, num, pct, seconds, when } from "../lib/format";
import { useResource } from "../lib/useResource";

const RANGES: [string, string][] = [
  ["today", "Today"],
  ["7d", "7 days"],
  ["30d", "30 days"],
  ["90d", "90 days"],
  ["custom", "Custom"],
];

export default function Analytics() {
  const [range, setRange] = useState("7d");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [agent, setAgent] = useState("");
  const [channel, setChannel] = useState("");
  const [kind, setKind] = useState<"top" | "unanswered">("top");

  const agents = useResource<Paged<Agent>>("agents/");
  const custom = range === "custom";
  const ready = !custom || !!from;
  const period = custom ? { date_from: from, date_to: to } : { range };
  const q = { ...period, agent, channel };

  const overview = useResource<Overview>(ready ? "analytics/overview/" : null, q);
  const series = useResource<{ days: DayPoint[] }>(ready ? "analytics/timeseries/" : null, q);
  const questions = useResource<{ results: QuestionRow[] }>(ready ? "analytics/questions/" : null, { ...q, kind, limit: 10 });
  const byAgent = useResource<{ agents: AgentStat[] }>(ready ? "analytics/agents/" : null, { ...period, channel });

  const o = overview.data;
  const t = o?.totals;
  const agentChartData = (byAgent.data?.agents ?? []).slice(0, 8).map((a) => ({
    name: a.agent_name.length > 14 ? `${a.agent_name.slice(0, 14)}…` : a.agent_name,
    conversations: a.conversations,
    leads: a.leads,
  }));
  const maxQCount = Math.max(1, ...(questions.data?.results ?? []).map((r) => r.count));

  return (
    <div className="space-y-6">
      <PageHeader
        title="AgentHub Analytics"
        subtitle="Track conversations, response speed, leads, and agent resolution rates."
        actions={
          <div role="group" aria-label="Date range" className="flex flex-wrap items-center gap-1.5">
            {RANGES.map(([val, text]) => {
              const active = range === val;
              return (
                <button
                  key={val}
                  type="button"
                  aria-pressed={active}
                  onClick={() => setRange(val)}
                  className={cn(
                    "inline-flex h-9 items-center gap-1.5 rounded-control px-3.5 text-xs font-medium transition-colors",
                    active
                      ? "bg-primary text-primary-foreground shadow-sm"
                      : "border border-border bg-surface text-ink-secondary hover:bg-surface-muted hover:text-ink",
                  )}
                >
                  {val === "custom" && <Calendar className="size-3.5" aria-hidden />}
                  {text}
                </button>
              );
            })}
          </div>
        }
      />

      {/* Secondary filters */}
      <div className="grid gap-3 rounded-card border border-border bg-surface p-4 shadow-card sm:grid-cols-2 lg:grid-cols-4">
        <Select label="Agent" value={agent} onChange={(e) => setAgent(e.target.value)}>
          <option value="">All agents</option>
          {(agents.data?.results ?? []).map((a) => (
            <option key={a.id} value={a.id}>
              {a.name}
            </option>
          ))}
        </Select>
        <Select label="Where" value={channel} onChange={(e) => setChannel(e.target.value)}>
          <option value="">Everywhere</option>
          {Object.entries(CHANNEL_LABEL).map(([v, l]) => (
            <option key={v} value={v}>
              {l}
            </option>
          ))}
        </Select>
        {custom && (
          <div className="grid grid-cols-2 gap-2 sm:col-span-2">
            <Field label="From" type="date" value={from} onChange={(e) => setFrom(e.target.value)} />
            <Field label="To" type="date" value={to} onChange={(e) => setTo(e.target.value)} />
          </div>
        )}
      </div>

      {!ready && (
        <div className="rounded-card border border-dashed border-border-strong bg-surface p-6 text-center text-sm text-ink-secondary">
          Choose the first day to see the numbers.
        </div>
      )}

      {overview.error != null && <ErrorNote error={overview.error} />}

      {ready && overview.loading && !o && (
        <div className="space-y-6">
          <SkeletonCards count={4} />
          <div className="grid gap-6 lg:grid-cols-2">
            <Skeleton className="h-64 w-full" />
            <Skeleton className="h-64 w-full" />
          </div>
        </div>
      )}

      {o && t && (
        <div className={cn("space-y-6 transition-opacity", overview.loading && "opacity-60")} aria-busy={overview.loading}>
          <p className="text-xs text-ink-secondary">
            {o.period.from} to {o.period.to} ({o.period.days} {o.period.days === 1 ? "day" : "days"}, UTC)
          </p>

          {/* Primary 4 KPI cards matching the Analytics design */}
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="relative">
              <MessageCircle className="pointer-events-none absolute right-4 top-4 size-4 text-primary" aria-hidden />
              <StatTile
                label="Conversations"
                value={num(t.conversations)}
                change={{ now: t.conversations, before: o.previous.conversations }}
                hint={`${num(t.unique_users)} different visitors`}
              />
            </div>
            <div className="relative">
              <Timer className="pointer-events-none absolute right-4 top-4 size-4 text-primary" aria-hidden />
              <StatTile
                label="Typical answer time"
                value={t.average_response_ms === null ? "-" : `${(t.average_response_ms / 1000).toFixed(1)} s`}
                hint={`${num(t.average_messages_per_conversation)} messages per conversation`}
              />
            </div>
            <div className="relative">
              <Send className="pointer-events-none absolute right-4 top-4 size-4 text-primary" aria-hidden />
              <StatTile
                label="Leads"
                value={num(t.leads)}
                change={{ now: t.leads, before: o.previous.leads }}
                hint={`${pct(t.lead_conversion_rate)} of conversations`}
              />
            </div>
            <div className="relative">
              <Smile className="pointer-events-none absolute right-4 top-4 size-4 text-primary" aria-hidden />
              <StatTile
                label="Average rating"
                value={t.average_rating === null ? "-" : `${t.average_rating} / 5`}
                change={{ now: t.average_rating, before: o.previous.average_rating }}
                hint={`${t.rated_conversations} rated`}
              />
            </div>
          </div>

          {/* Secondary metrics row */}
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <StatTile
              label="Handed to a person"
              value={num(t.handoffs)}
              change={{ now: t.handoffs, before: o.previous.handoffs, goodWhenUp: false }}
              hint={`${pct(t.handoff_rate)} of conversations`}
            />
            <StatTile label="Solved without a person" value={pct(t.resolution_rate)} hint="Of conversations with an outcome" />
            <StatTile
              label="Unanswered questions"
              value={pct(t.unanswered_rate)}
              hint={`${num(t.unanswered_questions)} of ${num(t.answered_questions + t.unanswered_questions)}`}
            />
            <StatTile
              label="Voice Calls"
              value={num(t.calls)}
              hint={t.calls ? `${seconds(t.average_call_seconds)} on average` : "No calls"}
            />
          </div>

          {/* Charts row: Conversation Trend + Agent Performance */}
          <div className="grid gap-6 lg:grid-cols-2">
            <Card>
              {series.data ? (
                <TimeChart
                  title="Conversation Trend"
                  data={series.data.days}
                  series={[
                    { key: "conversations", name: "Conversations" },
                    { key: "leads", name: "Leads" },
                    { key: "handoffs", name: "Handed to a person" },
                  ]}
                />
              ) : series.error != null ? (
                <ErrorNote error={series.error} />
              ) : (
                <Skeleton className="h-52 w-full" />
              )}
            </Card>

            <Card title="Agent Performance">
              {agentChartData.length === 0 ? (
                <div className="flex h-[220px] flex-col items-center justify-center rounded-control bg-background/70 text-center">
                  <BarChart3 className="size-8 text-ink-muted" aria-hidden />
                  <p className="mt-2 text-sm font-medium text-ink">No agent activity in this period</p>
                </div>
              ) : (
                <div className="h-[220px] w-full">
                  <ResponsiveContainer width="100%" height="100%" minWidth={0}>
                    <BarChart data={agentChartData} margin={{ top: 8, right: 8, left: -16, bottom: 0 }}>
                      <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="rgb(var(--color-border))" />
                      <XAxis dataKey="name" axisLine={false} tickLine={false} tick={{ fill: "rgb(var(--color-ink-secondary))", fontSize: 12 }} />
                      <YAxis allowDecimals={false} axisLine={false} tickLine={false} tick={{ fill: "rgb(var(--color-ink-secondary))", fontSize: 12 }} />
                      <Tooltip
                        contentStyle={{
                          borderRadius: "8px",
                          border: "1px solid rgb(var(--color-border))",
                          backgroundColor: "rgb(var(--color-surface))",
                          fontSize: "12px",
                        }}
                      />
                      <Bar dataKey="conversations" name="Conversations" fill="rgb(var(--color-primary))" radius={[4, 4, 0, 0]} />
                      <Bar dataKey="leads" name="Leads" fill="rgb(var(--color-ink-secondary))" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </Card>
          </div>

          {/* Breakdown row */}
          <div className="grid gap-6 lg:grid-cols-3">
            <Card>
              <BarList
                title="How conversations ended"
                rows={Object.entries(o.outcomes).map(([k, v]) => ({
                  label: k === "in_progress" ? "In progress" : label(k),
                  value: v,
                }))}
              />
            </Card>
            <Card>
              <BarList
                title="Where they happened"
                rows={Object.entries(o.channels).map(([k, v]) => ({
                  label: CHANNEL_LABEL[k] ?? k,
                  value: v,
                }))}
              />
            </Card>
            <Card>
              <BarList
                title="Ratings"
                empty="No ratings yet."
                rows={[5, 4, 3, 2, 1]
                  .map((s) => ({ label: `${s} ${s === 1 ? "star" : "stars"}`, value: o.ratings[String(s)] ?? 0 }))
                  .filter((r) => r.value > 0)}
              />
            </Card>
          </div>

          {/* Questions card with frequency bars matching Analytics design */}
          <Card title="Questions">
            <Tabs
              tabs={[
                { id: "top", label: "Most asked" },
                { id: "unanswered", label: "Could not answer" },
              ]}
              value={kind}
              onChange={setKind}
              className="mb-3"
            />
            {questions.error != null ? (
              <ErrorNote error={questions.error} />
            ) : !questions.data ? (
              <Skeleton className="h-36 w-full" />
            ) : questions.data.results.length === 0 ? (
              <p className="text-sm text-ink-secondary">
                {kind === "top" ? "No questions in this period." : "Every question was answered from your knowledge. Nice."}
              </p>
            ) : (
              <ol className="divide-y divide-border">
                {questions.data.results.map((r) => (
                  <li key={r.question} className="grid items-center gap-3 py-3 text-sm sm:grid-cols-[minmax(0,1fr)_12rem]">
                    <div className="min-w-0">
                      <div className="truncate font-medium text-ink">{r.question}</div>
                      <div className="text-xs text-ink-muted">
                        Last asked {when(r.last_asked)} · {r.agents.join(", ")}
                      </div>
                    </div>
                    <div className="flex items-center gap-3">
                      <span className="w-8 text-right text-xs font-semibold tabular-nums text-ink">{r.count}x</span>
                      <ProgressBar
                        value={r.count}
                        max={maxQCount}
                        tone={kind === "unanswered" ? "danger" : "primary"}
                        label={`${r.count} times`}
                        className="h-2 flex-1"
                      />
                    </div>
                  </li>
                ))}
              </ol>
            )}
            {kind === "unanswered" && (
              <p className="text-xs text-ink-secondary">Add these answers to a knowledge base to close the gaps.</p>
            )}
          </Card>

          {/* By agent table */}
          <Card title="By agent" padded={false}>
            {byAgent.data && byAgent.data.agents.length === 0 ? (
              <p className="px-6 pb-6 text-sm text-ink-secondary">No activity in this period.</p>
            ) : (
              <Table className="rounded-none border-x-0 border-b-0 shadow-none" label="Performance by agent">
                <THead>
                  <TR className="hover:bg-transparent">
                    <TH>Agent</TH>
                    <TH>Conversations</TH>
                    <TH>Leads</TH>
                    <TH>Handed over</TH>
                    <TH>Solved</TH>
                    <TH>Unanswered</TH>
                    <TH>Rating</TH>
                  </TR>
                </THead>
                <TBody>
                  {(byAgent.data?.agents ?? []).map((a) => (
                    <TR key={a.agent}>
                      <TD className="font-medium">{a.agent_name}</TD>
                      <TD className="tabular-nums">{a.conversations}</TD>
                      <TD className="tabular-nums">{a.leads}</TD>
                      <TD className="tabular-nums">{a.handoffs}</TD>
                      <TD>{pct(a.resolution_rate)}</TD>
                      <TD>{pct(a.unanswered_rate)}</TD>
                      <TD>{a.average_rating ?? "—"}</TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            )}
          </Card>
        </div>
      )}
    </div>
  );
}
