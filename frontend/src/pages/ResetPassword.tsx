import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ApiError, api } from "../api/client";
import AuthCard, { PasswordField } from "../components/AuthCard";
import { Alert, Button, ErrorNote } from "../components/ui";

export default function ResetPassword() {
  const [params] = useSearchParams();
  const uid = params.get("uid") ?? "";
  const token = params.get("token") ?? "";
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [done, setDone] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const mismatch = confirm !== "" && confirm !== password;

  if (!uid || !token) {
    return (
      <AuthCard
        title="Reset your password"
        footer={
          <Link className="font-medium text-primary-text hover:underline" to="/forgot-password">
            Ask for a new link
          </Link>
        }
      >
        <Alert>This reset link is incomplete. Open the link from your email again, or ask for a new one.</Alert>
      </AuthCard>
    );
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api("auth/reset-password/", { method: "POST", body: { uid, token, new_password: password }, auth: false });
      setDone(true);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  const fieldError = error instanceof ApiError ? error.field("new_password") : undefined;
  return (
    <AuthCard
      title="Choose a new password"
      subtitle="Pick a strong password you haven't used elsewhere."
      footer={
        <Link className="font-medium text-primary-text hover:underline" to="/login">
          Back to sign in
        </Link>
      }
    >
      {done ? (
        <Alert kind="success">Your password has been changed. You can sign in now.</Alert>
      ) : (
        <form onSubmit={submit} className="space-y-4" noValidate>
          {!fieldError && <ErrorNote error={error} />}
          <PasswordField
            label="New password"
            autoComplete="new-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            error={fieldError}
          />
          <PasswordField
            label="Repeat the password"
            autoComplete="new-password"
            required
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
            error={mismatch ? "The passwords do not match." : undefined}
          />
          <Button type="submit" loading={busy} className="w-full" disabled={!password || mismatch || confirm === ""}>
            Change password
          </Button>
        </form>
      )}
    </AuthCard>
  );
}
