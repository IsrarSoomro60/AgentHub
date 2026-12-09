import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { mockFetch, org, payload, renderApp, signedIn } from "./test/helpers";
import { session } from "./api/client";

const me = (over = {}) => (c: { url: string; method: string }) => (c.url.endsWith("/me/") && c.method === "GET" ? { body: payload(over) } : undefined);

describe("sign in", () => {
  it("sends anonymous visitors to the login page and remembers where they wanted to go", async () => {
    mockFetch();
    renderApp("/account");
    expect(await screen.findByRole("heading", { name: /Sign in/i })).toBeInTheDocument();
  });

  it("signs in, stores the tokens and shows the workspace", async () => {
    const { calls } = mockFetch((c) => (c.url.endsWith("auth/login/") ? { body: { ...payload(), tokens: { access: "A", refresh: "R" } } } : undefined));
    renderApp("/login");
    await userEvent.type(screen.getByLabelText("Email"), " a@a.com ");
    await userEvent.type(screen.getByLabelText("Password"), "secret-pass");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText(/Welcome back, Ada/)).toBeInTheDocument();
    expect(calls[0].body).toEqual({ email: "a@a.com", password: "secret-pass" }); // the email is trimmed
    expect(session.tokens()).toEqual({ access: "A", refresh: "R" });
    expect(session.org()).toBe("o1");
  });

  it("shows the server's message for a wrong password and stays on the page", async () => {
    mockFetch(() => ({ status: 401, body: { detail: "No active account found with the given credentials" } }));
    renderApp("/login");
    await userEvent.type(screen.getByLabelText("Email"), "a@a.com");
    await userEvent.type(screen.getByLabelText("Password"), "wrong");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("No active account found");
    expect(session.tokens()).toBeNull();
  });

  it("explains a lock-out", async () => {
    mockFetch(() => ({ status: 429, body: { detail: "Too many failed login attempts. Try again later." }, headers: { "Retry-After": "900" } }));
    renderApp("/login");
    await userEvent.type(screen.getByLabelText("Email"), "a@a.com");
    await userEvent.type(screen.getByLabelText("Password"), "x");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Too many failed login attempts");
  });

  it("keeps the button off until both fields are filled", async () => {
    mockFetch();
    renderApp("/login");
    expect(screen.getByRole("button", { name: "Sign in" })).toBeDisabled();
  });
});

describe("register", () => {
  it("creates the account and lands in the workspace", async () => {
    const { calls } = mockFetch((c) => (c.url.endsWith("auth/register/") ? { status: 201, body: { ...payload(), tokens: { access: "A", refresh: "R" } } } : undefined));
    renderApp("/register");
    await userEvent.type(screen.getByLabelText("Your name"), "Ada Lovelace");
    await userEvent.type(screen.getByLabelText("Organization name"), "Alpha");
    await userEvent.type(screen.getByLabelText("Email"), "a@a.com");
    await userEvent.type(screen.getByLabelText("Password"), "Str0ng-Passw0rd!");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByText(/Welcome back, Ada/)).toBeInTheDocument();
    expect(calls[0].body).toEqual({ full_name: "Ada Lovelace", organization_name: "Alpha", email: "a@a.com", password: "Str0ng-Passw0rd!" });
  });

  it("puts each server message next to its field", async () => {
    mockFetch(() => ({ status: 400, body: { email: ["An account with this email already exists."], password: ["This password is too common."] } }));
    renderApp("/register");
    await userEvent.type(screen.getByLabelText("Organization name"), "Alpha");
    await userEvent.type(screen.getByLabelText("Email"), "a@a.com");
    await userEvent.type(screen.getByLabelText("Password"), "password");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByText("An account with this email already exists.")).toBeInTheDocument();
    expect(screen.getByText("This password is too common.")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull(); // not repeated as a banner
  });

  it("says registration is closed when the platform has closed it", async () => {
    mockFetch(() => ({ status: 403, body: { detail: "Registration is closed at the moment." } }));
    renderApp("/register");
    await userEvent.type(screen.getByLabelText("Organization name"), "Alpha");
    await userEvent.type(screen.getByLabelText("Email"), "a@a.com");
    await userEvent.type(screen.getByLabelText("Password"), "Str0ng-Passw0rd!");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Registration is closed");
  });
});

