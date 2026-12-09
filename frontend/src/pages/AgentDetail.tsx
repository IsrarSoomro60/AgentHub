import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ApiError, api } from "../api/client";
import type { Agent, Catalog, KnowledgeBase, Paged, Readiness, Role, VoiceConfig } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { FaqEditor, RulesEditor, StringListEditor } from "../components/editors";
import { ConfirmDialog, Modal } from "../components/Modal";
import { Alert, Badge, Button, Card, Checkbox, ErrorNote, Field, PageHeader, Select, Spinner, Tabs, Textarea } from "../components/ui";
import { can } from "../lib/roles";
import { useToast } from "../lib/toast";
import { useResource } from "../lib/useResource";
import { STATUS_LABEL, STATUS_TONE, TYPE_LABEL } from "./Agents";

const EDITABLE = [
  "name", "description", "llm_provider", "model", "temperature", "max_tokens", "system_instructions", "personality", "tone", "language",
  "knowledge_bases", "welcome_message", "conversation_rules", "business_information", "faqs", "restricted_topics", "escalation_rules",
  "handoff_config", "lead_config", "widget_config",
] as const;
type Draft = Pick<Agent, (typeof EDITABLE)[number]> & { voice_config?: VoiceConfig };
/** Voice settings are only part of the form (and of the save) for agents that can speak. */
const draftOf = (a: Agent): Draft => {
  const d = Object.fromEntries(EDITABLE.map((k) => [k, a[k]])) as unknown as Draft;
  if (a.agent_type !== "chatbot") d.voice_config = a.voice_config as unknown as VoiceConfig;
  return d;
};

type TabId = "basics" | "model" | "knowledge" | "instructions" | "handoff" | "widget" | "voice";
const TABS: { id: TabId; label: string }[] = [
  { id: "basics", label: "Basics" }, { id: "model", label: "AI model" }, { id: "knowledge", label: "Knowledge" },
  { id: "instructions", label: "Instructions" }, { id: "handoff", label: "Handoff and leads" }, { id: "widget", label: "Chat widget" }, { id: "voice", label: "Voice" },
];
const TAB_OF_FIELD: Record<string, TabId> = {
  name: "basics", description: "basics", welcome_message: "basics", language: "basics", tone: "basics", personality: "basics",
  llm_provider: "model", model: "model", temperature: "model", max_tokens: "model", knowledge_bases: "knowledge",
  system_instructions: "instructions", conversation_rules: "instructions", business_information: "instructions", faqs: "instructions", restricted_topics: "instructions", escalation_rules: "instructions",
  handoff_config: "handoff", lead_config: "handoff", widget_config: "widget", voice_config: "voice",
};

const HANDOFF_METHODS: [string, string][] = [["contact_form", "Show a contact form"], ["email", "Send an email"], ["phone", "Show a phone number"], ["live_agent", "Live agent"], ["crm", "Send to my CRM"]];
const TRIGGERS: [string, string][] = [["customer_requests_human", "Customer asks for a person"], ["cannot_answer", "The agent cannot answer"], ["sales_inquiry", "Sales question"], ["complaint", "Complaint"], ["complex_issue", "Complex issue"]];
const LEAD_FIELDS: [string, string][] = [["name", "Name"], ["email", "Email"], ["phone", "Phone"], ["company", "Company"], ["requirements", "What they need"]];

const toggle = (list: string[], value: string) => (list.includes(value) ? list.filter((x) => x !== value) : [...list, value]);

