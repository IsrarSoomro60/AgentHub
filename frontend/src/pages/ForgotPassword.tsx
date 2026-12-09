import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import AuthCard from "../components/AuthCard";
import { Alert, Button, ErrorNote, Field } from "../components/ui";

export default function ForgotPassword() {
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api("auth/forgot-password/", { method: "POST", body: { email: email.trim() }, auth: false });
      setSent(true);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthCard
      title="Reset your password"
      subtitle="Enter your email and we'll send you a reset link."
      footer={
        <Link className="font-medium text-primary-text hover:underline" to="/login">
          Back to sign in
        </Link>
      }
    >
      {sent ? (
        <Alert kind="success">
          If that email has an account, a reset link is on its way. It can take a few minutes.
        </Alert>
      ) : (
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
          <Button type="submit" loading={busy} className="w-full" disabled={!email}>
            Send reset link
          </Button>
        </form>
      )}
    </AuthCard>
  );
}
