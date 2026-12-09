import { useState, type FormEvent } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import AuthCard, { PasswordField } from "../components/AuthCard";
import { Button, ErrorNote, Field } from "../components/ui";

export default function Login() {
  const { login, status } = useAuth();
  const navigate = useNavigate();
  const from = (useLocation().state as { from?: string } | null)?.from ?? "/";
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  if (status === "authenticated") return <Navigate to={from} replace />;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(email.trim(), password);
      navigate(from, { replace: true });
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthCard
      title="Sign in to AgentHub"
      subtitle="Welcome back! Please enter your details."
      footer={
        <>
          Don&apos;t have an account?{" "}
          <Link className="font-medium text-primary-text hover:underline" to="/register">
            Sign up for free
          </Link>
        </>
      }
    >
      <form onSubmit={submit} className="space-y-4" noValidate>
        <ErrorNote error={error} />
        <Field
          label="Email"
          type="email"
          placeholder="name@company.com"
          autoComplete="email"
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
        <PasswordField
          label="Password"
          placeholder="Enter your password"
          autoComplete="current-password"
          required
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        <div className="text-right text-sm">
          <Link className="font-medium text-primary-text hover:underline" to="/forgot-password">
            Forgot password?
          </Link>
        </div>
        <Button type="submit" loading={busy} className="w-full" disabled={!email || !password}>
          Sign in
        </Button>
      </form>
    </AuthCard>
  );
}
