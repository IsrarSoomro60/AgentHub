import { ArrowLeft, CheckCircle2, Globe, Sparkles } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ApiError, api } from "../api/client";
import type { Website } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { ConfirmDialog } from "../components/Modal";
import { FaqEditor, HoursEditor, StringListEditor } from "../components/editors";
import {
  Alert,
  Button,
  Card,
  ErrorNote,
  Field,
  PageHeader,
  Select,
  Skeleton,
  Stepper,
  Textarea,
  type StepItem,
} from "../components/ui";
import { can } from "../lib/roles";
import { useToast } from "../lib/toast";
import { useResource } from "../lib/useResource";

type Form = Pick<
  Website,
  | "name"
  | "url"
  | "company_name"
  | "industry"
  | "description"
  | "contact_email"
  | "contact_phone"
  | "address"
  | "timezone"
  | "custom_instructions"
  | "business_hours"
  | "faqs"
  | "allowed_domains"
>;

const EMPTY: Form = {
  name: "",
  url: "",
  company_name: "",
  industry: "",
  description: "",
  contact_email: "",
  contact_phone: "",
  address: "",
  timezone: "UTC",
  custom_instructions: "",
  business_hours: {},
  faqs: [],
  allowed_domains: [],
};

const INDUSTRIES = [
  "SaaS / Tech",
  "E-commerce & Retail",
  "Healthcare",
  "Finance & Insurance",
  "Education",
  "Real Estate",
  "Agency & Consulting",
  "Hospitality & Travel",
  "Other",
];

const WIZARD_STEPS: StepItem[] = [
  { id: "basics", label: "Basics" },
  { id: "details", label: "Business details" },
  { id: "knowledge", label: "Knowledge source" },
];

const STEP1_FIELDS = new Set(["name", "url", "industry"]);
const STEP2_FIELDS = new Set(["company_name", "description", "contact_email", "contact_phone"]);

const pick = (w: Website): Form => ({
  name: w.name,
  url: w.url,
  company_name: w.company_name,
  industry: w.industry,
  description: w.description,
  contact_email: w.contact_email,
  contact_phone: w.contact_phone,
  address: w.address,
  timezone: w.timezone,
  custom_instructions: w.custom_instructions,
  business_hours: w.business_hours,
  faqs: w.faqs,
  allowed_domains: w.allowed_domains,
});

