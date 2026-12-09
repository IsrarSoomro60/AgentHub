import { AlertCircle, CheckCircle2, Info, TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";
import { ApiError } from "../../api/client";
import { cn } from "../../lib/cn";

type AlertKind = "error" | "success" | "info" | "warning";
const ALERT: Record<AlertKind, { box: string; icon: typeof Info }> = {
  error: { box: "border-danger/25 bg-danger-soft/60 text-danger-text", icon: AlertCircle },
  success: { box: "border-success/25 bg-success-soft/60 text-success-text", icon: CheckCircle2 },
  info: { box: "border-info/25 bg-info-soft/60 text-info-text", icon: Info },
  warning: { box: "border-warning/30 bg-warning-soft/60 text-warning-text", icon: TriangleAlert },
};

export function Alert({ kind = "error", title, children, className }: { kind?: AlertKind; title?: ReactNode; children: ReactNode; className?: string }) {
  const { box, icon: Icon } = ALERT[kind];
  return (
    <div role={kind === "error" ? "alert" : "status"} className={cn("flex gap-2.5 rounded-control border px-3.5 py-3 text-sm", box, className)}>
      <Icon className="mt-0.5 size-4 shrink-0" aria-hidden />
      <div className="min-w-0 flex-1 leading-relaxed">
        {title && <p className="font-semibold">{title}</p>}
        {children}
      </div>
    </div>
  );
}

/** Turns a failed request into a sentence that tells the person what to do next. */
export function errorHint(error: unknown): string | null {
  if (!(error instanceof ApiError)) return "We couldn't reach the server. Check your internet connection, then try again.";
  if (error.status === 403) return "Your role in this workspace doesn't allow this. Ask an owner or admin to do it, or to change your role.";
  if (error.status === 404) return "It may have been deleted or moved. Go back and refresh the list.";
  if (error.status === 429) return `You're going a bit fast. Wait ${error.retryAfter ? `${error.retryAfter} seconds` : "a moment"} and try again.`;
  if (error.status >= 500) return "This is a problem on our side, not something you did. Try again in a minute.";
  return null;
}

/** Shows a request error: the server's message, a hint on how to fix it, and a reference id for support. */
export function ErrorNote({ error, className }: { error: unknown; className?: string }) {
  if (!error) return null;
  const e = error instanceof ApiError ? error : null;
  const hint = errorHint(error);
  return (
    <Alert className={className}>
      {e ? e.message : "Something went wrong."}
      {hint && <span className="mt-0.5 block opacity-90">{hint}</span>}
      {e?.requestId && e.status >= 500 && <span className="mt-1 block text-xs opacity-75">Reference: {e.requestId}</span>}
    </Alert>
  );
}

export function Spinner({ label = "Loading", className }: { label?: string; className?: string }) {
  return (
    <div role="status" className={cn("flex items-center justify-center gap-2 py-10 text-sm text-ink-secondary", className)}>
      <span className="size-5 animate-spin rounded-full border-2 border-primary border-t-transparent" aria-hidden />
      {label}
    </div>
  );
}

/** Grey placeholder block with a soft shimmer, shown while data loads. */
export function Skeleton({ className }: { className?: string }) {
  return (
    <div aria-hidden className={cn("relative overflow-hidden rounded-control bg-surface-muted", className)}>
      <div className="absolute inset-0 -translate-x-full animate-shimmer bg-gradient-to-r from-transparent via-surface/70 to-transparent" />
    </div>
  );
}

export function SkeletonText({ lines = 3, className }: { lines?: number; className?: string }) {
  return (
    <div className={cn("space-y-2", className)} aria-hidden>
      {Array.from({ length: lines }, (_, i) => <Skeleton key={i} className={cn("h-3.5", i === lines - 1 ? "w-3/5" : "w-full")} />)}
    </div>
  );
}

/** Loading state for a stat card grid, card or table. Announces "Loading" once for screen readers. */
export function SkeletonCards({ count = 4 }: { count?: number }) {
  return (
    <div role="status" aria-label="Loading" className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
      {Array.from({ length: count }, (_, i) => (
        <div key={i} className="rounded-card border border-border bg-surface p-5 shadow-card">
          <Skeleton className="h-3.5 w-24" />
          <Skeleton className="mt-3 h-7 w-16" />
          <Skeleton className="mt-3 h-3 w-20" />
        </div>
      ))}
    </div>
  );
}

export function SkeletonTable({ rows = 5, columns = 4 }: { rows?: number; columns?: number }) {
  return (
    <div role="status" aria-label="Loading" className="overflow-hidden rounded-card border border-border bg-surface shadow-card">
      <div className="flex gap-6 border-b border-border bg-surface-muted/60 px-4 py-3">
        {Array.from({ length: columns }, (_, i) => <Skeleton key={i} className="h-3 flex-1" />)}
      </div>
      {Array.from({ length: rows }, (_, r) => (
        <div key={r} className="flex items-center gap-6 border-b border-border px-4 py-4 last:border-0">
          {Array.from({ length: columns }, (_, c) => <Skeleton key={c} className={cn("h-3.5 flex-1", c === 0 && "max-w-[40%]")} />)}
        </div>
      ))}
    </div>
  );
}

export function ProgressBar({ value, max = 100, label, tone = "primary", className }: {
  value: number; max?: number; label: string; tone?: "primary" | "success" | "warning" | "danger"; className?: string;
}) {
  const pct = Math.max(0, Math.min(100, (value / max) * 100));
  const fill = { primary: "bg-primary", success: "bg-success", warning: "bg-warning", danger: "bg-danger" }[tone];
  return (
    <div role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={max} aria-valuenow={value} className={cn("h-2 w-full overflow-hidden rounded-full bg-primary-soft", className)}>
      <div className={cn("h-full rounded-full transition-[width] duration-500 ease-out", fill)} style={{ width: `${pct}%` }} />
    </div>
  );
}
