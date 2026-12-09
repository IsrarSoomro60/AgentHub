import { useState, type FormEvent } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { ApiError } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import AuthCard, { PasswordField } from "../components/AuthCard";
import { Button, ErrorNote, Field } from "../components/ui";

export default function Register() {
  const { register, status } = useAuth();
  const navigate = useNavigate();
  const [form, setForm] = useState({ full_name: "", organization_name: "", email: "", password: "" });
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [k]: e.target.value });

  if (status === "authenticated") return <Navigate to="/" replace />;
  const fields = error instanceof ApiError ? error.fields : {};

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await register({ ...form, email: form.email.trim() });
      navigate("/", { replace: true });
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  const showTopError = error !== null && !(error instanceof ApiError && Object.keys(error.fields).length > 0);
  return (
    <AuthCard
      title="Create your account"
      subtitle="Start building AI chatbots and voice agents for your website."
      footer={
        <>
          Already have an account?{" "}
          <Link className="font-medium text-primary-text hover:underline" to="/login">
            Sign in
          </Link>
        </>
      }
    >
      <form onSubmit={submit} className="space-y-4" noValidate>
        {showTopError && <ErrorNote error={error} />}
        <Field
          label="Your name"
          placeholder="Sarah Chen"
          autoComplete="name"
          required
          value={form.full_name}
          onChange={set("full_name")}
          error={fields.full_name?.[0]}
        />
        <Field
          label="Organization name"
          placeholder="Acme Corp"
          required
          value={form.organization_name}
          onChange={set("organization_name")}
          error={fields.organization_name?.[0]}
          hint="Your company or team workspace name."
        />
        <Field
          label="Email"
          type="email"
          placeholder="name@company.com"
          autoComplete="email"
          required
          value={form.email}
          onChange={set("email")}
          error={fields.email?.[0]}
        />
        <PasswordField
          label="Password"
          placeholder="Create a strong password"
          autoComplete="new-password"
          required
          value={form.password}
          onChange={set("password")}
          error={fields.password?.[0]}
          hint="At least 8 characters; avoid common passwords."
        />
        <Button type="submit" loading={busy} className="w-full" disabled={!form.email || !form.password || !form.organization_name}>
          Create account
        </Button>
      </form>
    </AuthCard>
  );
}