export default function WebsiteForm() {
  const { id } = useParams();
  const creating = !id;
  const { active } = useAuth();
  const navigate = useNavigate();
  const toast = useToast();
  const existing = useResource<Website>(creating ? null : `websites/${id}/`);
  const [form, setForm] = useState<Form>(EMPTY);
  const [step, setStep] = useState(0);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleteError, setDeleteError] = useState<unknown>(null);

  useEffect(() => {
    if (existing.data) setForm(pick(existing.data));
  }, [existing.data]);

  const set = <K extends keyof Form>(key: K, value: Form[K]) => setForm((f) => ({ ...f, [key]: value }));
  const text = (key: keyof Form) => ({
    value: form[key] as string,
    onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) =>
      set(key, e.target.value as never),
  });
  const fields = error instanceof ApiError ? error.fields : {};
  const fieldError = (k: string) => fields[k]?.[0];
  const writable = can(active?.role, "member");
  const mayDelete = can(active?.role, "admin");

  async function createWebsite() {
    setBusy(true);
    setError(null);
    try {
      const created = await api<Website>("websites/", {
        method: "POST",
        body: { ...form, business_hours: undefined, faqs: undefined, allowed_domains: undefined },
      });
      toast("success", "Website added. Its pages are being read now.");
      navigate(`/websites/${created.id}`, { replace: true });
    } catch (err) {
      setError(err);
      if (err instanceof ApiError) {
        const keys = Object.keys(err.fields);
        if (keys.some((k) => STEP1_FIELDS.has(k))) setStep(0);
        else if (keys.some((k) => STEP2_FIELDS.has(k))) setStep(1);
      }
    } finally {
      setBusy(false);
    }
  }

  async function submitEdit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const saved = await api<Website>(`websites/${id}/`, { method: "PATCH", body: form });
      existing.setData(saved);
      toast("success", "Website changes saved.");
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    setBusy(true);
    setDeleteError(null);
    try {
      await api(`websites/${id}/`, { method: "DELETE" });
      toast("success", "Website deleted.");
      navigate("/websites", { replace: true });
    } catch (err) {
      setDeleteError(err);
      setBusy(false);
    }
  }

  if (!creating && existing.loading && !existing.data) {
    return (
      <div className="max-w-3xl space-y-6">
        <Skeleton className="h-4 w-32" />
        <Skeleton className="h-8 w-56" />
        <div className="rounded-card border border-border bg-surface p-6 shadow-card space-y-4">
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-24 w-full" />
        </div>
      </div>
    );
  }

  if (!creating && existing.error != null) {
    return (
      <div className="max-w-3xl space-y-4">
        <Link to="/websites" className="inline-flex items-center gap-1.5 text-sm font-medium text-primary-text hover:underline">
          <ArrowLeft className="size-4" aria-hidden />
          Back to websites
        </Link>
        <ErrorNote error={existing.error} />
      </div>
    );
  }

  const generalError = error && !(error instanceof ApiError && Object.keys(error.fields).length) ? error : null;
  const bad = Object.keys(fields).filter((k) => !(k in EMPTY));
  const basicsReady = Boolean(form.name.trim() && form.url.trim());

  // ------------------------------------------------------------------ Create mode: 3-step wizard matching the design
  if (creating) {
    return (
      <div className="mx-auto max-w-2xl space-y-6">
        <Link to="/websites" className="inline-flex items-center gap-1.5 text-sm font-medium text-ink-secondary hover:text-ink">
          <ArrowLeft className="size-4" aria-hidden />
          Back to websites
        </Link>

        <PageHeader
          title="Add Website"
          subtitle="Only your website name and URL are required. You can fill in the rest now or anytime later."
        />

        {!writable && <Alert kind="info">You have view-only access, so you cannot add a website.</Alert>}

        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (step < WIZARD_STEPS.length - 1) setStep((s) => s + 1);
            else void createWebsite();
          }}
          noValidate
          className="overflow-hidden rounded-card border border-border bg-surface shadow-card"
        >
          {/* Stepper header */}
          <div className="border-b border-border bg-surface px-6 py-5 sm:px-8">
            <Stepper steps={WIZARD_STEPS} current={step} onStepClick={(i) => setStep(i)} />
          </div>

          <fieldset disabled={!writable} className="space-y-5 px-6 py-6 sm:px-8">
            {generalError != null && <ErrorNote error={generalError} />}
            {bad.length > 0 && <Alert>{bad.map((k) => `${k}: ${fields[k][0]}`).join(" ")}</Alert>}

            {step === 0 && (
              <>
                <Field
                  label="Website name"
                  required
                  placeholder="e.g., Acme Corp"
                  {...text("name")}
                  error={fieldError("name")}
                />
                <Field
                  label="Website URL"
                  required
                  placeholder="https://acme.com"
                  {...text("url")}
                  error={fieldError("url")}
                  hint="Enter the main URL of the website you want to build an agent for."
                />
                <Select
                  label="Industry"
                  optional
                  {...text("industry")}
                  error={fieldError("industry")}
                >
                  <option value="">Select industry, e.g., SaaS / Tech</option>
                  {INDUSTRIES.map((ind) => (
                    <option key={ind} value={ind}>
                      {ind}
                    </option>
                  ))}
                </Select>
              </>
            )}

            {step === 1 && (
              <>
                <Field
                  label="Company name"
                  optional
                  placeholder="Acme Corporation Inc."
                  {...text("company_name")}
                  error={fieldError("company_name")}
                />
                <Textarea
                  label="Description"
                  optional
                  placeholder="Tell your agent what your business offers and who you help."
                  {...text("description")}
                  error={fieldError("description")}
                  hint="A few sentences about what your business does."
                />
                <div className="grid gap-4 sm:grid-cols-2">
                  <Field
                    label="Contact email"
                    optional
                    type="email"
                    placeholder="support@acme.com"
                    {...text("contact_email")}
                    error={fieldError("contact_email")}
                  />
                  <Field
                    label="Contact phone"
                    optional
                    placeholder="+1 (555) 123-4567"
                    {...text("contact_phone")}
                    error={fieldError("contact_phone")}
                  />
                </div>
              </>
            )}

            {step === 2 && (
              <>
                <div className="rounded-card border border-primary/20 bg-primary-soft/50 p-4">
                  <div className="flex items-start gap-3">
                    <span className="flex size-9 shrink-0 items-center justify-center rounded-control bg-primary text-primary-foreground" aria-hidden>
                      <Globe className="size-4" />
                    </span>
                    <div className="min-w-0">
                      <h3 className="text-sm font-semibold text-ink">Automatic website crawl</h3>
                      <p className="mt-1 text-xs leading-relaxed text-ink-secondary">
                        As soon as you finish, AgentHub will create a knowledge base and start reading{" "}
                        <span className="font-medium text-ink">{form.url || "your website"}</span>. You can also upload PDFs, FAQs, or custom text on the Knowledge page.
                      </p>
                    </div>
                  </div>
                </div>

                <div className="rounded-control border border-border bg-background/70 p-4 text-sm">
                  <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-ink-secondary">
                    <CheckCircle2 className="size-3.5 text-success" aria-hidden />
                    Summary
                  </div>
                  <dl className="grid gap-2 sm:grid-cols-2">
                    <div>
                      <dt className="text-xs text-ink-secondary">Website name</dt>
                      <dd className="font-medium text-ink">{form.name}</dd>
                    </div>
                    <div>
                      <dt className="text-xs text-ink-secondary">Website URL</dt>
                      <dd className="truncate font-medium text-ink">{form.url}</dd>
                    </div>
                    {form.industry && (
                      <div>
                        <dt className="text-xs text-ink-secondary">Industry</dt>
                        <dd className="font-medium text-ink">{form.industry}</dd>
                      </div>
                    )}
                    {form.company_name && (
                      <div>
                        <dt className="text-xs text-ink-secondary">Company</dt>
                        <dd className="font-medium text-ink">{form.company_name}</dd>
                      </div>
                    )}
                  </dl>
                </div>

                <Textarea
                  label="Custom instructions for agents"
                  optional
                  rows={3}
                  placeholder="e.g., Always mention our 30-day money-back guarantee."
                  {...text("custom_instructions")}
                  error={fieldError("custom_instructions")}
                  hint="Shared guidance that applies to every agent on this website."
                />
              </>
            )}
          </fieldset>

          {/* Footer actions */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border bg-surface-muted/30 px-6 py-4 sm:px-8">
            <div>
              {step > 0 && (
                <Button type="button" variant="secondary" onClick={() => setStep((s) => s - 1)} disabled={busy}>
                  Back
                </Button>
              )}
            </div>
            <div className="flex items-center gap-3">
              {step === 0 && (
                <button
                  type="button"
                  disabled={busy || !writable || !basicsReady}
                  onClick={() => void createWebsite()}
                  className="text-sm font-medium text-ink-secondary hover:text-ink disabled:cursor-not-allowed disabled:opacity-40"
                >
                  Skip for now
                </button>
              )}
              {step === 1 && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => setStep(2)}
                  className="text-sm font-medium text-ink-secondary hover:text-ink"
                >
                  Skip for now
                </button>
              )}
              {step < WIZARD_STEPS.length - 1 ? (
                <Button type="submit" disabled={!writable || (step === 0 && !basicsReady)}>
                  Next
                </Button>
              ) : (
                <Button type="submit" loading={busy} disabled={!writable || !basicsReady}>
                  <Sparkles aria-hidden />
                  Add website
                </Button>
              )}
            </div>
          </div>
        </form>
      </div>
    );
  }

  // ------------------------------------------------------------------ Edit mode: full profile sections
  return (
    <form onSubmit={submitEdit} className="max-w-3xl space-y-6">
      <Link to="/websites" className="inline-flex items-center gap-1.5 text-sm font-medium text-ink-secondary hover:text-ink">
        <ArrowLeft className="size-4" aria-hidden />
        Back to websites
      </Link>

      <PageHeader title={form.name || "Website"} subtitle={existing.data?.url} />
      {generalError != null && <ErrorNote error={generalError} />}
      {bad.length > 0 && <Alert>{bad.map((k) => `${k}: ${fields[k][0]}`).join(" ")}</Alert>}
      {!writable && <Alert kind="info">You have view-only access, so changes cannot be saved.</Alert>}

      <fieldset disabled={!writable} className="space-y-6">
        <Card title="The business">
          <Field label="Website name" required {...text("name")} error={fieldError("name")} />
          <Field
            label="Website URL"
            required
            placeholder="https://www.example.com"
            {...text("url")}
            error={fieldError("url")}
            hint="Its pages are read to build the agent's knowledge."
          />
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Company name" optional {...text("company_name")} error={fieldError("company_name")} />
            <Field label="Industry" optional {...text("industry")} error={fieldError("industry")} />
          </div>
          <Textarea
            label="Description"
            optional
            {...text("description")}
            error={fieldError("description")}
            hint="A few sentences about what the business does."
          />
        </Card>

        <Card title="Contact">
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Contact email" optional type="email" {...text("contact_email")} error={fieldError("contact_email")} />
            <Field label="Contact phone" optional {...text("contact_phone")} error={fieldError("contact_phone")} />
          </div>
          <Textarea label="Address" optional rows={2} {...text("address")} error={fieldError("address")} />
        </Card>

        <Card title="Opening hours">
          <Field
            label="Timezone"
            optional
            {...text("timezone")}
            error={fieldError("timezone")}
            hint="For example Asia/Karachi or Europe/London."
          />
          <HoursEditor value={form.business_hours} onChange={(v) => set("business_hours", v)} />
          {fieldError("business_hours") && <p className="text-xs font-medium text-danger-text">{fieldError("business_hours")}</p>}
        </Card>

        <Card title="Frequently asked questions">
          <FaqEditor value={form.faqs} onChange={(v) => set("faqs", v)} />
          {fieldError("faqs") && <p className="text-xs font-medium text-danger-text">{fieldError("faqs")}</p>}
        </Card>

        <Card title="Where the chat widget may appear">
          <StringListEditor
            label="Allowed domains"
            value={form.allowed_domains}
            onChange={(v) => set("allowed_domains", v)}
            placeholder="www.example.com"
          />
          <p className="text-xs text-ink-secondary">Leave empty to allow any site (not recommended once you go live).</p>
          {fieldError("allowed_domains") && <p className="text-xs font-medium text-danger-text">{fieldError("allowed_domains")}</p>}
        </Card>

        <Card title="Extra instructions">
          <Textarea
            label="Custom instructions for agents"
            optional
            {...text("custom_instructions")}
            error={fieldError("custom_instructions")}
            hint="Anything every agent for this website should know or avoid."
          />
        </Card>
      </fieldset>

      <div className="flex flex-wrap items-center justify-between gap-3 pt-2">
        {writable ? (
          <Button type="submit" loading={busy && !confirmDelete} disabled={!basicsReady}>
            Save changes
          </Button>
        ) : (
          <span />
        )}
        {mayDelete && (
          <Button
            type="button"
            variant="danger-ghost"
            onClick={() => {
              setDeleteError(null);
              setConfirmDelete(true);
            }}
          >
            Delete this website
          </Button>
        )}
      </div>

      {confirmDelete && (
        <ConfirmDialog
          title="Delete this website?"
          confirmLabel="Delete website"
          busy={busy}
          error={deleteError != null ? <ErrorNote error={deleteError} /> : null}
          onConfirm={remove}
          onClose={() => setConfirmDelete(false)}
          message={
            <p>
              This also deletes its agents ({existing.data?.agents_count ?? 0}). Its knowledge bases are kept. This cannot be undone.
            </p>
          }
        />
      )}
    </form>
  );
}
