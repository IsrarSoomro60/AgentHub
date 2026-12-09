import type { LucideIcon } from "lucide-react";
import { Inbox } from "lucide-react";
import type { HTMLAttributes, ReactNode, TdHTMLAttributes, ThHTMLAttributes } from "react";
import { cn } from "../../lib/cn";

// ------------------------------------------------------------------------------------------------------------ Card
export function Card({ title, description, actions, children, className, bodyClassName, padded = true }: {
  title?: ReactNode; description?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; bodyClassName?: string; padded?: boolean;
}) {
  return (
    <section className={cn("rounded-card border border-border bg-surface shadow-card", padded && "p-5 sm:p-6", className)}>
      {(title || actions) && (
        <div className={cn("mb-4 flex flex-wrap items-start justify-between gap-3", !padded && "px-5 pt-5 sm:px-6")}>
          <div className="min-w-0">
            {title && <h2 className="text-base font-semibold text-ink">{title}</h2>}
            {description && <p className="mt-0.5 text-sm text-ink-secondary">{description}</p>}
          </div>
          {actions && <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div>}
        </div>
      )}
      <div className={cn("space-y-4", bodyClassName)}>{children}</div>
    </section>
  );
}

export function PageHeader({ title, subtitle, actions, eyebrow }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode; eyebrow?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        {eyebrow && <div className="mb-1">{eyebrow}</div>}
        <h1 className="text-2xl font-semibold tracking-tight text-ink sm:text-[28px] sm:leading-9">{title}</h1>
        {subtitle && <p className="mt-1 max-w-2xl text-sm text-ink-secondary">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

// ----------------------------------------------------------------------------------------------------------- Badge
const BADGE = {
  green: "bg-success-soft text-success-text ring-success/20",
  amber: "bg-warning-soft text-warning-text ring-warning/20",
  red: "bg-danger-soft text-danger-text ring-danger/20",
  blue: "bg-info-soft text-info-text ring-info/20",
  indigo: "bg-primary-soft text-primary-text ring-primary/20",
  slate: "bg-neutral-soft text-neutral-text ring-border-strong/60",
} as const;
export type BadgeTone = keyof typeof BADGE;

export function Badge({ tone = "slate", dot, children, className }: { tone?: BadgeTone; dot?: boolean; children: ReactNode; className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ring-inset", BADGE[tone], className)}>
      {dot && <span className="size-1.5 rounded-full bg-current" aria-hidden />}
      {children}
    </span>
  );
}

/**
 * One place that decides the colour of every status in the product:
 * green = live/ready, amber = in progress/testing, red = failed, grey = draft/paused.
 */
const STATUS: Record<string, { tone: BadgeTone; label: string }> = {
  published: { tone: "green", label: "Published" },
  ready: { tone: "green", label: "Ready" },
  indexed: { tone: "green", label: "Ready" },
  active: { tone: "green", label: "Active" },
  resolved: { tone: "green", label: "Solved" },
  testing: { tone: "amber", label: "Testing" },
  processing: { tone: "amber", label: "Indexing" },
  indexing: { tone: "amber", label: "Indexing" },
  pending: { tone: "amber", label: "Waiting" },
  failed: { tone: "red", label: "Failed" },
  error: { tone: "red", label: "Error" },
  draft: { tone: "slate", label: "Draft" },
  paused: { tone: "slate", label: "Paused" },
  archived: { tone: "slate", label: "Archived" },
};
export function statusTone(status: string): BadgeTone {
  return STATUS[status]?.tone ?? "slate";
}
export function StatusBadge({ status, label, className }: { status: string; label?: ReactNode; className?: string }) {
  const s = STATUS[status] ?? { tone: "slate" as const, label: status.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase()) };
  return <Badge tone={s.tone} dot className={className}>{label ?? s.label}</Badge>;
}

// ------------------------------------------------------------------------------------------------------ Empty state
/** Friendly illustration: the icon sits on soft concentric shapes in the brand colour. Purely decorative. */
export function EmptyIllustration({ icon: Icon = Inbox, className }: { icon?: LucideIcon; className?: string }) {
  return (
    <div className={cn("relative mx-auto size-28", className)} aria-hidden>
      <svg viewBox="0 0 112 112" className="absolute inset-0 size-full">
        <circle cx="56" cy="56" r="54" className="fill-primary-soft" />
        <circle cx="56" cy="56" r="38" className="fill-surface" />
        <rect x="14" y="20" width="14" height="10" rx="3" className="fill-primary-muted" />
        <rect x="86" y="78" width="16" height="10" rx="3" className="fill-primary-muted" />
        <circle cx="92" cy="28" r="4" className="fill-primary/40" />
        <circle cx="20" cy="86" r="3" className="fill-primary/30" />
      </svg>
      <div className="absolute inset-0 flex items-center justify-center">
        <div className="flex size-14 items-center justify-center rounded-2xl bg-primary text-primary-foreground shadow-lg shadow-primary/30">
          <Icon className="size-7" strokeWidth={1.75} />
        </div>
      </div>
    </div>
  );
}

export function EmptyState({ title, text, action, secondaryAction, icon, className, compact }: {
  title: string; text?: ReactNode; action?: ReactNode; secondaryAction?: ReactNode; icon?: LucideIcon; className?: string; compact?: boolean;
}) {
  return (
    <div className={cn("rounded-card border border-dashed border-border-strong bg-surface text-center", compact ? "px-6 py-8" : "px-6 py-12", className)}>
      {!compact && <EmptyIllustration icon={icon} className="mb-5" />}
      <h2 className="text-base font-semibold text-ink">{title}</h2>
      {text && <p className="mx-auto mt-1.5 max-w-md text-sm text-ink-secondary">{text}</p>}
      {(action || secondaryAction) && <div className="mt-5 flex flex-wrap items-center justify-center gap-2">{action}{secondaryAction}</div>}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------------------ Table
export function Table({ children, className, label }: { children: ReactNode; className?: string; label?: string }) {
  return (
    <div className={cn("overflow-hidden rounded-card border border-border bg-surface shadow-card", className)}>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[640px] border-collapse text-left text-sm" aria-label={label}>{children}</table>
      </div>
    </div>
  );
}
export const THead = ({ children }: { children: ReactNode }) => <thead className="border-b border-border bg-surface-muted/60">{children}</thead>;
export const TBody = ({ children }: { children: ReactNode }) => <tbody className="divide-y divide-border">{children}</tbody>;
export function TR({ className, ...props }: HTMLAttributes<HTMLTableRowElement>) {
  return <tr className={cn("transition-colors hover:bg-surface-muted/50", className)} {...props} />;
}
export function TH({ className, ...props }: ThHTMLAttributes<HTMLTableCellElement>) {
  return <th scope="col" className={cn("whitespace-nowrap px-4 py-3 text-xs font-semibold text-ink-secondary", className)} {...props} />;
}
export function TD({ className, ...props }: TdHTMLAttributes<HTMLTableCellElement>) {
  return <td className={cn("px-4 py-3.5 align-middle text-ink", className)} {...props} />;
}

// ------------------------------------------------------------------------------------------------------- Navigation
export function Pagination({ page, count, pageSize = 20, onPage }: { page: number; count: number; pageSize?: number; onPage: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(count / pageSize));
  if (pages <= 1) return null;
  return (
    <nav aria-label="Pagination" className="mt-4 flex flex-wrap items-center justify-between gap-3 text-sm text-ink-secondary">
      <span>Page {page} of {pages} ({count} items)</span>
      <div className="flex gap-2">
        <button className="btn-secondary h-9" disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</button>
        <button className="btn-secondary h-9" disabled={page >= pages} onClick={() => onPage(page + 1)}>Next</button>
      </div>
    </nav>
  );
}

export function Tabs<T extends string>({ tabs, value, onChange, className }: { tabs: { id: T; label: string; count?: number }[]; value: T; onChange: (t: T) => void; className?: string }) {
  return (
    <div role="tablist" className={cn("mb-6 flex gap-1 overflow-x-auto border-b border-border", className)}>
      {tabs.map((t) => {
        const on = value === t.id;
        return (
          <button
            key={t.id}
            role="tab"
            type="button"
            aria-selected={on}
            onClick={() => onChange(t.id)}
            className={cn(
              "-mb-px inline-flex items-center gap-2 whitespace-nowrap border-b-2 px-3 py-2.5 text-sm font-medium transition-colors focus-visible:ring-offset-0",
              on ? "border-primary text-primary-text" : "border-transparent text-ink-secondary hover:border-border-strong hover:text-ink",
            )}
          >
            {t.label}
            {t.count != null && <span className={cn("rounded-full px-1.5 text-xs", on ? "bg-primary-soft" : "bg-surface-muted")}>{t.count}</span>}
          </button>
        );
      })}
    </div>
  );
}

// ----------------------------------------------------------------------------------------------------------- Avatar
const AVATAR_TONES = [
  "bg-primary-soft text-primary-text", "bg-success-soft text-success-text", "bg-warning-soft text-warning-text",
  "bg-info-soft text-info-text", "bg-danger-soft text-danger-text", "bg-neutral-soft text-neutral-text",
];
export function initials(name: string) {
  const parts = name.replace(/@.*/, "").split(/[\s._-]+/).filter(Boolean);
  return ((parts[0]?.[0] ?? "?") + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase();
}
/** Initials avatar with a stable colour per name (the backend stores no photos). */
export function Avatar({ name, size = "md", className }: { name: string; size?: "sm" | "md" | "lg"; className?: string }) {
  const hash = [...name].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7);
  const dim = { sm: "size-7 text-[11px]", md: "size-9 text-xs", lg: "size-16 text-lg" }[size];
  return (
    <span aria-hidden className={cn("inline-flex shrink-0 select-none items-center justify-center rounded-full font-semibold", dim, AVATAR_TONES[hash % AVATAR_TONES.length], className)}>
      {initials(name || "?")}
    </span>
  );
}

/** Icon in a soft rounded square, as used on stat cards and add-source cards. */
export function IconTile({ icon: Icon, tone = "primary", className }: { icon: LucideIcon; tone?: "primary" | "neutral" | "success" | "warning" | "danger"; className?: string }) {
  const t = {
    primary: "bg-primary-soft text-primary-text", neutral: "bg-surface-muted text-ink-secondary", success: "bg-success-soft text-success-text",
    warning: "bg-warning-soft text-warning-text", danger: "bg-danger-soft text-danger-text",
  }[tone];
  return <span aria-hidden className={cn("inline-flex size-10 shrink-0 items-center justify-center rounded-control", t, className)}><Icon className="size-5" strokeWidth={1.75} /></span>;
}
