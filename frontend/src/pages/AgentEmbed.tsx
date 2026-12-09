import { ArrowLeft, Check, Copy, Globe, KeyRound, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError, api } from "../api/client";
import type { Agent, AgentStatus, EmbedInfo } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { ConfirmDialog } from "../components/Modal";
import {
  Alert,
  Badge,
  Button,
  Card,
  ErrorNote,
  PageHeader,
  Skeleton,
  StatusBadge,
  Switch,
  Tabs,
} from "../components/ui";
import { cn } from "../lib/cn";
import { can } from "../lib/roles";
import { useToast } from "../lib/toast";
import { useResource } from "../lib/useResource";

type PlatformTab = "html" | "wordpress" | "shopify" | "react";

const PLATFORM_TABS: { id: PlatformTab; label: string }[] = [
  { id: "html", label: "HTML" },
  { id: "wordpress", label: "WordPress" },
  { id: "shopify", label: "Shopify" },
  { id: "react", label: "React" },
];

const STATUS_OPTIONS: { status: AgentStatus; label: string; action?: "test" | "publish" | "pause"; adminOnly?: boolean }[] = [
  { status: "draft", label: "Draft" },
  { status: "testing", label: "Testing", action: "test" },
  { status: "published", label: "Published", action: "publish", adminOnly: true },
  { status: "paused", label: "Paused", action: "pause", adminOnly: true },
];

function snippetFor(tab: PlatformTab, info: EmbedInfo): string {
  if (tab === "html") return info.snippet;
  if (tab === "wordpress") {
    return `<!-- Paste in Appearance → Theme File Editor → footer.php (or WPCode Footer) -->\n${info.snippet}`;
  }
  if (tab === "shopify") {
    return `<!-- Paste in Online Store → Themes → Edit code → layout/theme.liquid before </body> -->\n${info.snippet}`;
  }
  return `import { useEffect } from "react";

export function AgentHubWidget() {
  useEffect(() => {
    const script = document.createElement("script");
    script.src = "${info.script_url}";
    script.dataset.agent = "${info.public_key}";
    script.async = true;
    document.body.appendChild(script);
    return () => { script.remove(); };
  }, []);
  return null;
}`;
}

function stepTwoCopy(tab: PlatformTab): string {
  if (tab === "wordpress") return "In WordPress, open Appearance → Theme File Editor → footer.php (or WPCode) and paste the snippet before </body>.";
  if (tab === "shopify") return "In Shopify Admin, open Online Store → Themes → Edit code → theme.liquid and paste the snippet before </body>.";
  if (tab === "react") return "Drop <AgentHubWidget /> into your root App layout so it loads once across your app.";
  return "Paste the code into the <head> or just before the closing </body> tag of your website's HTML.";
}

