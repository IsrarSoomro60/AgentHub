export type Role = "viewer" | "member" | "admin" | "owner";

export interface User {
  id: string;
  is_platform_admin?: boolean;
  email: string;
  full_name: string;
  phone: string;
  avatar_url: string;
  timezone: string;
  email_verified: boolean;
  date_joined: string;
}

export interface Plan {
  code: string;
  name: string;
  [key: string]: unknown;
}

export interface Organization {
  id: string;
  name: string;
  slug: string;
  business_name: string;
  industry: string;
  website_url: string;
  plan: Plan | null;
  config: Record<string, unknown>;
  created_at: string;
}

export interface Membership {
  organization: Organization;
  role: Role;
}

export interface Tokens {
  access: string;
  refresh: string;
}

/** What /me/, login and register return (login and register also carry `tokens`). */
export interface AuthPayload {
  user: User;
  organizations: Membership[];
  tokens?: Tokens;
}

export interface Paged<T> {
  count: number;
  next: string | null;
  previous: string | null;
  results: T[];
}

export interface Faq { question: string; answer: string }

export interface Website {
  id: string;
  name: string;
  url: string;
  company_name: string;
  industry: string;
  description: string;
  contact_email: string;
  contact_phone: string;
  address: string;
  business_hours: Record<string, string>;
  timezone: string;
  products_services: { name: string; description?: string; price?: string }[];
  faqs: Faq[];
  social_links: Record<string, string>;
  custom_instructions: string;
  allowed_domains: string[];
  agents_count: number;
  knowledge_bases_count: number;
  created_at: string;
  updated_at: string;
}

export interface KnowledgeBase {
  id: string;
  name: string;
  description: string;
  website: string | null;
  sources_count: number;
  chunks_count: number;
  created_at: string;
}

export type SourceType = "website_crawl" | "url" | "pdf" | "document" | "text" | "faq" | "product";
export type SourceStatus = "pending" | "processing" | "indexed" | "failed";

export interface KnowledgeSource {
  id: string;
  knowledge_base: string;
  source_type: SourceType;
  title: string;
  url: string;
  text_content: string;
  file_name: string;
  options: Record<string, unknown>;
  managed: boolean;
  status: SourceStatus;
  error: string;
  chunk_count: number;
  last_synced_at: string | null;
  created_at: string;
}

export interface SearchHit { chunk_id: string; score: number; content: string; source_id: string; source_title: string; source_url: string }

export type AgentStatus = "draft" | "testing" | "published" | "paused" | "archived";
export type AgentType = "chatbot" | "voice" | "conversational";

export interface HandoffConfig {
  enabled: boolean; method: string; email: string; phone: string; form_url: string; crm_webhook_url: string; message: string; triggers: string[];
}
export interface LeadConfig { enabled: boolean; fields: string[]; required_fields: string[]; prompt: string; success_message: string }
export interface WidgetConfig {
  name: string; avatar_url: string; theme: { primary_color: string; mode: string }; position: string; size: string;
  suggested_questions: string[]; show_branding: boolean; brand_name: string;
}
export interface EscalationRule { condition: string; action: string }

export interface Agent {
  id: string;
  public_key: string;
  website: string;
  website_name: string;
  name: string;
  description: string;
  agent_type: AgentType;
  status: AgentStatus;
  published_at: string | null;
  llm_provider: string;
  model: string;
  temperature: number;
  max_tokens: number;
  system_instructions: string;
  personality: string;
  tone: string;
  language: string;
  knowledge_bases: string[];
  welcome_message: string;
  conversation_rules: string;
  business_information: string;
  faqs: Faq[];
  restricted_topics: string[];
  escalation_rules: EscalationRule[];
  handoff_config: HandoffConfig;
  lead_config: LeadConfig;
  widget_config: WidgetConfig;
  voice_config: Record<string, unknown>;
  conversations_count: number;
  leads_count: number;
  created_at: string;
  updated_at: string;
}

export interface ReadinessItem { code: string; message: string; field?: string }
export interface Readiness { ready: boolean; errors: ReadinessItem[]; warnings: ReadinessItem[] }

export interface CatalogEntry {
  kind: string; name: string; display_name: string; implemented: boolean; configured: boolean; enabled: boolean; is_default: boolean;
  models: { id: string; label: string }[]; default_model: string; voices: string[];
}
export interface Catalog { providers: Record<string, CatalogEntry[]>; defaults: Record<string, string> }

// ---- 11C: test chat, test call, install code
export interface ChatMessage { id: string; role: "user" | "assistant" | "system"; content: string; created_at: string; error?: string; sources?: ChatSource[] }
export interface ChatSource { chunk_id: string; score: number; source_id: string; source_title: string; source_url: string }
export interface ChatReply { conversation_id: string; reply: ChatMessage; sources: ChatSource[]; handoff: boolean }
export interface EmbedInfo { public_key: string; script_url: string; snippet: string; live: boolean; allowed_domains: string[]; notes: string[] }
export interface CallInfo { id: string; status: string; started_at: string; ended_at: string | null; duration_seconds: number | null; outcome?: string }
export interface CallLimits { max_duration_seconds: number; seconds_left: number; silence_timeout_seconds: number; allow_interruptions: boolean }
export interface CallTurn {
  call: CallInfo; text: string; user_text: string; ended: boolean; outcome: string; handoff: boolean; transfer_phone: string; fallback: boolean; error: string;
  audio: { content_type: string; base64: string; latency_ms: number } | null; sources: ChatSource[]; limits: CallLimits; timings?: Record<string, number>;
}
export interface VoiceConfig {
  stt_provider: string; stt_model: string; tts_provider: string; tts_model: string; tts_voice: string; accent: string; speed: number; greeting: string;
  conversation_flow: string; fallback_message: string;
  call_behavior: { max_duration_seconds: number; silence_timeout_seconds: number; allow_interruptions: boolean };
  transfer: { enabled: boolean; phone: string };
  business_hours: { mode: string; outside_hours_message: string };
}