function Lifecycle({ agent, role, onChanged }: { agent: Agent; role: Role | undefined; onChanged: (a: Agent) => void }) {
  const toast = useToast();
  const navigate = useNavigate();
  const [busy, setBusy] = useState("");
  const [problem, setProblem] = useState<Readiness | null>(null);
  const [confirm, setConfirm] = useState<"delete" | "archive" | null>(null);
  const [error, setError] = useState<unknown>(null);

  async function act(action: string, success: string) {
    setBusy(action);
    setError(null);
    try {
      const updated = await api<Agent>(`agents/${agent.id}/${action}/`, { method: "POST" });
      onChanged(updated);
      toast("success", success);
      setConfirm(null);
    } catch (e) {
      if (e instanceof ApiError && e.status === 400 && action === "publish") {
        const body = await api<Readiness>(`agents/${agent.id}/readiness/`).catch(() => null);
        setProblem(body ?? { ready: false, errors: [{ code: "x", message: e.message }], warnings: [] });
      } else {
        setError(e);
        if (confirm === null) toast("error", e instanceof ApiError ? e.message : "That did not work.");
      }
    } finally {
      setBusy("");
    }
  }
  async function duplicate() {
    setBusy("duplicate");
    try {
      const copy = await api<Agent>(`agents/${agent.id}/duplicate/`, { method: "POST", body: {} });
      toast("success", "Copied as a new draft.");
      navigate(`/agents/${copy.id}`);
    } catch (e) {
      toast("error", e instanceof ApiError ? e.message : "Could not copy.");
    } finally {
      setBusy("");
    }
  }
  async function remove() {
    setBusy("delete");
    setError(null);
    try {
      await api(`agents/${agent.id}/`, { method: "DELETE" });
      toast("success", "Agent deleted.");
      navigate("/agents", { replace: true });
    } catch (e) {
      setError(e);
    } finally {
      setBusy("");
    }
  }

  const s = agent.status;
  const member = can(role, "member");
  const admin = can(role, "admin");
  if (!member) return null;
  return (
    <>
      {(s === "draft" || s === "paused") && <Button variant="secondary" loading={busy === "test"} onClick={() => act("test", "Agent is in testing.")}>Start testing</Button>}
      {(s === "draft" || s === "testing" || s === "paused") && admin && <Button loading={busy === "publish"} onClick={() => act("publish", "The agent is live.")}>{s === "paused" ? "Resume" : "Publish"}</Button>}
      {s === "published" && admin && <Button variant="secondary" loading={busy === "pause"} onClick={() => act("pause", "Agent paused.")}>Pause</Button>}
      {s === "archived" && <Button loading={busy === "restore"} onClick={() => act("restore", "Restored as a draft.")}>Restore</Button>}
      {s !== "archived" && <Button variant="secondary" onClick={() => { setError(null); setConfirm("archive"); }}>Archive</Button>}
      {s !== "archived" && <Button variant="secondary" loading={busy === "duplicate"} onClick={duplicate}>Copy</Button>}
      {admin && s !== "published" && <Button variant="secondary" onClick={() => { setError(null); setConfirm("delete"); }}>Delete</Button>}
      {problem && (
        <Modal title="Not ready to go live" onClose={() => setProblem(null)} footer={<Button onClick={() => setProblem(null)}>OK</Button>}>
          <p className="mb-3 text-sm text-slate-600">Fix these first:</p>
          <ul className="list-disc space-y-1 pl-5 text-sm">{problem.errors.map((e) => <li key={e.code}>{e.message}</li>)}</ul>
        </Modal>
      )}
      {confirm === "archive" && <ConfirmDialog title="Archive this agent?" confirmLabel="Archive" busy={busy === "archive"} error={error != null ? <ErrorNote error={error} /> : null} onConfirm={() => act("archive", "Agent archived.")} onClose={() => setConfirm(null)} message={<p>It stops answering visitors. You can restore it later.</p>} />}
      {confirm === "delete" && <ConfirmDialog title="Delete this agent?" busy={busy === "delete"} error={error != null ? <ErrorNote error={error} /> : null} onConfirm={remove} onClose={() => setConfirm(null)} message={<p>Its settings are deleted for good. Past conversations and leads are deleted with it. This cannot be undone.</p>} />}
    </>
  );
}

const HOURS_MODES: [string, string][] = [["always", "Always answer"], ["website_hours", "Only during the website's opening hours"]];

