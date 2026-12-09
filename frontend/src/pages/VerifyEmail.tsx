import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import AuthCard from "../components/AuthCard";
import { Alert, Spinner } from "../components/ui";

export default function VerifyEmail() {
  const [params] = useSearchParams();
  const token = params.get("token");
  const { status, reload } = useAuth();
  const [state, setState] = useState<"working" | "ok" | "failed">(token ? "working" : "failed");
  const started = useRef(false); // React strict mode runs effects twice in development; the link must be used once

  useEffect(() => {
    if (!token || started.current) return;
    started.current = true;
    api("auth/verify-email/", { method: "POST", body: { token }, auth: false })
      .then(() => {
        setState("ok");
        if (status === "authenticated") void reload();
      })
      .catch(() => setState("failed"));
  }, [token, status, reload]);

  return (
    <AuthCard
      title="Email verification"
      footer={
        <Link className="font-medium text-primary-text hover:underline" to={status === "authenticated" ? "/" : "/login"}>
          {status === "authenticated" ? "Go to the dashboard" : "Go to sign in"}
        </Link>
      }
    >
      {state === "working" && <Spinner label="Verifying your email" />}
      {state === "ok" && <Alert kind="success">Your email is verified. Thank you!</Alert>}
      {state === "failed" && (
        <Alert>This verification link is invalid or has expired. Sign in and ask for a new one from the banner at the top.</Alert>
      )}
    </AuthCard>
  );
}
