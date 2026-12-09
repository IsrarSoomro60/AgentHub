import {
  Bell,
  BookOpen,
  Bot,
  ChevronDown,
  Contact,
  ExternalLink,
  Globe,
  HelpCircle,
  LayoutGrid,
  LineChart,
  LogOut,
  Menu,
  MessageCircle,
  Search,
  Settings,
  Shield,
  User as UserIcon,
  X,
} from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { api, ApiError } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { cn } from "../lib/cn";
import { BrandMark } from "./BrandMark";
import OrgSwitcher from "./OrgSwitcher";
import {
  Avatar,
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "./ui";

export const NAV = [
  { to: "/", label: "Dashboard", icon: LayoutGrid, end: true },
  { to: "/websites", label: "Websites", icon: Globe },
  { to: "/knowledge", label: "Knowledge", icon: BookOpen },
  { to: "/agents", label: "Agents", icon: Bot },
  { to: "/conversations", label: "Conversations", icon: MessageCircle },
  { to: "/analytics", label: "Analytics", icon: LineChart },
];

function VerifyBanner() {
  const { user } = useAuth();
  const [state, setState] = useState<"idle" | "sending" | "sent" | "failed">("idle");
  const [message, setMessage] = useState("");
  if (!user || user.email_verified) return null;

  async function resend() {
    setState("sending");
    try {
      await api("auth/resend-verification/", { method: "POST" });
      setState("sent");
    } catch (e) {
      setMessage(e instanceof ApiError ? e.message : "Could not send the email.");
      setState("failed");
    }
  }

  return (
    <div role="status" className="border-b border-warning/25 bg-warning-soft/70 px-4 py-2 text-sm text-warning-text sm:px-6">
      Please verify your email address ({user.email}).{" "}
      {state === "sent" ? (
        <span className="font-medium">A new link was sent.</span>
      ) : (
        <button type="button" className="font-medium underline underline-offset-2 hover:opacity-80 disabled:opacity-60" onClick={resend} disabled={state === "sending"}>
          Send the link again
        </button>
      )}
      {state === "failed" && <span className="ml-2 font-medium text-danger-text">{message}</span>}
    </div>
  );
}

export default function Layout() {
  const { user, active, logout } = useAuth();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const { pathname } = useLocation();
  const navigate = useNavigate();

  // Close mobile drawer on route change or Escape key.
  useEffect(() => {
    setDrawerOpen(false);
  }, [pathname]);

  useEffect(() => {
    if (!drawerOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setDrawerOpen(false);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [drawerOpen]);

  // A person with no organization (for example after deleting their only one) can still reach their account and sign out.
  const homeless = !active && !pathname.startsWith("/account") && !pathname.startsWith("/platform");
  const displayName = user?.full_name || user?.email || "Account";
  const shortName = user?.full_name ? user.full_name.split(" ")[0] : user?.email?.split("@")[0] ?? "Account";

  function handleSearch(e: FormEvent) {
    e.preventDefault();
    const q = searchQuery.trim();
    if (!q) return;
    const lower = q.toLowerCase();
    const matchedNav = NAV.find((n) => n.label.toLowerCase().includes(lower));
    if (matchedNav) {
      navigate(matchedNav.to);
    } else if (lower.includes("lead")) {
      navigate("/leads");
    } else if (lower.includes("setting") || lower.includes("team") || lower.includes("key")) {
      navigate("/settings");
    } else {
      navigate(`/conversations?search=${encodeURIComponent(q)}`);
    }
  }

  const navItems = active ? NAV : [];

  const sidebarContent = (
    <div className="flex h-full flex-col bg-surface">
      <div className="flex h-topbar items-center justify-between border-b border-border px-5">
        <Link to="/" className="rounded-control focus-visible:outline-none">
          <BrandMark />
        </Link>
        <Button variant="ghost" size="icon-sm" aria-label="Close navigation" className="md:hidden" onClick={() => setDrawerOpen(false)}>
          <X />
        </Button>
      </div>

      <div className="border-b border-border px-3 py-3">
        <OrgSwitcher />
      </div>

      <nav className="flex-1 space-y-1 overflow-y-auto px-3 py-4" aria-label="Main">
        {navItems.map((item) => {
          const Icon = item.icon;
          const activeConversationSection = item.to === "/conversations" && pathname.startsWith("/leads");
          return (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) =>
                cn(
                  "flex items-center gap-3 rounded-control px-3 py-2.5 text-sm font-medium transition-colors",
                  isActive || activeConversationSection
                    ? "bg-primary-soft text-primary-text"
                    : "text-ink-secondary hover:bg-surface-muted hover:text-ink",
                )
              }
            >
              <Icon className="size-[18px] shrink-0" strokeWidth={1.8} aria-hidden />
              <span className="truncate">{item.label}</span>
            </NavLink>
          );
        })}

        {!active && (
          <NavLink
            to="/account"
            className={({ isActive }) =>
              cn(
                "flex items-center gap-3 rounded-control px-3 py-2.5 text-sm font-medium transition-colors",
                isActive ? "bg-primary-soft text-primary-text" : "text-ink-secondary hover:bg-surface-muted hover:text-ink",
              )
            }
          >
            <UserIcon className="size-[18px] shrink-0" strokeWidth={1.8} aria-hidden />
            <span>Account</span>
          </NavLink>
        )}

        {user?.is_platform_admin && (
          <div className="mt-4 border-t border-border pt-4">
            <NavLink
              to="/platform"
              className={({ isActive }) =>
                cn(
                  "flex items-center gap-3 rounded-control px-3 py-2.5 text-sm font-medium transition-colors",
                  isActive ? "bg-primary-soft text-primary-text" : "text-ink-secondary hover:bg-surface-muted hover:text-ink",
                )
              }
            >
              <Shield className="size-[18px] shrink-0" strokeWidth={1.8} aria-hidden />
              <span>Platform admin</span>
            </NavLink>
          </div>
        )}
      </nav>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-background">
      {/* Desktop fixed-width sidebar */}
      <aside className="hidden w-sidebar shrink-0 border-r border-border md:block">
        <div className="sticky top-0 h-screen">{sidebarContent}</div>
      </aside>

      {/* Mobile slide-over drawer */}
      {drawerOpen && (
        <div className="fixed inset-0 z-40 flex md:hidden">
          <button
            type="button"
            aria-label="Close menu"
            className="fixed inset-0 bg-ink/40 backdrop-blur-[1px]"
            onClick={() => setDrawerOpen(false)}
          />
          <aside className="relative z-10 flex w-sidebar max-w-[85vw] flex-col border-r border-border bg-surface shadow-modal">
            {sidebarContent}
          </aside>
        </div>
      )}

      {/* Right column: top bar + content */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex h-topbar items-center justify-between gap-4 border-b border-border bg-surface px-4 sm:px-6 lg:px-8">
          <div className="flex min-w-0 flex-1 items-center gap-3">
            <Button
              variant="ghost"
              size="icon"
              aria-label="Open menu"
              className="md:hidden"
              onClick={() => setDrawerOpen(true)}
            >
              <Menu />
            </Button>

            <form onSubmit={handleSearch} className="relative w-full max-w-sm" role="search">
              <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-ink-muted" aria-hidden />
              <input
                type="search"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search..."
                aria-label="Search workspace"
                className="h-9 w-full rounded-control border border-border bg-background/70 pl-9 pr-3 text-sm text-ink placeholder:text-ink-muted transition-colors hover:border-border-strong focus:border-primary focus:bg-surface focus:outline-none focus:ring-2 focus:ring-primary/20"
              />
            </form>
          </div>

          <div className="flex shrink-0 items-center gap-1 sm:gap-2">
            {/* Notifications */}
            <Popover>
              <PopoverTrigger asChild>
                <Button variant="ghost" size="icon" aria-label="Notifications" className="relative">
                  <Bell className="size-[18px]" />
                  {user && !user.email_verified && (
                    <span className="absolute right-2 top-2 size-2 rounded-full bg-danger ring-2 ring-surface" aria-hidden />
                  )}
                </Button>
              </PopoverTrigger>
              <PopoverContent align="end" className="w-80">
                <div className="flex items-center justify-between pb-2">
                  <h3 className="text-sm font-semibold text-ink">Notifications</h3>
                </div>
                {user && !user.email_verified ? (
                  <div className="rounded-control border border-warning/25 bg-warning-soft/50 p-3 text-xs leading-relaxed text-warning-text">
                    Verify your email address ({user.email}) to unlock all workspace features.
                  </div>
                ) : (
                  <p className="py-4 text-center text-xs text-ink-secondary">You&apos;re all caught up. No new notifications.</p>
                )}
              </PopoverContent>
            </Popover>

            {/* Help */}
            <Popover>
              <PopoverTrigger asChild>
                <Button variant="ghost" size="icon" aria-label="Help and resources">
                  <HelpCircle className="size-[18px]" />
                </Button>
              </PopoverTrigger>
              <PopoverContent align="end" className="w-64 space-y-2">
                <h3 className="text-sm font-semibold text-ink">Need a hand?</h3>
                <p className="text-xs leading-relaxed text-ink-secondary">
                  Add a website, upload knowledge, and test your agent in the Playground before publishing.
                </p>
                <div className="space-y-1 pt-1">
                  <Link
                    to="/agents/new"
                    className="flex items-center justify-between rounded-control px-2.5 py-1.5 text-xs font-medium text-ink hover:bg-surface-muted"
                  >
                    <span>Create an AI agent</span>
                    <ExternalLink className="size-3.5 text-ink-muted" aria-hidden />
                  </Link>
                  <a
                    href="/api/docs/"
                    target="_blank"
                    rel="noreferrer"
                    className="flex items-center justify-between rounded-control px-2.5 py-1.5 text-xs font-medium text-ink hover:bg-surface-muted"
                  >
                    <span>API documentation</span>
                    <ExternalLink className="size-3.5 text-ink-muted" aria-hidden />
                  </a>
                </div>
              </PopoverContent>
            </Popover>

            {/* User avatar dropdown */}
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <button
                  type="button"
                  aria-label="Account menu"
                  className="ml-1 inline-flex items-center gap-2 rounded-full py-1 pl-1 pr-2 text-sm font-medium text-ink transition-colors hover:bg-surface-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2"
                >
                  <Avatar name={displayName} size="sm" />
                  <span className="hidden max-w-[120px] truncate text-sm font-medium text-ink sm:inline">{shortName}</span>
                  <ChevronDown className="hidden size-3.5 text-ink-muted sm:inline" aria-hidden />
                </button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-56">
                <DropdownMenuLabel>
                  <div className="truncate text-sm font-semibold text-ink">{displayName}</div>
                  <div className="truncate text-xs font-normal text-ink-secondary">
                    {active ? `${active.role} · ${active.organization.name}` : user?.email}
                  </div>
                </DropdownMenuLabel>
                <DropdownMenuSeparator />
                <DropdownMenuItem asChild>
                  <Link to="/account">
                    <UserIcon aria-hidden />
                    <span>Account</span>
                  </Link>
                </DropdownMenuItem>
                {active && (
                  <>
                    <DropdownMenuItem asChild>
                      <Link to="/settings">
                        <Settings aria-hidden />
                        <span>Workspace settings</span>
                      </Link>
                    </DropdownMenuItem>
                    <DropdownMenuItem asChild>
                      <Link to="/leads">
                        <Contact aria-hidden />
                        <span>Leads</span>
                      </Link>
                    </DropdownMenuItem>
                  </>
                )}
                {user?.is_platform_admin && (
                  <DropdownMenuItem asChild>
                    <Link to="/platform">
                      <Shield aria-hidden />
                      <span>Platform admin</span>
                    </Link>
                  </DropdownMenuItem>
                )}
                <DropdownMenuSeparator />
                <DropdownMenuItem danger onSelect={() => void logout()}>
                  <LogOut aria-hidden />
                  <span>Sign out</span>
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        </header>

        <VerifyBanner />

        <main className="mx-auto w-full max-w-6xl flex-1 p-4 sm:p-6 lg:p-8">
          {homeless ? (
            <div className="mx-auto max-w-md space-y-4 rounded-card border border-border bg-surface p-6 text-center shadow-card">
              <h1 className="text-xl font-semibold text-ink">You are not in an organization</h1>
              <p className="text-sm text-ink-secondary">
                Ask an owner of an organization to add you. Until then there is nothing to show here. You can still manage or delete your account.
              </p>
              <Button asChild>
                <Link to="/account">Open my account</Link>
              </Button>
            </div>
          ) : (
            <Outlet />
          )}
        </main>
      </div>
    </div>
  );
}
