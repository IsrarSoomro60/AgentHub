import {
  ArrowLeft,
  BookOpen,
  Bot,
  Check,
  ChevronDown,
  ChevronLeft,
  MessageCircle,
  Mic,
  Send,
  Sparkles,
} from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ApiError, api } from "../api/client";
import type { Agent, AgentType, KnowledgeBase, Paged, Website } from "../api/types";
import {
  Alert,
  Avatar,
  Badge,
  Button,
  ChoiceChips,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
  ErrorNote,
  Field,
  PageHeader,
  Select,
  Skeleton,
  Stepper,
  Switch,
  Textarea,
  type StepItem,
} from "../components/ui";
import { cn } from "../lib/cn";
import { useToast } from "../lib/toast";
import { useResource } from "../lib/useResource";

const STEPS: StepItem[] = [
  { id: "type", label: "Type" },
  { id: "basics", label: "Basics" },
  { id: "personality", label: "Personality" },
  { id: "knowledge", label: "Knowledge" },
  { id: "rules", label: "Rules and Handoff" },
  { id: "review", label: "Review" },
];

const AGENT_TYPES: { id: AgentType; title: string; description: string; icon: typeof Bot }[] = [
  {
    id: "chatbot",
    title: "Chatbot",
    description: "Text chat widget embedded on your website to answer visitor questions 24/7.",
    icon: MessageCircle,
  },
  {
    id: "voice",
    title: "Voice agent",
    description: "Natural voice conversations for phone-style support and inbound calls.",
    icon: Mic,
  },
  {
    id: "conversational",
    title: "Conversational agent",
    description: "Full chat and voice capabilities combined in one unified assistant.",
    icon: Sparkles,
  },
];

const LANGUAGES = [
  { code: "en", label: "English (US)" },
  { code: "en-GB", label: "English (UK)" },
  { code: "es", label: "Spanish" },
  { code: "fr", label: "French" },
  { code: "de", label: "German" },
  { code: "ar", label: "Arabic" },
  { code: "ur", label: "Urdu" },
];

interface PromptTemplate {
  id: string;
  label: string;
  tone: "friendly" | "professional" | "casual";
  welcome: string;
  instructions: string;
}

const TEMPLATES: PromptTemplate[] = [
  {
    id: "support",
    label: "Support Assistant",
    tone: "friendly",
    welcome: "Hello! I'm your Support Assistant. How can I help you today?",
    instructions:
      "You are a helpful, patient customer support assistant. Answer visitor questions clearly using the connected knowledge base. If you are unsure or the customer asks for a human, offer to hand them off to the support team.",
  },
  {
    id: "sales",
    label: "Sales Assistant",
    tone: "professional",
    welcome: "Hi there! Looking for the right plan or product? Ask me anything.",
    instructions:
      "You are a knowledgeable sales assistant. Explain product features, compare plans honestly, and ask qualifying questions. When a visitor shows buying intent, collect their name and work email so the sales team can follow up.",
  },
  {
    id: "custom",
    label: "Custom",
    tone: "casual",
    welcome: "Hey! What can I help you with today?",
    instructions: "",
  },
];