export default function AgentEmbed() {
  const { id } = useParams();
  const { active } = useAuth();
  const toast = useToast();
  const agent = useResource<Agent>(`agents/${id}/`);
  const info = useResource<EmbedInfo>(`agents/${id}/embed/`);

  const [tab, setTab] = useState<PlatformTab>("html");
  const [copied, setCopied] = useState(false);
  const [rotating, setRotating] = useState(false);
  const [busy, setBusy] = useState(false);
  const [statusBusy, setStatusBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const isAdmin = can(active?.role, "admin");
  const isMember = can(active?.role, "member");

  async function copy(text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      toast("success", "Copied! Paste it into your website to go live.");
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      toast("error", "Your browser blocked copying. Select the code and copy it by hand.");
    }
  }

  async function transition(action: "test" | "publish" | "pause", successMsg: string) {
    setStatusBusy(true);
    setError(null);
    try {
      const updated = await api<Agent>(`agents/${id}/${action}/`, { method: "POST" });
      agent.setData(updated);
      toast("success", successMsg);
      await info.reload();
    } catch (e) {
      setError(e);
      toast("error", e instanceof ApiError ? e.message : "Could not change agent status.");
    } finally {
      setStatusBusy(false);
    }
  }

  async function rotate() {
    setBusy(true);
    setError(null);
    try {
      await api(`agents/${id}/rotate-key/`, { method: "POST" });
      setRotating(false);
      toast("success", "New code created. Replace the old one on your website.");
      await info.reload();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  if ((info.loading && !info.data) || (agent.loading && !agent.data)) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-4 w-32" />
        <Skeleton className="h-8 w-56" />
        <div className="grid gap-6 lg:grid-cols-[280px_minmax(0,1fr)]">
          <Skeleton className="h-64 w-full" />
          <Skeleton className="h-80 w-full" />
        </div>
      </div>
    );
  }
  if (info.error != null) return <ErrorNote error={info.error} />;
  const i = info.data;
  const a = agent.data;
  if (!i || !a) return null;

  const code = snippetFor(tab, i);
  const isPublished = a.status === "published";

  return (
    <div className="space-y-6">
      <Link to={`/agents/${a.id}`} className="inline-flex items-center gap-1.5 text-sm font-medium text-ink-secondary hover:text-ink">
        <ArrowLeft className="size-4" aria-hidden />
        Back to {a.name}
      </Link>

      <PageHeader
        title="Publish & Embed"
        subtitle={`Control whether ${a.name} is live and add it to your site with one snippet.`}
        actions={<StatusBadge status={a.status} />}
      />

      {i.notes.map((n) => (
        <Alert key={n} kind="info">
          {n}
        </Alert>
      ))}
      {error != null && !rotating && <ErrorNote error={error} />}

      <div className="grid items-start gap-6 lg:grid-cols-[280px_minmax(0,1fr)]">
        {/* Left column: Agent Status card matching the Publish & Embed design */}
        <Card title="Agent Status">
          <div className="space-y-1">
            {STATUS_OPTIONS.map((opt) => {
              const current = a.status === opt.status;
              const disabled =
                current ||
                statusBusy ||
                !opt.action ||
                a.status === "archived" ||
                (opt.adminOnly ? !isAdmin : !isMember) ||
                (opt.action === "test" && a.status === "published") ||
                (opt.action === "pause" && a.status !== "published");

              return (
                <button
                  key={opt.status}
                  type="button"
                  disabled={disabled}
                  onClick={() => {
                    if (opt.action === "test") void transition("test", "Agent moved to Testing.");
                    if (opt.action === "publish") void transition("publish", "Agent is now Published and live.");
                    if (opt.action === "pause") void transition("pause", "Agent paused.");
                  }}
                  className={cn(
                    "flex w-full items-center justify-between rounded-control px-3 py-2 text-left text-sm transition-colors",
                    current
                      ? "bg-surface-muted font-semibold text-ink"
                      : disabled
                        ? "cursor-default text-ink-muted"
                        : "text-ink-secondary hover:bg-surface-muted/60 hover:text-ink",
                  )}
                >
                  <span>{opt.label}</span>
                  {current && <StatusBadge status={opt.status} />}
                </button>
              );
            })}
          </div>

          <div className="border-t border-border pt-4">
            <Switch
              label="Publish Agent"
              hint={isPublished ? "Visible to visitors on your site." : "Turn on when ready to go live."}
              checked={isPublished}
              disabled={statusBusy || !isAdmin || a.status === "archived"}
              onCheckedChange={(next) => {
                if (next) void transition("publish", "Agent is now Published and live.");
                else void transition("pause", "Agent paused.");
              }}
            />
          </div>
        </Card>

        {/* Right column: Installation Code + 3-step guide + Domain security */}
        <div className="space-y-6">
          <Card title="Installation Code">
            <Tabs tabs={PLATFORM_TABS} value={tab} onChange={setTab} className="mb-4" />

            <div className="relative overflow-hidden rounded-card bg-code text-code-text shadow-sm">
              <div className="flex justify-end border-b border-ink-secondary/20 px-4 py-2.5">
                <Button type="button" size="sm" onClick={() => void copy(code)}>
                  {copied ? <Check aria-hidden /> : <Copy aria-hidden />}
                  {copied ? "Copied" : "Copy code"}
                </Button>
              </div>
              <pre
                aria-label="Embed code"
                className="overflow-x-auto p-4 font-mono text-xs leading-relaxed sm:text-[13px]"
              >
                <code>{code}</code>
              </pre>
            </div>
          </Card>

          <Card title="How to add it to your site">
            <ol className="space-y-3.5 text-sm text-ink-secondary">
              {[
                "Copy your unique agent code above.",
                stepTwoCopy(tab),
                isPublished
                  ? "Reload your site — your AI agent will appear instantly in the corner."
                  : "Toggle Publish Agent on the left — your AI agent will appear instantly on your site.",
              ].map((stepText, idx) => (
                <li key={idx} className="flex items-start gap-3">
                  <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-surface-muted text-xs font-semibold text-ink">
                    {idx + 1}
                  </span>
                  <span className="pt-0.5 leading-relaxed text-ink">{stepText}</span>
                </li>
              ))}
            </ol>
          </Card>

          <div className="grid gap-6 md:grid-cols-2">
            <Card
              title={
                <span className="inline-flex items-center gap-2">
                  <Globe className="size-4 text-primary" aria-hidden />
                  Allowed domains
                </span>
              }
            >
              {i.allowed_domains.length === 0 ? (
                <p className="text-sm text-ink-secondary">
                  Any website can use this code.{" "}
                  <Link className="font-medium text-primary-text hover:underline" to={`/websites/${a.website}`}>
                    Add your domains
                  </Link>{" "}
                  so no one else can embed your agent.
                </p>
              ) : (
                <ul className="flex flex-wrap gap-2">
                  {i.allowed_domains.map((d) => (
                    <li key={d}>
                      <Badge tone="indigo">
                        <ShieldCheck className="size-3" aria-hidden />
                        {d}
                      </Badge>
                    </li>
                  ))}
                </ul>
              )}
            </Card>

            {isAdmin && (
              <Card
                title={
                  <span className="inline-flex items-center gap-2">
                    <KeyRound className="size-4 text-ink-muted" aria-hidden />
                    Rotate embed key
                  </span>
                }
              >
                <p className="text-sm text-ink-secondary">
                  If your embed key was exposed, generate a new one. The old snippet stops working immediately.
                </p>
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => {
                    setError(null);
                    setRotating(true);
                  }}
                >
                  Create a new code
                </Button>
              </Card>
            )}
          </div>
        </div>
      </div>

      {rotating && (
        <ConfirmDialog
          title="Create a new code?"
          confirmLabel="Create new code"
          busy={busy}
          error={error != null ? <ErrorNote error={error} /> : null}
          onConfirm={rotate}
          onClose={() => setRotating(false)}
          message={
            <p>
              Chat bubbles using the old code will stop appearing on your website until you replace it with the new snippet.
            </p>
          }
        />
      )}
    </div>
  );
}
