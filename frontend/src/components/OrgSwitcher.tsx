import { Building2, ChevronDown } from "lucide-react";
import { useAuth } from "../auth/AuthContext";

/** Only people who belong to several organizations get a choice; everyone else sees a compact workspace pill. */
export default function OrgSwitcher() {
  const { memberships, active, switchOrganization } = useAuth();
  if (!active) {
    return (
      <div className="flex items-center gap-2 rounded-control bg-surface-muted px-2.5 py-2 text-xs text-ink-secondary">
        <Building2 className="size-3.5 shrink-0 text-ink-muted" aria-hidden />
        <span>No organization</span>
      </div>
    );
  }

  if (memberships.length < 2) {
    return (
      <div className="flex items-center gap-2.5 rounded-control border border-border bg-background/70 px-2.5 py-2">
        <span className="flex size-6 shrink-0 items-center justify-center rounded-md bg-primary-soft text-xs font-semibold text-primary-text" aria-hidden>
          {active.organization.name.slice(0, 1).toUpperCase()}
        </span>
        <div className="min-w-0 flex-1">
          <div className="truncate text-xs font-semibold text-ink">{active.organization.name}</div>
          <div className="truncate text-[11px] capitalize text-ink-secondary">{active.role}</div>
        </div>
      </div>
    );
  }

  return (
    <label className="block">
      <span className="sr-only">Organization</span>
      <div className="relative">
        <Building2 className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-ink-muted" aria-hidden />
        <select
          aria-label="Organization"
          className="h-9 w-full appearance-none rounded-control border border-border bg-background/70 pl-8 pr-8 text-xs font-medium text-ink transition-colors hover:border-border-strong focus:border-primary focus:outline-none focus:ring-2 focus:ring-primary/20"
          value={active.organization.id}
          onChange={(e) => switchOrganization(e.target.value)}
        >
          {memberships.map((m) => (
            <option key={m.organization.id} value={m.organization.id}>
              {m.organization.name} ({m.role})
            </option>
          ))}
        </select>
        <ChevronDown className="pointer-events-none absolute right-2.5 top-1/2 size-3.5 -translate-y-1/2 text-ink-muted" aria-hidden />
      </div>
    </label>
  );
}
