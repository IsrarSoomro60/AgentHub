import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, SESSION_ENDED, session } from "../api/client";
import type { AuthPayload, Membership, User } from "../api/types";

interface AuthState {
  /** "loading" while the saved session is being checked on page load. */
  status: "loading" | "anonymous" | "authenticated";
  user: User | null;
  memberships: Membership[];
  /** The organization every API call is made for. */
  active: Membership | null;
  login: (email: string, password: string) => Promise<void>;
  register: (input: { email: string; password: string; full_name: string; organization_name: string }) => Promise<void>;
  logout: () => Promise<void>;
  switchOrganization: (id: string) => void;
  /** Reload the profile and organizations (after a change). */
  reload: () => Promise<void>;
}

const Ctx = createContext<AuthState | null>(null);

export function pickActive(memberships: Membership[], savedId: string | null): Membership | null {
  return memberships.find((m) => m.organization.id === savedId) ?? memberships[0] ?? null;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthState["status"]>(session.tokens() ? "loading" : "anonymous");
  const [user, setUser] = useState<User | null>(null);
  const [memberships, setMemberships] = useState<Membership[]>([]);
  const [activeId, setActiveId] = useState<string | null>(session.org());

  const apply = useCallback((payload: AuthPayload) => {
    const active = pickActive(payload.organizations, session.org());
    session.setOrg(active?.organization.id ?? null);
    setActiveId(active?.organization.id ?? null);
    setUser(payload.user);
    setMemberships(payload.organizations);
    setStatus("authenticated");
  }, []);

  const end = useCallback(() => {
    session.clear();
    setUser(null);
    setMemberships([]);
    setActiveId(null);
    setStatus("anonymous");
  }, []);

  const reload = useCallback(async () => {
    apply(await api<AuthPayload>("me/"));
  }, [apply]);

  useEffect(() => {
    if (session.tokens()) reload().catch(end);
    const onEnded = () => end();
    window.addEventListener(SESSION_ENDED, onEnded);
    return () => window.removeEventListener(SESSION_ENDED, onEnded);
  }, [reload, end]);

  const enter = useCallback((payload: AuthPayload) => {
    if (payload.tokens) session.setTokens(payload.tokens);
    apply(payload);
  }, [apply]);

  const value = useMemo<AuthState>(() => ({
    status,
    user,
    memberships,
    active: pickActive(memberships, activeId),
    async login(email, password) {
      enter(await api<AuthPayload>("auth/login/", { method: "POST", body: { email, password }, auth: false }));
    },
    async register(input) {
      enter(await api<AuthPayload>("auth/register/", { method: "POST", body: input, auth: false }));
    },
    async logout() {
      const t = session.tokens();
      try {
        if (t) await api("auth/logout/", { method: "POST", body: { refresh: t.refresh } });
      } catch {
        /* the token is forgotten here either way */
      }
      end();
    },
    switchOrganization(id) {
      if (!memberships.some((m) => m.organization.id === id)) return;
      session.setOrg(id);
      setActiveId(id);
    },
    reload,
  }), [status, user, memberships, activeId, enter, end, reload]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth(): AuthState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth must be used inside <AuthProvider>");
  return v;
}