export default function AgentNew() {
  const navigate = useNavigate();
  const toast = useToast();
  const websites = useResource<Paged<Website>>("websites/");
  const kbs = useResource<Paged<KnowledgeBase>>("knowledge-bases/");

  const [step, setStep] = useState(0);
  const [type, setType] = useState<AgentType>("chatbot");
  const [website, setWebsite] = useState("");
  const [name, setName] = useState("");
  const [welcomeMessage, setWelcomeMessage] = useState("Hello! I'm your Support Assistant. How can I help you today?");
  const [tone, setTone] = useState<"friendly" | "professional" | "casual">("friendly");
  const [language, setLanguage] = useState("en");
  const [instructions, setInstructions] = useState(TEMPLATES[0].instructions);
  const [selectedKbs, setSelectedKbs] = useState<string[]>([]);
  const [rules, setRules] = useState("");
  const [enableHandoff, setEnableHandoff] = useState(false);
  const [handoffEmail, setHandoffEmail] = useState("");
  const [enableLeads, setEnableLeads] = useState(false);

  // Live preview local simulation state
  const [previewInput, setPreviewInput] = useState("");
  const [previewMessages, setPreviewMessages] = useState<{ role: "user" | "assistant"; text: string }[]>([]);

  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const fields = error instanceof ApiError ? error.fields : {};

  function applyTemplate(tpl: PromptTemplate) {
    setTone(tpl.tone);
    setWelcomeMessage(tpl.welcome);
    setInstructions(tpl.instructions);
    if (!name.trim() && tpl.id !== "custom") setName(tpl.label);
  }

  function toggleKb(id: string) {
    setSelectedKbs((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  }

  function sendPreview(e: FormEvent) {
    e.preventDefault();
    const q = previewInput.trim();
    if (!q) return;
    const toneReply =
      tone === "professional"
        ? `Thank you for asking about "${q}". Once published, I will answer using your connected knowledge base.`
        : tone === "casual"
          ? `Good question about "${q}"! Once you create me, I'll pull the exact answer from your knowledge base.`
          : `I'd be happy to help with "${q}"! Once you create this agent, you can test real answers in the Playground.`;
    setPreviewMessages((m) => [...m, { role: "user", text: q }, { role: "assistant", text: toneReply }]);
    setPreviewInput("");
  }

  async function submitCreate() {
    setBusy(true);
    setError(null);
    try {
      const agent = await api<Agent>("agents/", {
        method: "POST",
        body: { website, name: name.trim(), agent_type: type },
      });

      // Persist optional stepper details if any were customized
      const patchBody: Record<string, unknown> = {
        tone,
        language,
        system_instructions: instructions,
        welcome_message: welcomeMessage,
        conversation_rules: rules,
      };
      if (selectedKbs.length > 0) patchBody.knowledge_bases = selectedKbs;
      if (enableHandoff) {
        patchBody.handoff_config = {
          ...agent.handoff_config,
          enabled: true,
          email: handoffEmail.trim(),
        };
      }
      if (enableLeads) {
        patchBody.lead_config = {
          ...agent.lead_config,
          enabled: true,
        };
      }

      try {
        await api<Agent>(`agents/${agent.id}/`, { method: "PATCH", body: patchBody });
      } catch {
        // Non-fatal: the agent was created and user can adjust extra settings on AgentDetail.
      }

      toast("success", `${agent.name} created! You can test it in the Playground now.`);
      navigate(`/agents/${agent.id}`, { replace: true });
    } catch (err) {
      setError(err);
      if (err instanceof ApiError && (err.fields.website || err.fields.name)) {
        setStep(1);
      }
      setBusy(false);
    }
  }

  if (websites.loading && !websites.data) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-4 w-32" />
        <Skeleton className="h-8 w-56" />
        <Skeleton className="h-96 w-full" />
      </div>
    );
  }

  const websiteList = websites.data?.results ?? [];
  const kbList = kbs.data?.results ?? [];
  const basicsValid = Boolean(website && name.trim());
  const selectedWebsiteName = websiteList.find((w) => w.id === website)?.name ?? "Not selected";

  return (
    <div className="space-y-6">
      <Link to="/agents" className="inline-flex items-center gap-1.5 text-sm font-medium text-ink-secondary hover:text-ink">
        <ArrowLeft className="size-4" aria-hidden />
        Back to agents
      </Link>

      <PageHeader
        title="Create Agent"
        subtitle="Set up your AI agent step by step. You can adjust personality, knowledge, and rules anytime."
      />

      {websiteList.length === 0 ? (
        <Alert kind="info">
          An agent speaks for a website.{" "}
          <Link className="font-medium underline" to="/websites/new">
            Add a website first
          </Link>
          .
        </Alert>
      ) : (
        <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1fr)_340px]">
          {/* Left column: 6-step wizard card */}
          <div className="overflow-hidden rounded-card border border-border bg-surface shadow-card">
            <div className="border-b border-border px-5 py-5 sm:px-8">
              <Stepper steps={STEPS} current={step} variant="dots" onStepClick={(i) => setStep(i)} />
            </div>

            <div className="space-y-5 px-5 py-6 sm:px-8">
              {!Object.keys(fields).length && <ErrorNote error={error} />}

              {/* Step 0: Type */}
              {step === 0 && (
                <div className="space-y-4">
                  <div>
                    <h2 className="text-base font-semibold text-ink">What kind of agent do you want to build?</h2>
                    <p className="mt-1 text-sm text-ink-secondary">
                      Choose how visitors will interact with this agent. Type cannot be changed after creation.
                    </p>
                  </div>
                  <div className="grid gap-3 sm:grid-cols-3">
                    {AGENT_TYPES.map((item) => {
                      const Icon = item.icon;
                      const active = type === item.id;
                      return (
                        <button
                          key={item.id}
                          type="button"
                          onClick={() => setType(item.id)}
                          aria-pressed={active}
                          className={cn(
                            "flex flex-col items-start rounded-card border p-4 text-left transition-all",
                            active
                              ? "border-primary bg-primary-soft/60 ring-2 ring-primary/20"
                              : "border-border bg-surface hover:border-border-strong hover:bg-surface-muted/40",
                          )}
                        >
                          <span
                            className={cn(
                              "flex size-10 items-center justify-center rounded-control",
                              active ? "bg-primary text-primary-foreground" : "bg-surface-muted text-ink-secondary",
                            )}
                          >
                            <Icon className="size-5" aria-hidden />
                          </span>
                          <span className="mt-3 text-sm font-semibold text-ink">{item.title}</span>
                          <span className="mt-1 text-xs leading-relaxed text-ink-secondary">{item.description}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}

              {/* Step 1: Basics */}
              {step === 1 && (
                <div className="space-y-4">
                  <Select
                    label="Website"
                    value={website}
                    onChange={(e) => setWebsite(e.target.value)}
                    error={fields.website?.[0]}
                    hint="The business this agent represents."
                  >
                    <option value="">Choose a website</option>
                    {websiteList.map((w) => (
                      <option key={w.id} value={w.id}>
                        {w.name}
                      </option>
                    ))}
                  </Select>
                  <Field
                    label="Name"
                    required
                    placeholder="e.g., Support Assistant"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    error={fields.name?.[0] ?? fields.non_field_errors?.[0]}
                    hint="Shown in your dashboard and chat header."
                  />
                  <Field
                    label="Greeting message"
                    optional
                    placeholder="Hello! How can I help you today?"
                    value={welcomeMessage}
                    onChange={(e) => setWelcomeMessage(e.target.value)}
                    hint="The first message visitors see when opening the chat."
                  />
                </div>
              )}

              {/* Step 2: Personality (matches the attached Create Agent image) */}
              {step === 2 && (
                <div className="space-y-5">
                  <ChoiceChips
                    label="How should your agent sound?"
                    value={tone}
                    onChange={setTone}
                    options={[
                      { value: "friendly", label: "Friendly", description: "Warm, approachable, and empathetic" },
                      { value: "professional", label: "Professional", description: "Clear, polite, and businesslike" },
                      { value: "casual", label: "Casual", description: "Relaxed and conversational" },
                    ]}
                  />

                  <div className="max-w-xs">
                    <Select
                      label="Primary Language"
                      value={language}
                      onChange={(e) => setLanguage(e.target.value)}
                    >
                      {LANGUAGES.map((lang) => (
                        <option key={lang.code} value={lang.code}>
                          {lang.label}
                        </option>
                      ))}
                    </Select>
                  </div>

                  <div className="space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <label htmlFor="agent-sys-inst" className="text-sm font-medium text-ink">
                        System Instructions
                      </label>
                      <DropdownMenu>
                        <DropdownMenuTrigger asChild>
                          <Button type="button" variant="outline" size="sm">
                            <span className="font-semibold text-ink">Template Picker</span>
                            <span className="text-primary-text">Load from template</span>
                            <ChevronDown className="size-3.5" aria-hidden />
                          </Button>
                        </DropdownMenuTrigger>
                        <DropdownMenuContent align="end" className="w-52">
                          {TEMPLATES.map((tpl) => (
                            <DropdownMenuItem key={tpl.id} onSelect={() => applyTemplate(tpl)}>
                              <span>{tpl.label}</span>
                            </DropdownMenuItem>
                          ))}
                        </DropdownMenuContent>
                      </DropdownMenu>
                    </div>
                    <textarea
                      id="agent-sys-inst"
                      rows={6}
                      className="input leading-relaxed"
                      placeholder="Describe your agent's role, tone, and how it should help visitors..."
                      value={instructions}
                      onChange={(e) => setInstructions(e.target.value)}
                    />
                    <p className="text-xs text-ink-secondary">
                      Plain-English instructions that guide how your agent answers every question.
                    </p>
                  </div>
                </div>
              )}

              {/* Step 3: Knowledge */}
              {step === 3 && (
                <div className="space-y-4">
                  <div>
                    <h2 className="text-base font-semibold text-ink">Connect knowledge bases</h2>
                    <p className="mt-1 text-sm text-ink-secondary">
                      Pick which knowledge bases this agent can search when answering questions (optional).
                    </p>
                  </div>

                  {kbList.length === 0 ? (
                    <Alert kind="info">
                      No knowledge bases yet. You can create your agent now and attach knowledge later on the Knowledge page.
                    </Alert>
                  ) : (
                    <ul className="space-y-2.5">
                      {kbList.map((kb) => {
                        const checked = selectedKbs.includes(kb.id);
                        return (
                          <li key={kb.id}>
                            <button
                              type="button"
                              onClick={() => toggleKb(kb.id)}
                              className={cn(
                                "flex w-full items-center justify-between gap-3 rounded-control border px-4 py-3 text-left transition-colors",
                                checked
                                  ? "border-primary bg-primary-soft/50"
                                  : "border-border bg-surface hover:bg-surface-muted/40",
                              )}
                            >
                              <div className="flex min-w-0 items-center gap-3">
                                <span
                                  className={cn(
                                    "flex size-5 shrink-0 items-center justify-center rounded border transition-colors",
                                    checked
                                      ? "border-primary bg-primary text-primary-foreground"
                                      : "border-border-strong bg-surface",
                                  )}
                                >
                                  {checked && <Check className="size-3.5" strokeWidth={2.5} aria-hidden />}
                                </span>
                                <div className="min-w-0">
                                  <div className="truncate text-sm font-medium text-ink">{kb.name}</div>
                                  <div className="text-xs text-ink-secondary">
                                    {kb.sources_count} sources · {kb.chunks_count} passages
                                  </div>
                                </div>
                              </div>
                              <BookOpen className="size-4 shrink-0 text-ink-muted" aria-hidden />
                            </button>
                          </li>
                        );
                      })}
                    </ul>
                  )}
                </div>
              )}

              {/* Step 4: Rules and Handoff */}
              {step === 4 && (
                <div className="space-y-5">
                  <Textarea
                    label="Conversation rules"
                    optional
                    rows={4}
                    placeholder="e.g., Never promise discounts. Always ask for an order number before checking shipping status."
                    value={rules}
                    onChange={(e) => setRules(e.target.value)}
                    hint="Guardrails your agent should follow in every conversation."
                  />

                  <div className="space-y-4 rounded-control border border-border bg-background/60 p-4">
                    <Switch
                      label="Offer handoff to a human"
                      hint="Let visitors request a person when the agent can't resolve their issue."
                      checked={enableHandoff}
                      onCheckedChange={setEnableHandoff}
                    />
                    {enableHandoff && (
                      <Field
                        label="Handoff notification email"
                        optional
                        type="email"
                        placeholder="support@company.com"
                        value={handoffEmail}
                        onChange={(e) => setHandoffEmail(e.target.value)}
                      />
                    )}
                  </div>

                  <div className="rounded-control border border-border bg-background/60 p-4">
                    <Switch
                      label="Collect visitor contact details"
                      hint="Ask for name and email when someone wants a follow-up."
                      checked={enableLeads}
                      onCheckedChange={setEnableLeads}
                    />
                  </div>
                </div>
              )}

              {/* Step 5: Review */}
              {step === 5 && (
                <div className="space-y-4">
                  <div>
                    <h2 className="text-base font-semibold text-ink">Review your new agent</h2>
                    <p className="mt-1 text-sm text-ink-secondary">
                      Everything except the website and agent type can be edited anytime after creation.
                    </p>
                  </div>
                  <dl className="grid gap-3 rounded-control border border-border bg-background/60 p-4 text-sm sm:grid-cols-2">
                    <div>
                      <dt className="text-xs text-ink-secondary">Agent type</dt>
                      <dd className="mt-0.5 font-medium capitalize text-ink">{type}</dd>
                    </div>
                    <div>
                      <dt className="text-xs text-ink-secondary">Website</dt>
                      <dd className="mt-0.5 font-medium text-ink">{selectedWebsiteName}</dd>
                    </div>
                    <div>
                      <dt className="text-xs text-ink-secondary">Name</dt>
                      <dd className="mt-0.5 font-medium text-ink">{name || "—"}</dd>
                    </div>
                    <div>
                      <dt className="text-xs text-ink-secondary">Tone &amp; language</dt>
                      <dd className="mt-0.5 font-medium capitalize text-ink">
                        {tone} · {LANGUAGES.find((l) => l.code === language)?.label ?? language}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-xs text-ink-secondary">Knowledge bases</dt>
                      <dd className="mt-0.5 font-medium text-ink">
                        {selectedKbs.length > 0 ? `${selectedKbs.length} selected` : "None yet (add later)"}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-xs text-ink-secondary">Handoff &amp; Leads</dt>
                      <dd className="mt-0.5 flex flex-wrap gap-1.5">
                        <Badge tone={enableHandoff ? "green" : "slate"}>
                          Handoff {enableHandoff ? "On" : "Off"}
                        </Badge>
                        <Badge tone={enableLeads ? "green" : "slate"}>
                          Leads {enableLeads ? "On" : "Off"}
                        </Badge>
                      </dd>
                    </div>
                  </dl>
                </div>
              )}
            </div>

            {/* Footer controls */}
            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border bg-surface-muted/30 px-5 py-4 sm:px-8">
              <div>
                {step > 0 && (
                  <Button type="button" variant="secondary" onClick={() => setStep((s) => s - 1)} disabled={busy}>
                    Back
                  </Button>
                )}
              </div>
              <div className="flex items-center gap-2">
                {step < STEPS.length - 1 ? (
                  <Button
                    type="button"
                    disabled={step === 1 && !basicsValid}
                    onClick={() => setStep((s) => s + 1)}
                  >
                    Next
                  </Button>
                ) : (
                  <Button type="button" loading={busy} disabled={!basicsValid} onClick={() => void submitCreate()}>
                    Create agent
                  </Button>
                )}
              </div>
            </div>
          </div>

          {/* Right column: Live Chat Preview phone mockup matching the design */}
          <aside className="space-y-3 xl:sticky xl:top-24">
            <div>
              <h2 className="text-base font-semibold text-ink">Live Chat Preview</h2>
              <p className="text-xs text-ink-secondary">Agent Preview (Test your agent)</p>
            </div>

            <div className="mx-auto w-full max-w-[300px] overflow-hidden rounded-[36px] border-[8px] border-ink bg-surface shadow-modal">
              {/* Phone notch */}
              <div className="flex justify-center bg-surface pt-2.5">
                <div className="h-4 w-24 rounded-full bg-ink" aria-hidden />
              </div>

              {/* Chat header */}
              <div className="flex items-center gap-2.5 border-b border-border px-4 py-3">
                <ChevronLeft className="size-4 text-ink-muted" aria-hidden />
                <Avatar name={name || "Support Assistant"} size="sm" />
                <div className="min-w-0 flex-1">
                  <div className="truncate text-xs font-semibold text-ink">{name.trim() || "Support Assistant"}</div>
                  <div className="flex items-center gap-1 text-[11px] capitalize text-success-text">
                    <span className="size-1.5 rounded-full bg-success" aria-hidden />
                    {tone} · Online
                  </div>
                </div>
              </div>

              {/* Messages */}
              <div className="flex h-[320px] flex-col gap-3 overflow-y-auto bg-background/50 p-3.5">
                <div className="flex items-end gap-2">
                  <Avatar name={name || "Support Assistant"} size="sm" />
                  <div className="max-w-[82%] rounded-2xl rounded-bl-sm bg-surface-muted px-3 py-2 text-xs leading-relaxed text-ink">
                    {welcomeMessage.trim() || "Hello! How can I help you today?"}
                  </div>
                </div>

                {previewMessages.map((m, idx) =>
                  m.role === "user" ? (
                    <div key={idx} className="flex justify-end">
                      <div className="max-w-[80%] rounded-2xl rounded-br-sm bg-primary px-3 py-2 text-xs leading-relaxed text-primary-foreground">
                        {m.text}
                      </div>
                    </div>
                  ) : (
                    <div key={idx} className="flex items-end gap-2">
                      <Avatar name={name || "Support Assistant"} size="sm" />
                      <div className="max-w-[82%] rounded-2xl rounded-bl-sm bg-surface-muted px-3 py-2 text-xs leading-relaxed text-ink">
                        {m.text}
                      </div>
                    </div>
                  ),
                )}
              </div>

              {/* Preview input */}
              <form onSubmit={sendPreview} className="flex items-center gap-2 border-t border-border bg-surface p-2.5">
                <input
                  type="text"
                  aria-label="Preview message"
                  placeholder="Try a message..."
                  value={previewInput}
                  onChange={(e) => setPreviewInput(e.target.value)}
                  className="h-8 flex-1 rounded-full border border-border bg-background px-3 text-xs text-ink placeholder:text-ink-muted focus:border-primary focus:outline-none"
                />
                <button
                  type="submit"
                  aria-label="Send preview message"
                  className="flex size-8 shrink-0 items-center justify-center rounded-full bg-primary text-primary-foreground hover:bg-primary-hover"
                >
                  <Send className="size-3.5" aria-hidden />
                </button>
              </form>
            </div>
          </aside>
        </div>
      )}
    </div>
  );
}
