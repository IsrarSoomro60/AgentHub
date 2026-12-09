import {
  ArrowLeft,
  Bot,
  ChevronDown,
  FileText,
  Globe,
  Mic,
  PanelRightOpen,
  RotateCcw,
  Send,
  Terminal,
  X,
} from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { Agent, ChatMessage, ChatReply, ChatSource, ConversationDetail } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { Alert, Badge, Button, ErrorNote, Skeleton, StatusBadge } from "../components/ui";
import { cn } from "../lib/cn";
import { can } from "../lib/roles";
import { useResource } from "../lib/useResource";

interface Turn {
  role: "user" | "assistant";
  text: string;
  sources?: ChatSource[];
}

interface LogEntry {
  time: string;
  text: string;
}

const nowTime = () =>
  new Date().toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" });

export default function AgentPlayground() {
  const { id } = useParams();
  const { active } = useAuth();
  const agent = useResource<Agent>(`agents/${id}/`);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [conversation, setConversation] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [handedOff, setHandedOff] = useState(false);

  // Debug panel state
  const [debugOpen, setDebugOpen] = useState(true);
  const [lastLatencyMs, setLastLatencyMs] = useState<number | null>(null);
  const [totalTokens, setTotalTokens] = useState<number | null>(null);
  const [logs, setLogs] = useState<LogEntry[]>([{ time: nowTime(), text: "Agent playground initialized." }]);

  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    end.current?.scrollIntoView?.({ block: "end" });
  }, [turns, busy]);

  const a = agent.data;
  const allowed = can(active?.role, "member");

  function addLog(entry: string) {
    setLogs((prev) => [...prev.slice(-19), { time: nowTime(), text: entry }]);
  }

  function restart() {
    setTurns([]);
    setConversation(null);
    setHandedOff(false);
    setError(null);
    setLastLatencyMs(null);
    setTotalTokens(null);
    setLogs([{ time: nowTime(), text: "Started a fresh test conversation." }]);
  }

  async function send(message: string) {
    const clean = message.trim();
    if (!clean || busy || handedOff) return;
    setBusy(true);
    setError(null);
    setText("");
    setTurns((t) => [...t, { role: "user", text: clean }]);
    addLog("Sending message to agent…");
    const startedAt = performance.now();

    try {
      const r = await api<ChatReply>(`agents/${id}/chat/`, {
        method: "POST",
        body: { message: clean, ...(conversation ? { conversation_id: conversation } : {}) },
      });
      const elapsed = Math.max(1, Math.round(performance.now() - startedAt));
      setLastLatencyMs(elapsed);
      setConversation(r.conversation_id);
      setTurns((t) => [...t, { role: "assistant", text: (r.reply as ChatMessage).content, sources: r.sources }]);
      if (r.sources?.length) {
        addLog(`Retrieved ${r.sources.length} knowledge source${r.sources.length === 1 ? "" : "s"}.`);
      }
      addLog(`Response complete in ${elapsed}ms.`);
      if (r.handoff) {
        setHandedOff(true);
        addLog("Triggered handoff to a human.");
      }

      // TODO: Once ChatReply includes token_usage directly, read it from the reply instead of fetching conversation detail.
      api<ConversationDetail>(`conversations/${r.conversation_id}/`)
        .then((conv) => {
          if (typeof conv.total_tokens === "number") setTotalTokens(conv.total_tokens);
        })
        .catch(() => {
          // Optional enhancement; ignore if unavailable.
        });
    } catch (e) {
      setError(e);
      setText(clean); // keep what the person typed so nothing is lost
      setTurns((t) => t.slice(0, -1));
      addLog("Request failed.");
    } finally {
      setBusy(false);
    }
  }

  const submit = (e: FormEvent) => {
    e.preventDefault();
    void send(text);
  };

  if (agent.loading && !a) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-4 w-32" />
        <Skeleton className="h-20 w-full" />
        <Skeleton className="h-[28rem] w-full" />
      </div>
    );
  }
  if (agent.error != null) return <ErrorNote error={agent.error} />;
  if (!a) return null;

  const suggestions = a.widget_config.suggested_questions ?? [];
  const supportsVoice = a.agent_type === "voice" || a.agent_type === "conversational";
  const allSources: ChatSource[] = [];
  const seenSource = new Set<string>();
  for (const t of turns) {
    for (const s of t.sources ?? []) {
      const key = s.source_id || s.chunk_id;
      if (!seenSource.has(key)) {
        seenSource.add(key);
        allSources.push(s);
      }
    }
  }

  return (
    <div className="space-y-4">
      <Link to={`/agents/${a.id}`} className="inline-flex items-center gap-1.5 text-sm font-medium text-ink-secondary hover:text-ink">
        <ArrowLeft className="size-4" aria-hidden />
        Back to {a.name}
      </Link>

      <div className={cn("grid items-start gap-6", debugOpen && "lg:grid-cols-[minmax(0,1fr)_320px]")}>
        {/* Main chat column */}
        <div className="space-y-4">
          {/* Header bar matching the Playground design */}
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-border bg-surface px-5 py-4 shadow-card">
            <div className="flex min-w-0 items-center gap-3">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2.5">
                  <h1 className="truncate text-lg font-semibold text-ink">{a.name}</h1>
                  <StatusBadge status={a.status} />
                </div>
                <p className="mt-0.5 text-xs text-ink-secondary">
                  Test chat · {a.website_name} (not counted as customer traffic)
                </p>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {supportsVoice && (
                <Button asChild variant="outline" size="sm">
                  <Link to={`/agents/${a.id}/call`}>
                    <Mic aria-hidden />
                    Test Voice
                  </Link>
                </Button>
              )}
              <Button variant="secondary" size="sm" onClick={restart} disabled={busy}>
                <RotateCcw aria-hidden />
                New conversation
              </Button>
              <Button asChild size="sm">
                <Link to={`/agents/${a.id}/embed`}>Publish</Link>
              </Button>
              {!debugOpen && (
                <Button variant="ghost" size="icon-sm" aria-label="Show debug info" onClick={() => setDebugOpen(true)}>
                  <PanelRightOpen />
                </Button>
              )}
            </div>
          </div>

          {!allowed && <Alert kind="info">Viewers cannot test agents because every answer uses AI credit.</Alert>}
          {a.status === "archived" && <Alert kind="info">This agent is archived. Restore it to test it.</Alert>}
          {a.status === "published" && <Alert kind="info">This agent is live. Test chats still use your plan&apos;s AI allowance.</Alert>}

          {/* Chat canvas */}
          <div className="flex h-[30rem] flex-col overflow-hidden rounded-card border border-border bg-surface shadow-card" aria-label="Conversation">
            <div className="flex-1 space-y-4 overflow-y-auto bg-background/40 p-5" role="log" aria-live="polite">
              {turns.length === 0 && (
                <div className="space-y-3">
                  {a.welcome_message && (
                    <div className="flex items-start gap-2.5">
                      <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-primary-soft text-primary-text" aria-hidden>
                        <Bot className="size-4" />
                      </span>
                      <div className="max-w-[80%] rounded-card border border-border bg-surface px-4 py-2.5 text-sm leading-relaxed text-ink shadow-sm">
                        {a.welcome_message}
                      </div>
                    </div>
                  )}
                  {suggestions.length > 0 && (
                    <div className="flex flex-wrap gap-2 pl-10">
                      {suggestions.map((q) => (
                        <button
                          key={q}
                          type="button"
                          className="rounded-control border border-border bg-surface px-3 py-1.5 text-xs font-medium text-ink shadow-sm transition-colors hover:border-primary/40 hover:bg-primary-soft/50 hover:text-primary-text disabled:opacity-50"
                          onClick={() => void send(q)}
                          disabled={!allowed || busy}
                        >
                          {q}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {turns.map((t, i) =>
                t.role === "user" ? (
                  <div key={i} className="flex justify-end">
                    <div className="max-w-[80%] whitespace-pre-wrap rounded-card bg-primary px-4 py-2.5 text-sm leading-relaxed text-primary-foreground shadow-sm">
                      {t.text}
                    </div>
                  </div>
                ) : (
                  <div key={i} className="flex items-start gap-2.5">
                    <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-primary-soft text-primary-text" aria-hidden>
                      <Bot className="size-4" />
                    </span>
                    <div className="max-w-[80%] whitespace-pre-wrap rounded-card border border-border bg-surface px-4 py-2.5 text-sm leading-relaxed text-ink shadow-sm">
                      {t.text}
                      {t.sources && t.sources.length > 0 && (
                        <details className="mt-2.5 border-t border-border/70 pt-2 text-xs text-ink-secondary">
                          <summary className="cursor-pointer font-medium text-primary-text">
                            Answered from {t.sources.length} {t.sources.length === 1 ? "passage" : "passages"}
                          </summary>
                          <ul className="mt-1.5 space-y-1">
                            {t.sources.map((s) => (
                              <li key={s.chunk_id} className="flex items-center justify-between gap-2">
                                <span className="truncate">{s.source_title || "Untitled"}</span>
                                <span className="shrink-0 text-ink-muted">({Math.round(s.score * 100)}% match)</span>
                              </li>
                            ))}
                          </ul>
                        </details>
                      )}
                    </div>
                  </div>
                ),
              )}

              {busy && (
                <div className="flex items-center gap-2.5" role="status">
                  <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-primary-soft text-primary-text" aria-hidden>
                    <Bot className="size-4" />
                  </span>
                  <div className="rounded-card border border-border bg-surface px-4 py-2.5 text-sm text-ink-secondary shadow-sm">
                    {a.name} is typing…
                  </div>
                </div>
              )}
              <div ref={end} />
            </div>

            {handedOff && (
              <div className="border-t border-warning/30 bg-warning-soft/60 px-4 py-2.5 text-sm text-warning-text">
                The agent handed this conversation over to a person.{" "}
                <button type="button" className="font-medium underline" onClick={restart}>
                  Start a new one
                </button>
                .
              </div>
            )}

            <form onSubmit={submit} className="flex items-center gap-2 border-t border-border bg-surface p-3.5">
              <input
                aria-label="Your message"
                className="input flex-1"
                placeholder="Type a question to test your agent..."
                value={text}
                onChange={(e) => setText(e.target.value)}
                disabled={!allowed || a.status === "archived" || handedOff}
                maxLength={4000}
              />
              <Button type="submit" loading={busy} disabled={!text.trim() || !allowed || a.status === "archived" || handedOff}>
                <Send aria-hidden />
                Send
              </Button>
            </form>
          </div>

          {error != null && <ErrorNote error={error} />}
          {conversation && (
            <p className="text-xs text-ink-secondary">
              Test conversation <Badge tone="indigo">{conversation.slice(0, 8)}</Badge> is saved under Conversations.
            </p>
          )}
        </div>

        {/* Right column: Collapsible Debug Info panel matching the Playground design */}
        {debugOpen && (
          <aside className="rounded-card border border-border bg-surface p-5 shadow-card">
            <div className="flex items-center justify-between border-b border-border pb-3">
              <div className="flex items-center gap-2">
                <ChevronDown className="size-4 text-ink-muted" aria-hidden />
                <h2 className="text-sm font-semibold text-ink">Debug Info</h2>
              </div>
              <Button variant="ghost" size="icon-sm" aria-label="Close debug panel" onClick={() => setDebugOpen(false)}>
                <X />
              </Button>
            </div>

            <div className="mt-4 space-y-5 text-sm">
              <div>
                <p className="text-xs font-semibold text-ink">Response Time</p>
                <p className={cn("mt-1 font-mono text-sm font-semibold", lastLatencyMs != null ? "text-success-text" : "text-ink-muted")}>
                  {lastLatencyMs != null ? `${lastLatencyMs}ms` : "—"}
                </p>
              </div>

              <div>
                <p className="text-xs font-semibold text-ink">Token Usage</p>
                <p className="mt-1 text-sm text-ink-secondary">
                  {totalTokens != null ? `${totalTokens.toLocaleString()} tokens` : "—"}
                </p>
              </div>

              <div>
                <p className="text-xs font-semibold text-ink">Knowledge Sources Used</p>
                {allSources.length === 0 ? (
                  <p className="mt-1 text-xs text-ink-muted">No sources retrieved yet.</p>
                ) : (
                  <ul className="mt-2 space-y-2">
                    {allSources.map((s) => (
                      <li key={s.chunk_id} className="flex items-center gap-2 text-xs text-ink-secondary">
                        {s.source_url ? (
                          <Globe className="size-3.5 shrink-0 text-ink-muted" aria-hidden />
                        ) : (
                          <FileText className="size-3.5 shrink-0 text-danger" aria-hidden />
                        )}
                        <span className="truncate font-medium text-ink">{s.source_title || s.source_url || "Source"}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <div>
                <p className="flex items-center gap-1.5 text-xs font-semibold text-ink">
                  <Terminal className="size-3.5 text-ink-muted" aria-hidden />
                  Agent Logs
                </p>
                <ul className="mt-2 max-h-48 space-y-1.5 overflow-y-auto rounded-control bg-background p-2.5 font-mono text-[11px] leading-relaxed text-ink-secondary">
                  {logs.map((entry, idx) => (
                    <li key={idx}>
                      <span className="text-ink-muted">[{entry.time}]</span> {entry.text}
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          </aside>
        )}
      </div>
    </div>
  );
}
