import { useState, type FormEvent } from "react";
import { ApiError, SESSION_ENDED, api, session } from "../api/client";
import { Modal } from "../components/Modal";
import { useAuth } from "../auth/AuthContext";
import { Alert, Button, ErrorNote, Field } from "../components/ui";

function Profile() {
  const { user, reload } = useAuth();
  const [name, setName] = useState(user?.full_name ?? "");
  const [phone, setPhone] = useState(user?.phone ?? "");
  const [error, setError] = useState<unknown>(null);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setSaved(false);
    try {
      await api("me/", { method: "PATCH", body: { full_name: name, phone } });
      await reload();
      setSaved(true);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }
  const fields = error instanceof ApiError ? error.fields : {};
  return (
    <form onSubmit={submit} className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
      <h2 className="font-semibold">Profile</h2>
      {!Object.keys(fields).length && <ErrorNote error={error} />}
      {saved && <Alert kind="success">Saved.</Alert>}
      <Field label="Email" value={user?.email ?? ""} disabled readOnly hint="The email cannot be changed here." />
      <Field label="Name" value={name} onChange={(e) => setName(e.target.value)} error={fields.full_name?.[0]} />
      <Field label="Phone" value={phone} onChange={(e) => setPhone(e.target.value)} error={fields.phone?.[0]} />
      <Button type="submit" loading={busy}>Save changes</Button>
    </form>
  );
}

function Password() {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setDone(false);
    try {
      await api("auth/change-password/", { method: "POST", body: { current_password: current, new_password: next } });
      setCurrent("");
      setNext("");
      setDone(true);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }
  const fields = error instanceof ApiError ? error.fields : {};
  return (
    <form onSubmit={submit} className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
      <h2 className="font-semibold">Change password</h2>
      {!Object.keys(fields).length && <ErrorNote error={error} />}
      {done && <Alert kind="success">Your password was changed.</Alert>}
      <Field label="Current password" type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} error={fields.current_password?.[0]} />
      <Field label="New password" type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} error={fields.new_password?.[0]} />
      <Button type="submit" loading={busy} disabled={!current || !next}>Change password</Button>
    </form>
  );
}

function DeleteAccount() {
  const [open, setOpen] = useState(false);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const fields = error instanceof ApiError ? error.fields : {};
  async function remove(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api("me/", { method: "DELETE", body: { password } });
      session.clear();
      window.dispatchEvent(new Event(SESSION_ENDED));
    } catch (err) {
      setError(err);
      setBusy(false);
    }
  }
  return (
    <section className="space-y-3 rounded-xl border border-red-200 bg-white p-5 shadow-sm">
      <h2 className="font-semibold text-red-700">Delete my account</h2>
      <p className="text-sm text-slate-600">Your sign-in and profile are deleted for good. If you are the only member of an organization it is deleted too; if others still use it, make someone else the owner first.</p>
      <Button variant="secondary" onClick={() => { setError(null); setPassword(""); setOpen(true); }}>Delete my account</Button>
      {open && (
        <Modal title="Delete your account?" onClose={() => setOpen(false)} footer={<><Button variant="secondary" onClick={() => setOpen(false)} disabled={busy}>Cancel</Button><Button type="submit" form="del-account" loading={busy} disabled={!password} className="btn bg-red-600 text-white hover:bg-red-700">Delete for good</Button></>}>
          <form id="del-account" onSubmit={remove} className="space-y-3">
            {!Object.keys(fields).length && <ErrorNote error={error} />}
            <Field label="Your password" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} error={fields.password?.[0]} />
          </form>
        </Modal>
      )}
    </section>
  );
}

export default function Account() {
  return (
    <div className="max-w-xl space-y-6">
      <h1 className="text-2xl font-semibold tracking-tight">Account</h1>
      <Profile />
      <Password />
      <DeleteAccount />
    </div>
  );
}