function VoiceTab({ value, onChange, catalog, fields }: { value: VoiceConfig; onChange: (v: VoiceConfig) => void; catalog: Catalog | null; fields: Record<string, string[]> }) {
  const stt = (catalog?.providers.stt ?? []).filter((p) => p.implemented && p.enabled);
  const tts = (catalog?.providers.tts ?? []).filter((p) => p.implemented && p.enabled);
  const ttsInfo = tts.find((p) => p.name === value.tts_provider);
  const err = fields.voice_config?.[0];
  const up = (patch: Partial<VoiceConfig>) => onChange({ ...value, ...patch });
  const cb = value.call_behavior;
  return (
    <>
      {err && <Alert>{err}</Alert>}
      <Card title="Speech">
        <div className="grid gap-4 sm:grid-cols-2">
          <Select label="Speech to text" value={value.stt_provider} onChange={(e) => { const p = stt.find((x) => x.name === e.target.value); up({ stt_provider: e.target.value, stt_model: p?.default_model ?? "" }); }}>
            {!stt.some((p) => p.name === value.stt_provider) && <option value={value.stt_provider}>{value.stt_provider}</option>}
            {stt.map((p) => <option key={p.name} value={p.name}>{p.display_name}{p.configured ? "" : " (no key set on the server)"}</option>)}
          </Select>
          <Select label="Text to speech" value={value.tts_provider} onChange={(e) => { const p = tts.find((x) => x.name === e.target.value); up({ tts_provider: e.target.value, tts_model: p?.default_model ?? "", tts_voice: p?.voices[0] ?? "" }); }}>
            {!tts.some((p) => p.name === value.tts_provider) && <option value={value.tts_provider}>{value.tts_provider}</option>}
            {tts.map((p) => <option key={p.name} value={p.name}>{p.display_name}{p.configured ? "" : " (no key set on the server)"}</option>)}
          </Select>
          {ttsInfo && ttsInfo.voices.length > 0
            ? <Select label="Voice" value={value.tts_voice} onChange={(e) => up({ tts_voice: e.target.value })}>{!ttsInfo.voices.includes(value.tts_voice) && <option value={value.tts_voice}>{value.tts_voice}</option>}{ttsInfo.voices.map((v) => <option key={v} value={v}>{v}</option>)}</Select>
            : <Field label="Voice" value={value.tts_voice} onChange={(e) => up({ tts_voice: e.target.value })} />}
          <Field label="Accent" value={value.accent} onChange={(e) => up({ accent: e.target.value })} hint="For example British or Pakistani English." />
        </div>
        <div>
          <label htmlFor="speed" className="mb-1 block text-sm font-medium text-slate-700">Speaking speed: {value.speed.toFixed(1)}x</label>
          <input id="speed" type="range" min={0.5} max={2} step={0.1} className="w-full" value={value.speed} onChange={(e) => up({ speed: Number(e.target.value) })} />
        </div>
      </Card>
      <Card title="What the agent says">
        <Textarea label="Greeting" rows={2} value={value.greeting} onChange={(e) => up({ greeting: e.target.value })} hint="Spoken as soon as the call starts." />
        <Textarea label="Conversation flow" rows={4} value={value.conversation_flow} onChange={(e) => up({ conversation_flow: e.target.value })} hint="Optional steps to follow, such as greet, ask the reason for the call, then offer a booking." />
        <Textarea label="When it does not understand" rows={2} value={value.fallback_message} onChange={(e) => up({ fallback_message: e.target.value })} />
      </Card>
      <Card title="Calls">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Longest call (seconds)" type="number" min={60} max={3600} value={cb.max_duration_seconds} onChange={(e) => up({ call_behavior: { ...cb, max_duration_seconds: Number(e.target.value) } })} />
          <Field label="Hang up after silence (seconds)" type="number" min={3} max={60} value={cb.silence_timeout_seconds} onChange={(e) => up({ call_behavior: { ...cb, silence_timeout_seconds: Number(e.target.value) } })} />
        </div>
        <Checkbox label="Let the caller interrupt" checked={cb.allow_interruptions} onChange={(e) => up({ call_behavior: { ...cb, allow_interruptions: e.target.checked } })} />
        <Select label="Business hours" value={value.business_hours.mode} onChange={(e) => up({ business_hours: { ...value.business_hours, mode: e.target.value } })}>
          {HOURS_MODES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </Select>
        <Textarea label="Message outside opening hours" rows={2} value={value.business_hours.outside_hours_message} onChange={(e) => up({ business_hours: { ...value.business_hours, outside_hours_message: e.target.value } })} />
        <Checkbox label="Transfer to a person on request" checked={value.transfer.enabled} onChange={(e) => up({ transfer: { ...value.transfer, enabled: e.target.checked } })} />
        {value.transfer.enabled && <Field label="Phone number to transfer to" value={value.transfer.phone} onChange={(e) => up({ transfer: { ...value.transfer, phone: e.target.value } })} hint="With country code, for example +923001234567." />}
      </Card>
    </>
  );
}

export default function AgentDetail() {
  const { id } = useParams();
  const { active } = useAuth();
  const toast = useToast();
  const agentRes = useResource<Agent>(`agents/${id}/`);
  const readiness = useResource<Readiness>(`agents/${id}/readiness/`);
  const catalog = useResource<Catalog>("ai/providers/");
  const bases = useResource<Paged<KnowledgeBase>>("knowledge-bases/");
  const [draft, setDraft] = useState<Draft | null>(null);
  const [tab, setTab] = useState<TabId>("basics");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const role = active?.role;
  const writable = can(role, "member");
  const agent = agentRes.data;

  useEffect(() => { if (agent) setDraft(draftOf(agent)); }, [agent]);
  const dirty = useMemo(() => !!agent && !!draft && JSON.stringify(draftOf(agent)) !== JSON.stringify(draft), [agent, draft]);

  const set = <K extends keyof Draft>(k: K, v: Draft[K]) => setDraft((d) => (d ? { ...d, [k]: v } : d));

  async function save() {
    if (!draft) return;
    setBusy(true);
    setError(null);
    try {
      const saved = await api<Agent>(`agents/${id}/`, { method: "PATCH", body: draft });
      agentRes.setData(saved);
      toast("success", "Saved.");
      void readiness.reload();
    } catch (e) {
      setError(e);
      if (e instanceof ApiError) {
        const first = Object.keys(e.fields).map((k) => TAB_OF_FIELD[k]).find(Boolean);
        if (first) setTab(first);
      }
    } finally {
      setBusy(false);
    }
  }

  if (agentRes.loading && !agent) return <Spinner />;
  if (agentRes.error != null) return <div><Link to="/agents" className="text-sm text-brand-600 hover:underline">Back to agents</Link><div className="mt-4"><ErrorNote error={agentRes.error} /></div></div>;
  if (!agent || !draft) return <Spinner />;

  const fields = error instanceof ApiError ? error.fields : {};
  const fe = (k: string) => fields[k]?.[0];
  const llm = (catalog.data?.providers.llm ?? []).filter((p) => p.implemented && p.enabled);
  const current = llm.find((p) => p.name === draft.llm_provider);
  const unknownField = Object.keys(fields).filter((k) => !(k in TAB_OF_FIELD));
  const generalError = error && !(error instanceof ApiError && Object.keys(fields).length) ? error : null;
  const readOnly = !writable || agent.status === "archived";

  return (
    <div className="space-y-6">
      <Link to="/agents" className="text-sm text-brand-600 hover:underline">Back to agents</Link>
      <PageHeader
        title={agent.name}
        subtitle={`${TYPE_LABEL[agent.agent_type] ?? agent.agent_type} for ${agent.website_name}`}
        actions={<>
          <Badge tone={STATUS_TONE[agent.status]}>{STATUS_LABEL[agent.status]}</Badge>
          {agent.status !== "archived" && agent.agent_type !== "voice" && <Link className="btn-secondary" to={`/agents/${agent.id}/playground`}>Test chat</Link>}
          {agent.status !== "archived" && agent.agent_type !== "chatbot" && <Link className="btn-secondary" to={`/agents/${agent.id}/call`}>Test call</Link>}
          {agent.agent_type !== "voice" && <Link className="btn-secondary" to={`/agents/${agent.id}/embed`}>Install</Link>}
          <Lifecycle agent={agent} role={role} onChanged={(a) => { agentRes.setData(a); void readiness.reload(); }} />
        </>}
      />
      {readiness.data && (readiness.data.errors.length > 0 || readiness.data.warnings.length > 0) && agent.status !== "archived" && (
        <div className="space-y-2" aria-label="Readiness">
          {readiness.data.errors.map((e) => <Alert key={e.code}>{e.message}</Alert>)}
          {readiness.data.warnings.map((w) => <Alert key={w.code} kind="info">{w.message}</Alert>)}
        </div>
      )}
      {agent.status === "archived" && <Alert kind="info">This agent is archived. Restore it to make changes.</Alert>}
      <Tabs tabs={TABS.filter((t) => t.id !== "voice" || agent.agent_type !== "chatbot")} value={tab} onChange={setTab} />
      {generalError != null && <ErrorNote error={generalError} />}
      {unknownField.length > 0 && <Alert>{unknownField.map((k) => `${k}: ${fields[k][0]}`).join(" ")}</Alert>}

      <fieldset disabled={readOnly} className="max-w-3xl space-y-6">
        {tab === "basics" && (
          <Card title="Basics">
            <Field label="Name" value={draft.name} onChange={(e) => set("name", e.target.value)} error={fe("name") ?? fe("non_field_errors")} />
            <Textarea label="Description" rows={2} value={draft.description} onChange={(e) => set("description", e.target.value)} error={fe("description")} hint="For your team only." />
            <Textarea label="Welcome message" rows={2} value={draft.welcome_message} onChange={(e) => set("welcome_message", e.target.value)} error={fe("welcome_message")} hint="The first thing a visitor sees." />
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Language" value={draft.language} onChange={(e) => set("language", e.target.value)} error={fe("language")} hint="A code such as en, ur or en-US." />
              <Field label="Tone" value={draft.tone} onChange={(e) => set("tone", e.target.value)} error={fe("tone")} hint="For example friendly and professional." />
            </div>
            <Textarea label="Personality" rows={2} value={draft.personality} onChange={(e) => set("personality", e.target.value)} error={fe("personality")} />
          </Card>
        )}

        {tab === "model" && (
          <Card title="AI model">
            <Select label="Provider" value={draft.llm_provider} onChange={(e) => { const p = llm.find((x) => x.name === e.target.value); setDraft({ ...draft, llm_provider: e.target.value, model: p?.default_model ?? draft.model }); }} error={fe("llm_provider")}>
              {!current && <option value={draft.llm_provider}>{draft.llm_provider}</option>}
              {llm.map((p) => <option key={p.name} value={p.name}>{p.display_name}{p.configured ? "" : " (no key set on the server)"}</option>)}
            </Select>
            {current && !current.configured && current.name !== "demo" && <Alert kind="info">The server has no key for {current.display_name}, so this agent cannot answer until the platform owner adds one.</Alert>}
            <div>
              <Field label="Model" list="model-options" value={draft.model} onChange={(e) => set("model", e.target.value)} error={fe("model")} hint="Pick a suggestion or type any model name the provider offers." />
              <datalist id="model-options">{(current?.models ?? []).map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}</datalist>
            </div>
            <div>
              <label htmlFor="temp" className="mb-1 block text-sm font-medium text-slate-700">Creativity: {draft.temperature.toFixed(1)}</label>
              <input id="temp" type="range" min={0} max={1} step={0.1} className="w-full" value={draft.temperature} onChange={(e) => set("temperature", Number(e.target.value))} />
              <p className="text-xs text-slate-500">Low is steady and factual, high is more varied.</p>
              {fe("temperature") && <p className="text-xs text-red-600">{fe("temperature")}</p>}
            </div>
            <Field label="Longest answer (tokens)" type="number" min={50} max={4000} value={draft.max_tokens} onChange={(e) => set("max_tokens", Number(e.target.value))} error={fe("max_tokens")} />
          </Card>
        )}

        {tab === "knowledge" && (
          <Card title="Knowledge">
            <p className="text-sm text-slate-500">The agent answers from the knowledge bases you tick here.</p>
            {(bases.data?.results ?? []).length === 0 && <p className="text-sm text-slate-500">No knowledge bases yet. <Link className="text-brand-600 underline" to="/knowledge">Create one</Link>.</p>}
            {(bases.data?.results ?? []).map((kb) => (
              <Checkbox key={kb.id} label={kb.name} hint={`${kb.sources_count} sources, ${kb.chunks_count} passages`} checked={draft.knowledge_bases.includes(kb.id)} onChange={() => set("knowledge_bases", toggle(draft.knowledge_bases, kb.id))} />
            ))}
            {fe("knowledge_bases") && <p className="text-xs text-red-600">{fe("knowledge_bases")}</p>}
          </Card>
        )}

        {tab === "instructions" && (
          <>
            <Card title="Instructions">
              <Textarea label="System instructions" rows={6} value={draft.system_instructions} onChange={(e) => set("system_instructions", e.target.value)} error={fe("system_instructions")} hint="Who the agent is and how it should behave." />
              <Textarea label="Conversation rules" rows={3} value={draft.conversation_rules} onChange={(e) => set("conversation_rules", e.target.value)} error={fe("conversation_rules")} />
              <Textarea label="Business information" rows={3} value={draft.business_information} onChange={(e) => set("business_information", e.target.value)} error={fe("business_information")} />
            </Card>
            <Card title="Questions and answers"><FaqEditor value={draft.faqs} onChange={(v) => set("faqs", v)} />{fe("faqs") && <p className="text-xs text-red-600">{fe("faqs")}</p>}</Card>
            <Card title="Topics to avoid"><StringListEditor label="Restricted topics" value={draft.restricted_topics} onChange={(v) => set("restricted_topics", v)} placeholder="Legal advice" max={50} />{fe("restricted_topics") && <p className="text-xs text-red-600">{fe("restricted_topics")}</p>}</Card>
            <Card title="When to escalate"><RulesEditor value={draft.escalation_rules} onChange={(v) => set("escalation_rules", v)} />{fe("escalation_rules") && <p className="text-xs text-red-600">{fe("escalation_rules")}</p>}</Card>
          </>
        )}

        {tab === "handoff" && (
          <>
            <Card title="Hand over to a person">
              <Checkbox label="Allow the agent to hand over to a person" checked={draft.handoff_config.enabled} onChange={(e) => set("handoff_config", { ...draft.handoff_config, enabled: e.target.checked })} />
              <Select label="How" value={draft.handoff_config.method} onChange={(e) => set("handoff_config", { ...draft.handoff_config, method: e.target.value })}>
                {HANDOFF_METHODS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </Select>
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="Email to notify" type="email" value={draft.handoff_config.email} onChange={(e) => set("handoff_config", { ...draft.handoff_config, email: e.target.value })} />
                <Field label="Phone number" value={draft.handoff_config.phone} onChange={(e) => set("handoff_config", { ...draft.handoff_config, phone: e.target.value })} />
              </div>
              <Field label="Contact form address" value={draft.handoff_config.form_url} onChange={(e) => set("handoff_config", { ...draft.handoff_config, form_url: e.target.value })} />
              <Field label="CRM webhook address" value={draft.handoff_config.crm_webhook_url} onChange={(e) => set("handoff_config", { ...draft.handoff_config, crm_webhook_url: e.target.value })} hint="Must be a public address." />
              <Textarea label="Message to the visitor" rows={2} value={draft.handoff_config.message} onChange={(e) => set("handoff_config", { ...draft.handoff_config, message: e.target.value })} />
              <fieldset className="space-y-2"><legend className="mb-1 text-sm font-medium text-slate-700">When</legend>
                {TRIGGERS.map(([v, l]) => <Checkbox key={v} label={l} checked={draft.handoff_config.triggers.includes(v)} onChange={() => set("handoff_config", { ...draft.handoff_config, triggers: toggle(draft.handoff_config.triggers, v) })} />)}
              </fieldset>
              {fe("handoff_config") && <p className="text-xs text-red-600">{fe("handoff_config")}</p>}
            </Card>
            <Card title="Collect contact details (leads)">
              <Checkbox label="Ask interested visitors for their details" checked={draft.lead_config.enabled} onChange={(e) => set("lead_config", { ...draft.lead_config, enabled: e.target.checked })} />
              <fieldset className="space-y-2"><legend className="mb-1 text-sm font-medium text-slate-700">Ask for</legend>
                {LEAD_FIELDS.map(([v, l]) => <Checkbox key={v} label={l} checked={draft.lead_config.fields.includes(v)} onChange={() => { const fields = toggle(draft.lead_config.fields, v); set("lead_config", { ...draft.lead_config, fields, required_fields: draft.lead_config.required_fields.filter((r) => fields.includes(r)) }); }} />)}
              </fieldset>
              <fieldset className="space-y-2"><legend className="mb-1 text-sm font-medium text-slate-700">Required</legend>
                {LEAD_FIELDS.filter(([v]) => draft.lead_config.fields.includes(v)).map(([v, l]) => <Checkbox key={v} label={`${l} is required`} checked={draft.lead_config.required_fields.includes(v)} onChange={() => set("lead_config", { ...draft.lead_config, required_fields: toggle(draft.lead_config.required_fields, v) })} />)}
              </fieldset>
              <Textarea label="Question to the visitor" rows={2} value={draft.lead_config.prompt} onChange={(e) => set("lead_config", { ...draft.lead_config, prompt: e.target.value })} />
              <Textarea label="Thank-you message" rows={2} value={draft.lead_config.success_message} onChange={(e) => set("lead_config", { ...draft.lead_config, success_message: e.target.value })} />
              {fe("lead_config") && <p className="text-xs text-red-600">{fe("lead_config")}</p>}
            </Card>
          </>
        )}

        {tab === "widget" && (
          <Card title="Chat widget">
            <Field label="Name shown in the chat" value={draft.widget_config.name} onChange={(e) => set("widget_config", { ...draft.widget_config, name: e.target.value })} />
            <Field label="Avatar picture address" value={draft.widget_config.avatar_url} onChange={(e) => set("widget_config", { ...draft.widget_config, avatar_url: e.target.value })} />
            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <label htmlFor="color" className="mb-1 block text-sm font-medium text-slate-700">Main colour</label>
                <input id="color" type="color" className="h-10 w-full rounded-lg border border-slate-300" value={draft.widget_config.theme.primary_color} onChange={(e) => set("widget_config", { ...draft.widget_config, theme: { ...draft.widget_config.theme, primary_color: e.target.value } })} />
              </div>
              <Select label="Look" value={draft.widget_config.theme.mode} onChange={(e) => set("widget_config", { ...draft.widget_config, theme: { ...draft.widget_config.theme, mode: e.target.value } })}>
                <option value="light">Light</option><option value="dark">Dark</option><option value="auto">Follow the visitor's device</option>
              </Select>
              <Select label="Position" value={draft.widget_config.position} onChange={(e) => set("widget_config", { ...draft.widget_config, position: e.target.value })}>
                <option value="bottom-right">Bottom right</option><option value="bottom-left">Bottom left</option>
              </Select>
              <Select label="Size" value={draft.widget_config.size} onChange={(e) => set("widget_config", { ...draft.widget_config, size: e.target.value })}>
                <option value="small">Small</option><option value="medium">Medium</option><option value="large">Large</option>
              </Select>
            </div>
            <StringListEditor label="Suggested questions" value={draft.widget_config.suggested_questions} onChange={(v) => set("widget_config", { ...draft.widget_config, suggested_questions: v })} placeholder="What are your prices?" max={6} />
            <Checkbox label="Show the platform's branding" checked={draft.widget_config.show_branding} onChange={(e) => set("widget_config", { ...draft.widget_config, show_branding: e.target.checked })} />
            {fe("widget_config") && <p className="text-xs text-red-600">{fe("widget_config")}</p>}
          </Card>
        )}
        {tab === "voice" && draft.voice_config && <VoiceTab value={draft.voice_config} onChange={(v) => set("voice_config", v)} catalog={catalog.data} fields={fields} />}
      </fieldset>

      {!readOnly && (
        <div className="sticky bottom-0 -mx-4 flex items-center gap-3 border-t border-slate-200 bg-slate-50/95 px-4 py-3 backdrop-blur md:-mx-8 md:px-8">
          <Button onClick={save} loading={busy} disabled={!dirty}>Save changes</Button>
          {dirty ? <span className="text-sm text-amber-700">You have unsaved changes.</span> : <span className="text-sm text-slate-500">All changes saved.</span>}
          {dirty && <button className="text-sm text-slate-600 underline" onClick={() => { setDraft(draftOf(agent)); setError(null); }}>Discard</button>}
        </div>
      )}
    </div>
  );
}