// ---- 11D: conversations, leads, analytics
export type Channel = "widget" | "playground" | "voice" | "api";
export interface ConversationRow {
  id: string; agent: string; agent_name: string; channel: Channel; status: "active" | "ended" | "handed_off"; started_at: string; ended_at: string | null;
  duration_seconds: number | null; visitor_name: string; visitor_email: string; message_count: number; first_question: string; lead_count: number; has_lead: boolean;
  handoff_requested: boolean; handoff_reason: string; outcome: string; rating: number | null;
}
export interface LeadRef { id: string; name: string; email: string; phone: string; company: string; created_at: string }
export interface ConversationDetail extends ConversationRow {
  page_url: string; rating_comment: string; summary: string; total_tokens: number; average_response_ms: number | null; leads: LeadRef[]; messages: ChatMessage[];
}
export interface Lead {
  id: string; agent: string; agent_name: string; conversation: string | null; name: string; email: string; phone: string; company: string; requirements: string;
  source: string; created_at: string; updated_at: string;
}
export interface Period { from: string; to: string; days: number }
export interface Totals {
  conversations: number; messages_from_visitors: number; average_messages_per_conversation: number; average_duration_seconds: number | null; unique_users: number;
  calls: number; total_call_seconds: number; average_call_seconds: number | null; leads: number; conversion_events: number; lead_conversion_rate: number | null;
  handoffs: number; handoff_rate: number | null; resolution_rate: number | null; rated_conversations: number; average_rating: number | null;
  answered_questions: number; unanswered_questions: number; unanswered_rate: number | null; tokens_used: number; average_response_ms: number | null;
}
export interface Overview { period: Period; totals: Totals; previous: Pick<Totals, "conversations" | "leads" | "handoffs" | "average_rating">; outcomes: Record<string, number>; channels: Record<string, number>; ratings: Record<string, number> }
export interface DayPoint { date: string; conversations: number; calls: number; messages: number; leads: number; handoffs: number }
export interface QuestionRow { question: string; count: number; last_asked: string; agents: string[] }
export interface AgentStat { agent: string; agent_name: string; conversations: number; handoffs: number; resolution_rate: number | null; average_rating: number | null; rated_conversations: number; leads: number; unanswered_rate: number | null }
export interface DashboardData {
  agents: { total: number; active: number; by_status: Record<string, number>; by_type: Record<string, number> };
  totals: { conversations: number; calls: number; leads: number; handoffs: number };
  today: { conversations: number; leads: number };
  usage: { month_start: string; ai_replies: number; tokens: number };
  recent_conversations: ConversationRow[];
}

// ---- 11E: settings and platform admin
export interface Member { id: string; user: User; role: Role; created_at: string }
export interface ApiKeyRow { id: string; name: string; prefix: string; scopes: string[]; status: "active" | "revoked"; created_at: string; last_used_at: string | null; revoked_at: string | null }
export interface PlanItem { key: string; label: string; limit: number | null; used: number; remaining: number | null; percent: number | null; status: "ok" | "near" | "reached" | "unlimited" }
export interface PlanReport { plan: { code: string; name: string; price_monthly: string } | null; enforced: boolean; month_start: string; items: PlanItem[] }
export interface AdminOverview {
  period: Period; users: { total: number; active: number; suspended: number }; organizations: { total: number; suspended: number }; websites: number;
  agents: { total: number; by_status: Record<string, number> }; conversations: { total: number; in_period: number; calls_in_period: number }; leads: number;
  usage_in_period: { ai_replies: number; tokens: number }; errors_last_24h: { agent_errors: number; platform_errors: number };
  daily: { date: string; new_users: number; new_organizations: number; conversations: number }[];
}
export interface AdminUser { id: string; email: string; full_name: string; is_active: boolean; is_superuser: boolean; email_verified: boolean; date_joined: string; last_login: string | null; organizations: unknown[] }
export interface AdminOrg {
  id: string; name: string; slug: string; is_active: boolean; plan: { code: string; name: string } | null; members_count: number; websites_count: number; agents_count: number; conversations_count: number; created_at: string;
  business_name?: string; industry?: string; website_url?: string; members?: { id: string; email: string; full_name: string; role: Role; is_active: boolean }[]; usage?: PlanReport;
}
export interface AdminPlan { id: string; code: string; name: string; limits: Record<string, number | null>; price_monthly: string; is_active: boolean; organizations_count: number; created_at: string }
export interface UsageRow { organization: { id: string; name: string; plan: string | null; is_active: boolean }; conversations: number; calls: number; call_minutes: number; ai_replies: number; tokens: number; leads: number }
export interface PlatformLogRow { id: string; created_at: string; level: string; source: string; message: string; context: Record<string, unknown>; organization: { id: string; name: string } | null }
export interface ErrorKind { kind: "agent" | "platform"; name: string; count: number; organizations: number; last_seen: string; example: string }