describe("a saved session", () => {
  it("loads the profile on page load and shows the shell", async () => {
    signedIn();
    mockFetch(me());
    renderApp("/");
    expect(await screen.findByText(/Welcome back, Ada/)).toBeInTheDocument();
    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(within(nav).getByRole("link", { name: "Dashboard" })).toBeInTheDocument();
    expect(within(nav).getByRole("link", { name: "Agents" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Account menu" }));
    expect(await screen.findByRole("menuitem", { name: "Account" })).toBeInTheDocument();
  });

  it("returns to the login page when the saved session is no longer valid", async () => {
    signedIn();
    mockFetch(() => ({ status: 401, body: { detail: "Token is invalid" } }));
    renderApp("/");
    expect(await screen.findByRole("heading", { name: /Sign in/i })).toBeInTheDocument();
    expect(session.tokens()).toBeNull();
  });

  it("signs out: tells the server, forgets everything, shows the login page", async () => {
    signedIn();
    const { calls } = mockFetch(me(), (c) => (c.url.endsWith("auth/logout/") ? { status: 204 } : undefined));
    renderApp("/");
    await screen.findByText(/Welcome back, Ada/);
    await userEvent.click(screen.getByRole("button", { name: "Account menu" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Sign out" }));
    expect(await screen.findByRole("heading", { name: /Sign in/i })).toBeInTheDocument();
    expect(calls.find((c) => c.url.endsWith("auth/logout/"))?.body).toEqual({ refresh: "ref1" });
    expect(session.tokens()).toBeNull();
  });

  it("still signs out here when the server cannot be reached", async () => {
    signedIn();
    mockFetch(me(), () => ({ status: 500, body: {} }));
    renderApp("/");
    await screen.findByText(/Welcome back, Ada/);
    await userEvent.click(screen.getByRole("button", { name: "Account menu" }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Sign out" }));
    expect(await screen.findByRole("heading", { name: /Sign in/i })).toBeInTheDocument();
  });
});

describe("organizations", () => {
  it("shows a plain name for one organization", async () => {
    signedIn();
    mockFetch(me());
    renderApp("/");
    await screen.findByText(/Welcome back, Ada/);
    expect(screen.queryByRole("combobox")).toBeNull();
  });

  it("lets a person with several organizations switch, and sends the choice on later calls", async () => {
    signedIn();
    const two = { organizations: [org("o1", "Alpha"), org("o2", "Beta", "member")] };
    const { calls } = mockFetch(me(two));
    renderApp("/");
    const select = await screen.findByRole("combobox");
    expect(select).toHaveValue("o1");
    await userEvent.selectOptions(select, "o2");
    expect(session.org()).toBe("o2");
    expect(screen.getByText(/Beta workspace/)).toBeInTheDocument();
    expect(calls[0].headers["X-Organization"]).toBeUndefined(); // first call ran before one was chosen
  });

  it("remembers the last organization after a reload", async () => {
    signedIn();
    session.setOrg("o2");
    mockFetch(me({ organizations: [org("o1", "Alpha"), org("o2", "Beta")] }));
    renderApp("/");
    expect(await screen.findByRole("combobox")).toHaveValue("o2");
  });

  it("falls back to the first organization when the remembered one is gone", async () => {
    signedIn();
    session.setOrg("deleted");
    mockFetch(me({ organizations: [org("o1", "Alpha"), org("o2", "Beta")] }));
    renderApp("/");
    expect(await screen.findByRole("combobox")).toHaveValue("o1");
    expect(session.org()).toBe("o1");
  });
});

describe("email verification", () => {
  it("shows a banner until the email is verified, and can send the link again", async () => {
    signedIn();
    const un = payload();
    un.user.email_verified = false;
    const { calls } = mockFetch(() => undefined, (c) => (c.url.endsWith("/me/") ? { body: un } : c.url.endsWith("resend-verification/") ? { body: { detail: "Verification email sent." } } : undefined));
    renderApp("/");
    expect(await screen.findByText(/Please verify your email/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Send the link again" }));
    expect(await screen.findByText("A new link was sent.")).toBeInTheDocument();
    expect(calls.some((c) => c.url.endsWith("resend-verification/") && c.method === "POST")).toBe(true);
  });

  it("tells the truth when the email cannot be sent", async () => {
    signedIn();
    const un = payload();
    un.user.email_verified = false;
    mockFetch((c) => (c.url.endsWith("/me/") ? { body: un } : undefined), (c) => (c.url.includes("resend-verification") ? { status: 503, body: { detail: "The email could not be sent right now. Please try again in a few minutes." } } : undefined));
    renderApp("/");
    await userEvent.click(await screen.findByRole("button", { name: "Send the link again" }));
    expect(await screen.findByText(/could not be sent right now/)).toBeInTheDocument();
    expect(screen.queryByText("A new link was sent.")).toBeNull();
  });

  it("has no banner for a verified person", async () => {
    signedIn();
    mockFetch(me());
    renderApp("/");
    await screen.findByText(/Welcome back, Ada/);
    expect(screen.queryByText(/Please verify your email/)).toBeNull();
  });

  it("uses the link from the email exactly once", async () => {
    const { calls } = mockFetch((c) => (c.url.endsWith("auth/verify-email/") ? { body: { detail: "Email verified." } } : undefined));
    renderApp("/verify-email?token=tok123");
    expect(await screen.findByText(/Your email is verified/)).toBeInTheDocument();
    expect(calls.filter((c) => c.url.endsWith("verify-email/"))).toHaveLength(1);
    expect(calls[0].body).toEqual({ token: "tok123" });
  });

  it("explains a bad or missing link", async () => {
    mockFetch(() => ({ status: 400, body: { detail: "Invalid or expired verification link." } }));
    renderApp("/verify-email?token=bad");
    expect(await screen.findByText(/invalid or has expired/)).toBeInTheDocument();
    renderApp("/verify-email");
    expect((await screen.findAllByText(/invalid or has expired/)).length).toBeGreaterThan(0);
  });
});

describe("password reset", () => {
  it("asks for a link and gives the same answer whatever the email", async () => {
    const { calls } = mockFetch((c) => (c.url.endsWith("forgot-password/") ? { body: { detail: "If that email exists, a reset link has been sent." } } : undefined));
    renderApp("/forgot-password");
    await userEvent.type(screen.getByLabelText("Email"), "who@ever.com");
    await userEvent.click(screen.getByRole("button", { name: "Send reset link" }));
    expect(await screen.findByText(/If that email has an account/)).toBeInTheDocument();
    expect(calls[0].body).toEqual({ email: "who@ever.com" });
  });

  it("sets a new password using the uid and token from the email", async () => {
    const { calls } = mockFetch((c) => (c.url.endsWith("reset-password/") ? { body: { detail: "Password has been reset." } } : undefined));
    renderApp("/reset-password?uid=MQ&token=abc-123");
    await userEvent.type(screen.getByLabelText("New password"), "Str0ng-Passw0rd!");
    await userEvent.type(screen.getByLabelText("Repeat the password"), "Str0ng-Passw0rd!");
    await userEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByText(/Your password has been changed/)).toBeInTheDocument();
    expect(calls[0].body).toEqual({ uid: "MQ", token: "abc-123", new_password: "Str0ng-Passw0rd!" });
  });

  it("blocks a mismatch before anything is sent", async () => {
    const { calls } = mockFetch();
    renderApp("/reset-password?uid=MQ&token=t");
    await userEvent.type(screen.getByLabelText("New password"), "Str0ng-Passw0rd!");
    await userEvent.type(screen.getByLabelText("Repeat the password"), "different");
    expect(screen.getByText("The passwords do not match.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Change password" })).toBeDisabled();
    expect(calls).toHaveLength(0);
  });

  it("shows the server's complaint about a weak password next to the field", async () => {
    mockFetch(() => ({ status: 400, body: { new_password: ["This password is too common."] } }));
    renderApp("/reset-password?uid=MQ&token=t");
    await userEvent.type(screen.getByLabelText("New password"), "password");
    await userEvent.type(screen.getByLabelText("Repeat the password"), "password");
    await userEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByText("This password is too common.")).toBeInTheDocument();
  });

  it("rejects an expired link with the server's message", async () => {
    mockFetch(() => ({ status: 400, body: { detail: "Invalid or expired reset link." } }));
    renderApp("/reset-password?uid=MQ&token=old");
    await userEvent.type(screen.getByLabelText("New password"), "Str0ng-Passw0rd!");
    await userEvent.type(screen.getByLabelText("Repeat the password"), "Str0ng-Passw0rd!");
    await userEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid or expired reset link.");
  });

  it("says so when the link is incomplete", async () => {
    mockFetch();
    renderApp("/reset-password?uid=MQ");
    expect(screen.getByRole("alert")).toHaveTextContent("incomplete");
  });
});

describe("account page", () => {
  it("saves the profile and reloads it", async () => {
    signedIn();
    const { calls } = mockFetch(me(), (c) => (c.method === "PATCH" ? { body: {} } : undefined));
    renderApp("/account");
    const name = await screen.findByLabelText("Name");
    await userEvent.clear(name);
    await userEvent.type(name, "Ada L.");
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Saved.")).toBeInTheDocument();
    expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ full_name: "Ada L.", phone: "" });
  });

  it("changes the password and clears the boxes", async () => {
    signedIn();
    const { calls } = mockFetch(me(), (c) => (c.url.endsWith("change-password/") ? { body: { detail: "Password changed." } } : undefined));
    renderApp("/account");
    await userEvent.type(await screen.findByLabelText("Current password"), "old-pass");
    await userEvent.type(screen.getByLabelText("New password"), "Str0ng-Passw0rd!");
    await userEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByText("Your password was changed.")).toBeInTheDocument();
    expect(calls.find((c) => c.url.endsWith("change-password/"))?.body).toEqual({ current_password: "old-pass", new_password: "Str0ng-Passw0rd!" });
    await waitFor(() => expect(screen.getByLabelText("Current password")).toHaveValue(""));
  });

  it("shows the wrong-current-password message by its field", async () => {
    signedIn();
    mockFetch(me(), (c) => (c.url.endsWith("change-password/") ? { status: 400, body: { current_password: ["Current password is incorrect."] } } : undefined));
    renderApp("/account");
    await userEvent.type(await screen.findByLabelText("Current password"), "nope");
    await userEvent.type(screen.getByLabelText("New password"), "Str0ng-Passw0rd!");
    await userEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByText("Current password is incorrect.")).toBeInTheDocument();
  });
});

describe("details that are easy to get wrong", () => {
  it("returns to the page the person wanted after signing in", async () => {
    mockFetch((c) => (c.url.endsWith("auth/login/") ? { body: { ...payload(), tokens: { access: "A", refresh: "R" } } } : undefined));
    renderApp("/account");
    await userEvent.type(await screen.findByLabelText("Email"), "a@a.com");
    await userEvent.type(screen.getByLabelText("Password"), "secret");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("heading", { name: "Account" })).toBeInTheDocument();
  });

  it("does not carry the previous person's organization into a new sign-in", async () => {
    session.setOrg("someone-elses-org");
    const { calls } = mockFetch((c) => (c.url.endsWith("auth/login/") ? { body: { ...payload(), tokens: { access: "A", refresh: "R" } } } : undefined));
    renderApp("/login");
    await userEvent.type(screen.getByLabelText("Email"), "a@a.com");
    await userEvent.type(screen.getByLabelText("Password"), "secret");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await screen.findByText(/Welcome back, Ada/);
    expect(calls[0].headers["X-Organization"]).toBeUndefined();
    expect(session.org()).toBe("o1");
  });

  it("an already signed-in person who opens /login goes straight in", async () => {
    signedIn();
    mockFetch(me());
    renderApp("/login");
    expect(await screen.findByText(/Welcome back, Ada/)).toBeInTheDocument();
  });
});

describe("guards", () => {
  it("ignores an attempt to switch to an organization the person does not belong to", async () => {
    signedIn();
    mockFetch(me());
    const { useAuth } = await import("./auth/AuthContext");
    let switcher: (id: string) => void = () => {};
    function Probe() {
      switcher = useAuth().switchOrganization;
      return null;
    }
    const { render } = await import("@testing-library/react");
    const { AuthProvider } = await import("./auth/AuthContext");
    render(<AuthProvider><Probe /></AuthProvider>);
    await waitFor(() => expect(session.org()).toBe("o1"));
    switcher("not-mine");
    expect(session.org()).toBe("o1");
  });

  it("uses a verification link once even when React runs effects twice (strict mode)", async () => {
    const { StrictMode } = await import("react");
    const { render } = await import("@testing-library/react");
    const { MemoryRouter } = await import("react-router-dom");
    const { AuthProvider } = await import("./auth/AuthContext");
    const { AppRoutes } = await import("./App");
    const { calls } = mockFetch((c) => (c.url.endsWith("auth/verify-email/") ? { body: { detail: "Email verified." } } : undefined));
    render(<StrictMode><MemoryRouter initialEntries={["/verify-email?token=once"]}><AuthProvider><AppRoutes /></AuthProvider></MemoryRouter></StrictMode>);
    expect(await screen.findByText(/Your email is verified/)).toBeInTheDocument();
    expect(calls.filter((c) => c.url.endsWith("verify-email/"))).toHaveLength(1);
  });
});
