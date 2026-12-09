# AI Voice Agent & Conversational AI Platform

Multi-tenant platform for creating, testing and embedding AI chatbots and voice agents.

**Stack:** Django 5 + Django REST Framework, PostgreSQL + pgvector, Redis + Celery, JWT auth.

## Structure

```
ai-platform/
├── docker-compose.yml        # development: Postgres (pgvector), Redis, backend, Celery worker
├── compose.prod.yml          # production: + beat, nginx, health checks, no published db/redis ports
├── .env.prod.example         # production settings template (copy to .env.prod)
├── deploy/                   # nginx configs, backup.sh, restore.sh
├── docs/DEPLOY.md            # step-by-step server guide
├── backend/
│   ├── config/               # settings, urls, celery
│   └── apps/
│       ├── core/             # base models, ProviderConfig, PlatformLog, /health, safety checks, logging, retention
│       ├── platformadmin/    # platform admin panel API (/api/v1/platform/)
│       ├── analytics/        # dashboard and analytics API
│       ├── accounts/         # User, Organization, Membership, Plan, APIKey
│       ├── websites/         # Website / business profile
│       ├── knowledge/        # KnowledgeBase, KnowledgeSource, Chunk (vectors)
│       ├── providers/        # AI provider layer: LLM / STT / TTS interfaces, catalog, registry
│       ├── agents/           # Agent (chat / voice / conversational) + config
│       ├── conversations/    # Conversation, Message, Lead, AgentLog, chat engine, playground
│       ├── widget/           # public visitor API + widget.js (the embeddable chat)
│       └── voice/            # voice calls: call engine, call API, the /voice-test/ page
└── frontend/                 # dashboard: React + TypeScript + Tailwind (Phase 11)
```

## Multi-tenancy

Every tenant-owned model extends `TenantModel` (`organization` FK + UUID pk). Queries must be scoped with
`Model.objects.for_organization(org)`. Phase 2 adds the request-level tenant resolution and permissions.

## Run (Docker)

```bash
docker compose up --build
docker compose exec backend python manage.py createsuperuser
```

- API health: http://localhost:8000/api/v1/health/
- API docs: http://localhost:8000/api/docs/
- Django admin: http://localhost:8000/admin/

This is the development setup. For a server, see **docs/DEPLOY.md** and the Deployment section below.

## Run (local)

```bash
cd backend
cp .env.example .env
pip install -r requirements.txt
python manage.py migrate        # needs Postgres with the pgvector extension available
python manage.py runserver
```

## Auth API (Phase 2)

All routes are under `/api/v1/`. Send `Authorization: Bearer <access>`. If a user belongs to more than one
organization, also send `X-Organization: <org id or slug>`.

| Method | Route | Purpose |
|---|---|---|
| POST | `auth/register/` | Create account + organization (user becomes owner), sends verification email |
| POST | `auth/login/` | Email + password, returns `tokens`, `user`, `organizations` |
| POST | `auth/refresh/` | New access token from refresh token |
| POST | `auth/logout/` | Blacklists the refresh token |
| POST | `auth/verify-email/` | `{token}` from the email link |
| POST | `auth/resend-verification/` | Send the verification email again |
| POST | `auth/forgot-password/` | `{email}` always answers 200 |
| POST | `auth/reset-password/` | `{uid, token, new_password}` |
| POST | `auth/change-password/` | `{current_password, new_password}` |
| GET/PATCH | `me/` | Profile |
| GET/PATCH | `organization/` | Company / business profile (PATCH needs admin or owner) |
| GET/PATCH/DELETE | `organization/members/` | Team members and roles (admin or owner) |

Emails print to the backend console in development (`docker compose logs backend`).

### Tenant isolation rules
- The active organization comes from the user's membership, never from request data.
- Tenant ViewSets extend `TenantModelViewSet` (`apps/core/tenancy.py`): every query is filtered by
  `request.organization`, and new rows are always created inside it.
- Roles: owner > admin > member > viewer. Reads need viewer, writes need member by default.

## Websites API (Phase 3)

| Method | Route | Purpose |
|---|---|---|
| GET | `websites/` | List. Params: `search`, `industry`, `ordering` |
| POST | `websites/` | Add a website / business (also creates its knowledge base) |
| GET/PUT/PATCH | `websites/{id}/` | View / edit |
| DELETE | `websites/{id}/` | Delete with its agents; its knowledge bases are kept (admin or owner) |

Fields: name, url, company_name, industry, description, contact_email, contact_phone, address,
business_hours (`{"mon": "09:00-17:00", "sun": "closed"}`), timezone, products_services, faqs
(`[{"question", "answer"}]`), social_links, custom_instructions, allowed_domains (sites allowed to embed the widget).
The same URL cannot be added twice inside one organization.

## Knowledge base API (Phase 4)

Pipeline: source -> clean text -> chunks -> embeddings -> pgvector -> similarity search.
Adding a website creates its knowledge automatically: a crawl of the site plus a "business profile" built from the
details you typed in. Editing the website refreshes only what changed.

| Method | Route | Purpose |
|---|---|---|
| GET/POST | `knowledge-bases/` | List / create (filter `?website=<id>`) |
| POST | `knowledge-bases/{id}/search/` | `{query, top_k}` returns the best matching chunks |
| POST | `knowledge-bases/{id}/resync/` | Re-index every source |
| DELETE | `knowledge-bases/{id}/` | Admin or owner only |
| GET/POST | `knowledge-sources/` | List (`?knowledge_base=&source_type=&status=`) / add a source |
| PATCH/DELETE | `knowledge-sources/{id}/` | Update (content changes re-index) / delete |
| POST | `knowledge-sources/{id}/resync/` | Fetch and re-index this source |

Source types and the fields they need:

| `source_type` | Fields |
|---|---|
| `website_crawl` | `url`, optional `max_pages` (default 20, max 100), `max_depth` (default 2, max 3) |
| `url` | `url` (one page) |
| `pdf` | `file` (multipart upload, `.pdf`, max 10 MB) |
| `document` | `file` (`.txt` or `.md`) |
| `text` | `text_content` |
| `faq` | `faqs: [{question, answer}]` |
| `product` | `items: [{name, description, price}]` |

Indexing runs in the background (Celery). Watch `status` (`pending`, `processing`, `indexed`, `failed`), `error`,
`chunk_count` and `last_synced_at`. A failed re-sync keeps the old knowledge.

**Embeddings.** `EMBEDDING_PROVIDER=auto` uses OpenAI when `OPENAI_API_KEY` is set, otherwise a built-in local
embedding that needs no key (matches shared words, not meaning, so use OpenAI for real quality). If you change
the provider or model, re-sync the sources: vectors from different models are never mixed.

**Crawler safety.** The server only fetches public http(s) addresses on ports 80/443; localhost, private networks and
cloud metadata addresses are blocked on every redirect. It follows robots.txt, stays on one site, and caps page size.
For local development only, set `KNOWLEDGE_ALLOW_PRIVATE_URLS=True`.

## AI providers (Phase 5A)

The platform never talks to one AI vendor directly. Everything goes through small interfaces in `apps/providers/`
(LLM, speech-to-text, text-to-speech), so a provider can be added or swapped without touching the rest of the app.

| Method | Route | Purpose |
|---|---|---|
| GET | `ai/providers/` | Providers the dashboard can offer: `implemented`, `enabled`, `configured`, suggested models, defaults |

| Kind | Providers | Status |
|---|---|---|
| LLM | `openai`, `anthropic`, `google`, `local` (any OpenAI-compatible server such as Ollama or vLLM), `demo` | working |
| Speech to text | `openai` (Whisper, GPT-4o Transcribe), `deepgram`, `assemblyai`, `demo` | working (Phase 8A) |
| Text to speech | `elevenlabs`, `openai`, `azure`, `google`, `demo` | working (Phase 8A) |

**Keys and defaults** (put them in `backend/.env.example`, which Docker reads, or `backend/.env` when running locally):
`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY`, `LOCAL_LLM_BASE_URL` (from Docker use
`http://host.docker.internal:11434/v1`), `DEFAULT_LLM_PROVIDER` (empty = first provider that has a key, else `demo`),
`OPENAI_DEFAULT_MODEL`, `ANTHROPIC_DEFAULT_MODEL`, `GOOGLE_DEFAULT_MODEL`. API keys are never returned by any endpoint.

**Demo model.** With no key at all, the `demo` provider answers by quoting the best matching knowledge passages. It lets
you try crawl -> knowledge -> agent -> test without any account. It does not write natural answers.

**Model names are suggestions.** Providers rename and retire models often, so any valid model id can be used; change the
suggested defaults with the `*_DEFAULT_MODEL` settings. Newer OpenAI models (GPT-5/6, o-series) take different request
parameters; if any model refuses a setting the provider adapts and retries automatically.

**Platform admin.** In the Django admin, Core > Provider configs can switch a provider off, mark a default, rename it
or suggest extra models (`{"models": ["id", {"id": "x", "label": "X"}]}`).

**Failures.** Rate limits and outages are retried with a short back-off. Errors shown to users never contain keys or raw
provider output.

**Using it from code**

```python
from apps.providers.base import ChatMessage
from apps.providers.registry import get_llm_provider

provider = get_llm_provider("anthropic")          # raises ProviderNotConfigured when the server has no key
result = provider.complete([ChatMessage("system", "You are helpful."), ChatMessage("user", "Hi")], model="claude-haiku-5-5")
print(result.text, result.prompt_tokens, result.completion_tokens, result.latency_ms)
```

**Adding a provider:** write a class with `complete()` in `apps/providers/llm.py`, register it in `registry.py`, and add
a `ProviderSpec` in `catalog.py`.

Run the tests: `docker compose exec backend python manage.py test`

## Agents API (Phase 5B)

An agent is one configured chatbot / voice agent that belongs to a website. Flow: **Create -> Configure -> Test -> Publish -> Embed**.

| Method | Route | Purpose |
|---|---|---|
| GET | `agents/` | List. Params: `website`, `agent_type`, `status`, `search`, `ordering`, `include_archived=true` |
| POST | `agents/` | Create. Only `website` and `name` are required; instructions, welcome message and settings get defaults |
| GET/PUT/PATCH | `agents/{id}/` | View / edit (PATCH merges settings objects, `null` resets a key, PUT replaces) |
| DELETE | `agents/{id}/` | Admin or owner; not while published |
| POST | `agents/{id}/test/` | Move to `testing` (playground) |
| POST | `agents/{id}/publish/` | Go live. Admin or owner; blocked while the readiness check has errors |
| POST | `agents/{id}/pause/` `archive/` `restore/` | Pause, archive, or bring an archived agent back as a draft |
| POST | `agents/{id}/duplicate/` | Copy into a new draft (`{"name"}` optional) |
| GET | `agents/{id}/readiness/` | Checklist: `errors` block publishing, `warnings` are advice |
| GET | `agents/{id}/logs/` | Activity log (status changes, edits) |

Status moves: `draft <-> testing -> published <-> paused`, any -> `archived`, `archived -> draft`. Invalid moves answer 409.
`status` cannot be set by editing; `website` and `agent_type` are fixed after creation. An agent name is unique per website
(ignoring case) among non-archived agents.

Settings objects (unknown keys are rejected with the list of allowed ones): `handoff_config`, `lead_config`, `widget_config`,
`voice_config`, plus `faqs`, `restricted_topics`, `escalation_rules`. Models are checked against `GET ai/providers/`.

## Chat engine and playground (Phase 6)

Try an agent from the dashboard before publishing it. One message in, one answer out:
safety rules -> knowledge search -> prompt (agent settings + history + passages) -> AI model -> saved with usage.

| Method | Route | Purpose |
|---|---|---|
| POST | `agents/{id}/chat/` | `{message, conversation_id?}`. Member role or above. Answers with `reply`, `sources`, `handoff` |
| GET | `conversations/` | List (`?agent=`, `?channel=`) |
| GET | `conversations/{id}/` | Conversation with all its messages (tokens, latency, model, sources) |
| DELETE | `conversations/{id}/` | Playground test conversations only |

- Works on draft, testing, published and paused agents (not archived). Playground chats are private to the person who started them.
- The agent's instructions, personality, tone, language, rules, restricted topics, business information and FAQs are put into the system prompt. Knowledge passages travel with the newest question; the model is told to say "I don't know" instead of inventing answers.
- **Restricted topics** and **"talk to a human"** (when handoff is enabled with the `customer_requests_human` trigger) are handled by fixed rules before the AI is called, so they cannot be talked around. A handoff marks the conversation `handed_off`.
- If the AI provider fails, the answer is a 503 with a safe message (no keys, no raw provider text). The failure is written to the agent log and a retry works.
- Limits (settings): `CHAT_HISTORY_MESSAGES` 12, `CHAT_TOP_K` 5, `CHAT_MIN_SCORE` 0.1, `CHAT_MAX_MESSAGE_CHARS` 2000, `CHAT_MAX_CONVERSATION_MESSAGES` 200, throttle `playground` 30/min per user.
- Not in this phase: token-by-token streaming (answers arrive whole) and lead capture inside the chat. Both are planned for later phases.

## Embed widget (Phase 7)

The last step of Create -> Configure -> Test -> Publish -> **Embed**. A customer pastes one line into their website:

```html
<script src="https://YOUR-SERVER/widget.js" data-agent="agt_..." async></script>
```

`GET agents/{id}/embed/` returns the exact snippet for an agent (and tells you why it would not show yet).
Set `PUBLIC_BASE_URL` to the address visitors use to reach your server.

| Method | Route | Who | Purpose |
|---|---|---|---|
| GET | `agents/{id}/embed/` | member of the organization | Snippet, public key, readiness notes |
| POST | `agents/{id}/rotate-key/` | admin or owner | New public key; the old snippet stops working at once |
| GET | `/widget.js` | anyone | The widget script (cacheable, no secrets) |
| GET | `public/agents/{key}/config/` | visitor | Name, welcome message, look (colour, position, size, suggested questions) |
| POST | `public/agents/{key}/chat/` | visitor | `{message, visitor_id, conversation_id?, page_url?}` -> reply |
| GET | `public/agents/{key}/conversations/{id}/?visitor_id=` | visitor | History, so a page reload keeps the chat |

**What visitors can and cannot see.** Only a *published* chat or conversational agent answers; draft, testing, paused,
archived and voice-only agents look like "not found". Visitors never receive instructions, business information,
tokens, models, sources, the CRM address or any id of your organization. Handoff replies include only the contact
options you configured (email, phone, form link).

**Who may embed it.** If the website has `allowed_domains`, the calling page's domain (or a subdomain of it) must be on
the list; other sites get 403 and the browser blocks the answer (CORS). With an empty list any site may embed the widget,
and the readiness check warns about it. A browser's Origin header proves nothing for non-browser callers (curl), so
the real protection against abuse is the rate limits:
`widget` 30 messages/min per IP, `widget_read` 120/min per IP, and `WIDGET_AGENT_HOURLY_LIMIT` (600) messages per agent
per hour in total, however many visitors or addresses are used.

**Visitors are anonymous.** The widget makes a random `visitor_id` in the browser and sends it with every request. A
conversation can only be read or continued by the visitor id that started it. Widget chats appear in `conversations/`
with channel `widget`.

**The widget itself** (`apps/widget/widget.js`, no dependencies): floating button and panel inside a shadow root (the
page's CSS cannot break it), colour / light-dark-auto / position / size / avatar / suggested questions / branding from
`widget_config`, remembers the conversation across page loads, shows human-handoff contact options, works on phones
(full screen) and with the keyboard (Enter sends, Esc closes). Visitor text and AI answers are inserted as plain text
only, with web links made clickable safely. Developers can call `AIWidget.open()` and `AIWidget.close()`.

If the agent is unpublished or the site is not allowed, the widget simply does not appear (a note is written to the
browser console).

## Speech providers and voice preview (Phase 8A)

The voice agent hears with a speech-to-text (STT) provider and speaks with a text-to-speech (TTS) provider. Both are
provider-agnostic, exactly like the AI models: a voice agent stores which provider, model and voice it uses in its
`voice_config`, and any provider can be swapped without code changes.

| Kind | Provider | Key (`backend/.env.example`) | Notes |
|---|---|---|---|
| STT | `openai` | `OPENAI_API_KEY` | Whisper / GPT-4o Transcribe. One key also covers OpenAI text-to-speech |
| STT | `deepgram` | `DEEPGRAM_API_KEY` | model `nova-3` |
| STT | `assemblyai` | `ASSEMBLYAI_API_KEY` | uploads, then waits for the transcript (up to `SPEECH_POLL_TIMEOUT` s); language is detected from the audio |
| STT | `demo` | none | Understands **typed text only** (for trying the flow); cannot understand real audio |
| TTS | `openai` | `OPENAI_API_KEY` | voices alloy, echo, fable, onyx, nova, shimmer |
| TTS | `elevenlabs` | `ELEVENLABS_API_KEY` | `voice` is a voice id from your ElevenLabs library; speed is limited to 0.7 to 1.2 |
| TTS | `azure` | `AZURE_SPEECH_KEY` + `AZURE_SPEECH_REGION` | voice names like `en-US-JennyNeural`, `ur-PK-UzmaNeural` |
| TTS | `google` | `GOOGLE_API_KEY` | Google Cloud Text-to-Speech must be switched on for the key; voices like `en-US-Neural2-F` |
| TTS | `demo` | none | Makes a short run of beeps, one per word. Proves the audio path, is not a voice |

With **no keys at all** new voice agents use the two demo providers, so you can try everything except a real voice.
The cheapest way to get a real voice end to end is one `OPENAI_API_KEY` (STT + TTS + the AI model).

| Method | Route | Purpose |
|---|---|---|
| POST | `agents/{id}/voice/preview/` | `{"text"?}` (max 300 characters, default: the call greeting). Returns the audio in the agent's configured voice. Member role or above, 20 per minute |

Voice settings (`voice_config`) are checked when you save them: providers must exist and be enabled, speed 0.5 to 2.0,
and changing a provider resets its model and voice to that provider's defaults. The readiness check reports a voice
provider without a key as an error, and warns while a demo provider is selected.

Limits: recordings up to `SPEECH_MAX_AUDIO_BYTES` (10 MB; webm, ogg, wav, mp3, mp4/m4a, flac), text to speak up to 4000
characters. Provider errors are shown without keys or raw provider text, and rate limits and outages are retried.

## Voice calls (Phase 8B)

A call is a conversation with channel `voice`: speak, get an answer, hear it, hang up. Only the words are stored (not
the audio), so the transcript, token use, response times and agent log work like the chat ones. Calls go turn by turn:
the browser sends one recording per turn and plays the answer, so no long-lived connection is needed.

**Try it:** open `http://localhost:8000/voice-test/`, sign in, pick a voice agent and press **Start Call**. The page
records from the microphone, stops when you pause, sends the turn, plays the answer and listens again. Speak over the
agent to interrupt it (when `allow_interruptions` is on), or type instead (untick the microphone box). Use headphones.
Without any speech keys the built-in demo cannot understand audio: untick the microphone and type, or add a
speech-to-text key (for example `OPENAI_API_KEY`).

| Method | Path | What it does |
|---|---|---|
| POST | `agents/{id}/calls/` | Start a call. Body `{"ignore_business_hours"?: true}` (testing only). Returns the spoken greeting |
| POST | `calls/{id}/turn/` | One exchange. Multipart field `audio` (the recording) or `text`, or nothing when the caller stayed silent |
| POST | `calls/{id}/end/` | Hang up (safe to repeat) |
| GET | `calls/{id}/` | Status, length, outcome and transcript |

Every start/turn reply holds: `text` (what the agent says), `user_text` (what it heard), `audio` (`content_type` and
`base64`; `null` if the voice failed, with the reason in `error`), `ended`, `outcome`, `handoff`, `transfer_phone`,
`fallback`, `timings` (`stt_ms`, `ai_ms`, `tts_ms`, `total_ms`), `sources` and `limits` (`seconds_left`,
`silence_timeout_seconds`, `allow_interruptions`).

**Rules (from the agent's `voice_config`)**

- `business_hours.mode = website_hours`: outside the website's hours (in its time zone; days not listed count as
  closed) the agent says `outside_hours_message` and hangs up. Outcome `outside_hours`.
- `call_behavior.max_duration_seconds`: the call ends politely at that length. Outcome `time_limit`.
- `call_behavior.silence_timeout_seconds`: how long the client waits for speech before sending an empty turn. The agent
  then says `fallback_message`; after 3 silences in a row it hangs up. Outcome `no_response`.
- A failed speech-to-text or AI step also gets `fallback_message`; 3 failures in a row end the call (`error`). If only
  the voice fails, the text answer still comes back.
- `transfer.enabled`: when the caller asks for a person the agent says so, the call ends and `transfer_phone` is
  returned (outcome `transferred`). The agent's chat handoff rules also end a call (outcome `handoff`).
- Restricted topics, knowledge search and answers behave exactly as in chat. For calls the model is told to answer in
  one to three short spoken sentences, and markdown and links are removed before speaking.
- Calls nobody is on any more (tab closed, connection lost) are closed as `abandoned` after
  `VOICE_STALE_CALL_SECONDS` (300). This happens whenever a call starts in that organization. To also run it on a
  schedule use `python manage.py close_stale_calls` (cron) or the Celery task `voice.close_stale_calls`.

Access: starting a call and sending turns needs member role or above (they cost AI usage) and only the person who
started a call can control it. Starting is limited to 20 per minute and turns to 60 per minute. Any member of the
organization can read the transcript, and finished calls appear in `conversations/?channel=voice`.

## Finding conversations, ending and rating chats (Phase 9A)

`GET conversations/` lists chats, playground tests and voice calls of the organization. Every filter is optional and
they combine. A wrong value is a 400 that says what is allowed.

| Parameter | Meaning |
|---|---|
| `search` | words in any message (question or answer), or in the visitor's name / email (max 200 characters) |
| `agent`, `channel`, `status`, `outcome` | exact match (`channel`: widget, playground, voice, api) |
| `handoff` | `true` / `false`: a person was asked for |
| `rated`, `rating`, `min_rating`, `max_rating` | rated or not, exact rating (1-5), or a range |
| `has_lead` | `true` / `false`: contact details were collected |
| `date_from`, `date_to` | `2026-10-24` or `2026-10-24T09:30:00Z` (UTC). A plain `date_to` includes the whole day |
| `ordering` | `started_at`, `duration_seconds`, `message_count`, `rating`; a leading `-` reverses it. Default: newest first |

Each row has: agent, channel, status, start and end time, `duration_seconds`, visitor name and email, `message_count`,
`first_question`, `lead_count` / `has_lead`, handoff, `outcome` and `rating`. The detail adds the page address, the
rating comment, `total_tokens`, `average_response_ms`, the leads and the full transcript.

`PATCH conversations/{id}/` (member role or above) lets a person correct the `outcome` or write a `summary`. Nothing else
can be changed. Outcomes: `resolved`, `lead_captured`, `handoff`, `abandoned`, `unresolved` for chats, and `completed`,
`outside_hours`, `no_response`, `time_limit`, `transferred`, `too_long`, `error`, `failed` for calls.

**How the outcome is decided** when a chat ends and nobody has set one: a captured lead means `lead_captured`; otherwise
a hand-off means `handoff`; otherwise a chat where the visitor asked something and got an answer is `resolved`; anything
else is `abandoned`. A hand-off keeps its `handed_off` status when the chat ends.

**Visitor endpoints** (no login; same rules as the chat: published agent, allowed website, visitor id, rate limit)

| Method | Path | Body |
|---|---|---|
| POST | `public/agents/{key}/conversations/{id}/end/` | `{"visitor_id"}`. Ends the chat; repeating it changes nothing. A new message to an ended chat is a 409 |
| POST | `public/agents/{key}/conversations/{id}/rating/` | `{"visitor_id", "rating": 1-5, "comment"?}` (max 1000). A new rating replaces the old one; only chats that got an answer can be rated |

The widget has an **End chat** button (after the first answer). It ends the chat and shows a five-star rating with an
optional comment, then offers "Start a new chat". If the server closed a chat in the meantime, the widget shows the
conversation as ended with the same offer.

**Forgotten chats**: a text chat nobody wrote in for `CHAT_STALE_CONVERSATION_SECONDS` (24 hours) is closed at its last
message with an automatic outcome. This happens whenever a new visitor chat starts in that organization (at most every
five minutes). To also run it on a schedule: `python manage.py close_stale_conversations` (cron) or the Celery task
`conversations.close_stale`.

## Lead capture, leads and handoff delivery (Phase 9B)

**Lead capture in the conversation** (chat, playground, API and voice calls) follows the agent's `lead_config`
(`enabled`, `fields` from name/email/phone/company/requirements, `required_fields`, `prompt`, `success_message`). It is
rule based, not an LLM decision, so it behaves the same with every provider:

- It starts when the visitor asks to be contacted ("call me", "contact me", "I want a quote"). After a buying question
  such as pricing or a demo, the answer is given first and one offer is added ("Would you like our team to contact you?").
  An ignored or declined offer is not repeated.
- Questions come in a fixed order (name, email, phone, company, requirements). Each answer is checked; a wrong one is
  explained and asked again, and after three tries an optional field is dropped, while a required one ends the flow
  politely. Optional fields can be skipped, required ones cannot. "never mind" cancels, and the visitor can restart later.
- A question asked in the middle is answered normally, then the pending question is repeated.
- By voice, spoken forms are understood: "ahmed at example dot com", "zero three one one ...", "john dot smith at ...".
- One lead per conversation. The lead's source is `chatbot`, `playground`, `api` or `voice` by channel. A conversation
  with a lead gets the outcome `lead_captured`, and the visitor name and email are copied to the conversation.

**Contact form for the website** (the widget's "Contact us" button): `GET public/agents/{key}/config/` now includes `lead`
(`{"enabled": false}` or `enabled`, `fields`, `required_fields`, `success_message`).

| Method | Path | Notes |
|---|---|---|
| POST | `public/agents/{key}/leads/` | `{"visitor_id", "conversation_id"?, name?, email?, phone?, company?, requirements?}`. Same validation as in the chat; only configured fields are used. 201 when created, 200 when the same conversation's lead was updated, 409 if the agent does not collect leads. At most `WIDGET_AGENT_HOURLY_LEADS` (100) per agent per hour. Same origin rules as the other public routes |

**Leads API** (organization members; `X-Organization` as everywhere): `GET /api/v1/leads/` with filters `search`,
`agent`, `conversation`, `source`, `has_email`, `has_phone`, `date_from`, `date_to` and `ordering` (`created_at`, `name`);
`POST` adds a lead by hand (source `manual`, needs a name, email or phone; agent and conversation must belong to the
organization); `PATCH`/`DELETE` by id; `GET leads/export/` downloads the filtered list as CSV (member role or higher;
up to 10,000 rows, headers `X-Total-Count` and `X-Truncated`; cells starting with `= + - @` are prefixed with `'` so
spreadsheets do not run them).

**Telling the team about a handoff.** The visitor already sees the contact options when a conversation is handed
off (they asked for a person, a complaint was detected, or a call was transferred). Now the team is also notified, as
the agent's `handoff_config.method` says: `email` sends a message with the reason, the visitor's details and the last
messages; `crm` POSTs JSON (`event: "handoff.requested"`, agent, conversation, visitor, lead, messages) to
`crm_webhook_url`. The webhook address is checked again at send time (no private addresses), redirects are not followed,
timeouts are short, and temporary failures (5xx, 429, network) are retried up to three times in the background. The
result is written to the agent's log as `handoff_delivered` or `handoff_delivery_failed`. Other methods (contact form,
phone, live agent) are things the visitor uses, so nothing is sent. Triggers: `customer_requests_human` and the new
`complaint`.

Settings: `HANDOFF_DELIVER_INLINE` (send in the request instead of a Celery task; on by default in tests),
`WIDGET_AGENT_HOURLY_LEADS`, plus Django's standard email settings. Emails print to the console unless an SMTP backend
is configured, so nothing is really sent until you set one.

Known limits: lead capture is rule based, so unusual answers can be misread (the visitor can always correct them or use
the form); a spoken email address with spaces inside the first part is not rebuilt; webhooks are not signed; the handoff
triggers `cannot_answer`, `sales_inquiry` and `complex_issue` are accepted in the settings but not detected yet.

## Analytics (Phase 9C)

Read-only reports for the active organization (`X-Organization` as everywhere). Any member, including viewers, can read
them. All endpoints share the same query parameters:

| Parameter | Meaning |
|---|---|
| `range` | `today`, `7d` (default), `30d` or `90d`: the last N days, today included |
| `date_from`, `date_to` | A custom period instead of `range` (whole days, e.g. `2026-10-01`; `date_to` defaults to today; at most 366 days; `range` and dates cannot be mixed) |
| `agent` | Only this agent |
| `channel` | `widget`, `playground`, `voice` or `api` |

Days are UTC days. A conversation belongs to the day it started.

| Method | Path | Returns |
|---|---|---|
| GET | `analytics/overview/` | `totals`, `previous` (the same-length period before, for "up/down" arrows), `outcomes`, `channels`, `ratings` |
| GET | `analytics/timeseries/` | One row per day, zero-filled: `conversations`, `calls`, `messages` (from visitors), `leads`, `handoffs` |
| GET | `analytics/questions/` | `kind=top` (default) most asked, or `kind=unanswered` the questions the knowledge base could not answer; `limit` 1-50 (default 10). Each row: `question`, `count`, `last_asked`, `agents` |
| GET | `dashboard/` | The front page (no period parameters; `recent` 1-20, default 10): `agents` (total, `active` = published, `by_status`, `by_type`), all-time `totals` (conversations, calls, leads, handoffs), `today` (conversations, leads), this month's AI `usage` (`ai_replies`, `tokens`, since `month_start`) and the newest `recent_conversations` (same rows as the conversation list) |
| GET | `analytics/agents/` | One row per agent that had conversations: conversations, leads, handoffs, resolution rate, average rating, unanswered rate |

Definitions behind the totals:

- **Conversation**: one chat or call that started in the period.
- **Unique users**: different `visitor_id`s (the widget's anonymous visitor); playground tests and API calls without one are not counted.
- **Calls**: voice conversations. `total_call_seconds` and `average_call_seconds` use voice calls only (calls with no recorded duration are left out of the average).
- **Conversion events**: conversations that produced at least one lead (`leads` counts the leads themselves).
- **Resolution rate**: conversations with outcome `resolved`, `lead_captured` or `completed`, out of those that have an
  outcome (chats still in progress are left out).
- **Handoff**: the visitor asked for a person (chat handoff) or a call was transferred.
- **Lead conversion rate**: conversations with at least one lead, out of all conversations.
- **Answered question**: a reply written by the model without an error. Fixed replies (lead questions, handoff and
  restricted-topic messages) are not questions, so "yes please" or a visitor's name never appears in the lists.
- **Unanswered question**: an answered one where nothing was found in the knowledge base (no sources). These are the
  best hints for what to add to the knowledge base. Questions are grouped ignoring case and punctuation.
- Rates are `null` (not 0) when there is nothing to divide by.

Known limits: "unanswered" only sees that the knowledge base had nothing; a question answered from general model
knowledge without sources also lands there. Question lists look at the newest 5,000 answers of the period. Reports are
computed live from the conversation tables (no pre-aggregation), which is fine for thousands of conversations per
period; very large accounts would need cached daily totals.

## API keys and plans (Phase 10B)

### API keys

An API key lets a server (a CRM, a script, Zapier) use the API for one organization without a person logging in.
Send it as `Authorization: Bearer sk_...` or `X-API-Key: sk_...`. Owners and admins manage keys:

| Method | Path | Notes |
|---|---|---|
| GET | `organization/api-keys/` | List (`?status=active\|revoked`). Only the `prefix` is shown, never the key |
| POST | `organization/api-keys/` | `{"name", "scopes": [...]}`. The response contains the full `key` **once**; only a hash is stored. At most `API_KEYS_MAX_PER_ORG` (20) active keys |
| PATCH | `organization/api-keys/{id}/` | Rename or change scopes (not for a revoked key) |
| DELETE | `organization/api-keys/{id}/` | Revoke at once. The key stays in the list as `revoked` |

**Scopes**: `agents:read`, `chat`, `conversations:read`, `conversations:write`, `leads:read`, `leads:write`,
`analytics:read` (`:write` includes `:read`).

| Scope | What the key may do |
|---|---|
| `agents:read` | `GET agents/`, `GET agents/{id}/` |
| `chat` | `POST agents/{id}/chat/`: talk to an agent. These conversations have channel `api` and belong to that key only |
| `conversations:read` / `:write` | List and read conversations / change outcome and summary, delete test conversations |
| `leads:read` / `:write` | List, read and export leads / add, edit and delete leads |
| `analytics:read` | `dashboard/` and everything under `analytics/` |

Keys are **deny by default**: they work only on the endpoints above. Profile, members, keys, websites, knowledge,
voice, plans and agent changes (create, publish, delete ...) need a logged-in person. A key acts with member rights
inside its own organization, has its own rate limit (`api_key`, 120 per minute per key), records `last_used_at` (updated
at most once a minute), and stops working at once when revoked or when its organization is deactivated.

### Plans and usage

`GET organization/plan/` (any member) shows the plan and what has been used:

```json
{"plan": {"code": "free", "name": "Free", "price_monthly": "0.00"}, "enforced": false, "month_start": "2026-10-01",
 "items": [{"key": "agents", "label": "Agents", "limit": 2, "used": 1, "remaining": 1, "percent": 50.0, "status": "ok"}, ...]}
```

Items: `agents` (archived ones do not count), `websites`, `messages_per_month` (visitor messages since the 1st, UTC) and
`voice_minutes` (calls started since the 1st). `status` is `ok`, `near` (80% or more), `reached` or `unlimited` (no
limit in the plan, or no plan). Limits live in the plan's `limits` (seeded: Free 2 agents / 1 website / 500 messages /
10 voice minutes; Pro and Business are larger).

**Limits are only enforced when `PLAN_LIMITS_ENFORCED=True`** (off by default, because billing does not exist yet and the
Free plan is small). When on: creating, duplicating or restoring an agent and adding a website beyond the limit answers
**402** with a clear message; a chat beyond the monthly message limit answers 503 "monthly message limit reached" (also
to widget visitors, and it is written to the agent log as `plan_limit_reached`); a call beyond the voice minutes is
refused. Existing agents keep working and can be edited. The message count is refreshed at most once a minute, so
the message limit is soft (a few extra messages may slip through at the edge). Platform admins change an organization's plan
with the platform API (Phase 10C) or the Django admin.

Known limits: keys have no expiry date and cannot create or change agents or knowledge (use a login for that); a key
sees everything in its organization, not just some agents; the message limit is soft; usage is computed live.

## Platform admin panel (Phase 10C)

For the platform's own staff, not for customers. Everything is under `/api/v1/platform/` and needs a logged-in person
with `is_superuser` (create one with `python manage.py createsuperuser`). Owning an organization, Django's `is_staff`, or an
API key give no access; every request is refused with 401/403. The Django admin at `/admin/` stays available too.

| Path | What it does |
|---|---|
| `platform/overview/` | Users, organizations, websites, agents by status, conversations and calls in the period, leads, AI usage, errors in the last 24 hours, and a daily series (`range` / `date_from` / `date_to` as in analytics) |
| `platform/usage/` | Usage per organization in a period, most AI tokens first: conversations, calls, call minutes, AI replies, tokens, leads (`limit` 1-100). Organizations with no activity are left out |
| `platform/users/` | List (`search`, `is_active`, `email_verified`, `is_superuser`, `organization`, dates, `ordering`) and detail with the organizations they belong to. `POST {id}/suspend/` and `{id}/unsuspend/`: a suspended person cannot log in, and their existing sessions end at once. You cannot suspend yourself or another platform admin |
| `platform/organizations/` | List with member, website, agent and conversation counts (`search`, `is_active`, `plan` (a code or `none`), dates, `ordering`) and detail with members and plan usage. `PATCH {id}/` with `{"plan": "pro"}` (or `null`) changes the plan. `POST {id}/suspend/` and `unsuspend/` switch off its logins, its widgets (visitors see "not available") and its API keys at once; nothing is deleted |
| `platform/plans/` | Create, edit, delete plans. `limits` may use `agents`, `websites`, `messages_per_month`, `voice_minutes` (a number of 0 or more; leave one out for unlimited). A plan's code cannot change; a plan with organizations on it, or the default plan, cannot be deleted or deactivated |
| `platform/websites/`, `platform/agents/`, `platform/conversations/` | Everything customers built, across organizations, with filters. `POST platform/agents/{id}/pause/` pauses a live agent (the owner can publish it again). Conversations show metadata only |
| `platform/api-keys/` | Every organization's keys (prefix only, never the secret). `POST {id}/revoke/` |
| `platform/providers/` | Settings rows for AI providers (kinds `llm`, `stt`, `tts`): switch one off, make it the default (one per kind), rename it, suggest model ids. Only providers the platform knows can be added, and secrets are refused (API keys stay in environment variables) |
| `platform/settings/` | `GET` the settings, `PATCH {"signups_enabled": false}`. `signups_enabled` closes registration (existing accounts keep working); `default_plan_code` is the plan new organizations start on (must be active) |
| `platform/logs/`, `platform/agent-logs/` | The platform log (background-job failures and the record of admin changes; filters `level`, `source`, `organization`, `search`, dates) and what agents did everywhere (`level`, `event`, `organization`, `agent`) |
| `platform/errors/` | What is going wrong, grouped: each kind of error with its count, how many organizations it touched, when it last happened and one example |

**What staff cannot see:** message texts, visitor names and emails, and leads are never returned by these endpoints. Staff
see who uses the platform and how much, not what customers talk about.

**Audit trail:** every change (suspend, plan, setting, provider, key revoke, agent pause, plan edits) is written to the platform
log with the admin's id and email (`source` = `platform_admin`). Repeating an action that changes nothing (suspending
someone already suspended) is harmless and not logged twice.

Known limits: there is no endpoint to delete a user or an organization (suspend instead; people delete their own account and
organization as described under Hardening); suspending an organization does not stop a call that is already in progress; the settings list is short
on purpose, since each one has to do something.

## Hardening (Phase 10D)

**Production safety.** With `DEBUG=false` the app refuses to start (`manage.py check`) on unsafe settings: wrong
`ALLOWED_HOSTS`, a per-process cache (set `CACHE_URL=redis://...`, because rate limits and budgets live in the cache), a
short `SECRET_KEY`, the default database password, or private-URL crawling left on. Softer problems (console email backend,
placeholder from-address, non-https URLs, localhost CORS, no AI key) are warnings. HTTPS redirect, secure cookies and HSTS
are on outside debug; behind a TLS-terminating proxy set `BEHIND_TLS_PROXY=true`. Every `/api/v1/` answer carries
`Cache-Control: no-store`, a locked-down `Content-Security-Policy` and a `Permissions-Policy`.

**Observability.** Every answer has an `X-Request-ID` (a sane one sent by the caller is kept, anything else is replaced). One
access-log line per request: method, path (never the query string or body), status, milliseconds, and who (`user=<id>` or
`key:<prefix>`); health probes are not logged; 5xx lines are errors. `LOG_FORMAT=json` gives one JSON object per line for a
log collector. An unhandled bug returns `{"detail": "Something went wrong...", "request_id": "..."}` and the traceback goes
only to the log under that id. Unknown `/api/` paths answer JSON. `GET /api/v1/health/` checks the database and the cache and
answers 503 with `ok`/`error` per part, never the underlying message.

**Sweeps (tests that fail when a new route skips the rules).** `apps/core/tests_sweeps.py` classifies every `/api/v1/` route:
public and login-only views must be named in an allowlist, `/platform/` routes must be platform-admin only, everything else
must be organization-role protected, and organization viewsets must use the tenant mixin. A second sweep seeds one object of
every tenant model for organization A, then signs in as organization B and calls every tenant route (all methods) with every
one of A's ids: never a success, never A's text or ids in any answer, and naming A in `X-Organization` is refused.

**Data lifecycle.**
- *Retention:* an organization may set `config.retention_days` (7 to 3650, empty = keep everything; validated on save).
  Conversations (with messages) and agent logs older than that are deleted; leads are kept and only lose the link to the chat.
  `AGENT_LOG_RETENTION_DAYS` (default 90) and `PLATFORM_LOG_RETENTION_DAYS` (default 180) limit logs platform-wide (0 = keep).
  Expired sign-in tokens are flushed. Run `python manage.py purge_old_data` daily, or let Celery beat do it
  (`core.purge_old_data`, in `CELERY_BEAT_SCHEDULE` together with the 5-minute stale-chat closer; the beat process must run).
- *Delete your account:* `DELETE /api/v1/me/` with `{"password": "..."}`. Organizations where you are the only member are
  deleted with all their data; organizations with another owner just lose you; if you are the only owner and other people
  remain, the answer is 409 naming them (hand over ownership first). Platform admins cannot delete themselves.
- *Delete an organization:* `DELETE /api/v1/organization/` with the owner's password (admins, members and API keys cannot).
- Both write one line to the platform log (ids and names; no emails, no chat text).

**Abuse limits.** After `LOGIN_MAX_FAILURES` (10) wrong passwords for one email from one address within
`LOGIN_LOCK_SECONDS` (15 min) login answers 429 with `Retry-After`, even for the right password; a success clears it. Across
all addresses, `LOGIN_MAX_FAILURES_PER_EMAIL` (50) per hour locks that email (the owner can still use the reset link). Emails are
case-insensitive, unknown emails count too, and answers never reveal whether an email exists. Password-reset and verification
emails are limited to `EMAILS_PER_ADDRESS_PER_HOUR` (5): forgot-password still answers 200 but sends nothing past the limit;
resend-verification answers 429.

Known limits: the lockout lets someone who knows an email lock that account for up to an hour from other addresses (the reset
link is the way out); counters need the shared cache; deleting an organization is immediate and cannot be undone (no
grace period or export yet); retention counts from when a conversation started; background jobs already queued for a deleted
organization were not tested.

## Deployment (Phase 10E)

Full guide: **docs/DEPLOY.md**. In short, on a server with Docker:

```bash
cp .env.prod.example .env.prod      # replace every CHANGE_ME, chmod 600
docker compose --env-file .env.prod -f compose.prod.yml up -d --build
```

- **Containers:** `db` (pgvector), `redis` (password, append-only), `backend` (safety check, migrate, collectstatic, gunicorn),
  `worker` and `beat` (Celery; beat runs the 5-minute chat/call cleanup and the daily data purge), `nginx` (the only published
  ports). The app runs as a non-root user; health checks use `/api/v1/health/` (database and cache) and `celery inspect ping`.
- **nginx:** two ready configs: `deploy/nginx.conf` (nginx ends HTTPS) and `deploy/nginx-behind-proxy.conf` (a load balancer does).
  Both replace forged `X-Forwarded-*` headers, close `/media/` (customer uploads are never served) and Django `/admin/`, cap uploads
  at 12 MB, and answer 429 when one address is too fast (30 requests/s in general, 2/s on `/auth/`).
- **Start-up refuses unsafe settings:** `manage.py check` runs first, so leftover `CHANGE_ME` values, `*` hosts, a per-process cache
  and so on stop the container with a clear message (see Hardening).
- **`NUM_PROXIES`** says how many proxies sit in front of the app (nginx alone = 1). Without it a visitor could invent an
  `X-Forwarded-For` header and dodge the rate limits and the login lock; the production check warns when it is missing (W008).
- **Email:** SMTP is configured with `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS`,
  `EMAIL_USE_SSL`, `EMAIL_TIMEOUT`. (Before 10E these settings did not exist, so production email could not have worked.) A mail
  server that is down is logged and no longer breaks registration or reveals which emails exist; "resend verification" answers 503.
- **Backups:** `deploy/backup.sh` (database + uploads, newest 14 kept, files readable by the owner only) and `deploy/restore.sh`
  (needs `--yes`, stops the app while restoring). Copy the backups off the server.

Known limits: the images and `compose.prod.yml` were not built or run (no Docker daemon was available while writing this; the
compose file passes `docker compose config`, and every piece it wires together was run separately); sending an email still happens
inside the request (up to `EMAIL_TIMEOUT` seconds if the mail server is slow); no zero-downtime updates; one server only; real
SMTP, AI and speech providers and Let's Encrypt were not tried.

## Dashboard (Phase 11)

React 18 + TypeScript + Vite + Tailwind, in `frontend/`. In development it runs on port 3000 and forwards `/api` to the Django server
(no CORS settings needed):

```bash
cd frontend
npm install
npm run dev          # http://localhost:3000   (backend must run on :8000, or set VITE_BACKEND_URL)
npm test             # unit and component tests
npm run build        # production files in frontend/dist
```

**11A (done): foundation and sign-in.** One API client (`src/api/client.ts`) adds the token and the active organization to every
call, renews an expired access token once (calls that fail together share one renewal) and signs the person out when renewal fails;
errors keep the server's message, per-field messages and request id. Pages: sign in, register, email verification (link from the
email), forgot and reset password, the app shell (sidebar, mobile menu, organization switcher for people in several organizations,
"verify your email" banner), Overview, and Account (profile, change password). Sign-in tokens are kept in the browser's local
storage, so the dashboard must never show untrusted HTML.

**11B (done): websites, knowledge, agents.** Websites (list, search, add, edit contact details, opening hours, questions and
answers, allowed domains, custom instructions; delete for admins). Knowledge bases with sources of all seven kinds (website crawl,
single page, PDF, document, text, questions and answers, product list), file upload (10 MB), live status that refreshes while
sources are being read, "read again", and a test search that shows the passages an agent would find. Agents: list with filters,
create, and a detail page with six tabs (basics, AI model, knowledge, instructions, handoff and leads, chat widget), a readiness
checklist, and the lifecycle buttons (start testing, publish, pause, resume, archive, restore, copy, delete). The buttons follow
the person's role; the server stays the authority. Voice settings are edited in 11C.

**11C (done): test chat, test call, install code, voice settings.** "Test chat" talks to an agent as a visitor would (suggested
questions, the passages each answer came from, hand-over notice, new conversation; the typed text is kept when the server cannot
answer). "Test call" starts a call, plays the spoken reply, records the microphone in the browser and uploads it, accepts typed
replies when there is no microphone or speech key, shows the time left and the outcome. "Install" shows the one-line code with a copy
button, whether it is live, the allowed websites, and a confirmed "create a new code" for admins. Voice agents get a Voice tab
(speech providers, voice, speed, greeting, call length, silence, interruptions, business hours, transfer number).

**11D (done): conversations, leads, analytics, overview.** Conversations: filters (words, agent, where, outcome, handed over,
left details, dates, sorting), a transcript page with the passages behind each answer, outcome correction and notes, deleting
your own test chats. Leads: filters, add, edit, delete, and a CSV download that follows the filters (sent with the sign-in; a
note appears when the file was cut at 10,000 rows). Analytics: period and agent filters, headline numbers compared with the
previous period, a per-day line chart with hover values and a table view, bars for outcomes, channels and ratings, most asked
and unanswered questions, and a by-agent table. Charts are drawn by the app itself (no chart library) with the first three
colours of a colour-blind-checked palette. The Overview shows live agents, today's numbers, monthly AI use and the latest
conversations.

**11E (done): settings, platform admin, production build.** Settings has tabs: Organization (name, contact, data retention, 7 to
3650 days or empty), Team (members, change a role, remove; the server refuses to demote or remove the only owner), API keys
(admins: create with chosen permissions, the secret is shown once with a copy button, revoke), Plan and usage (limits and this
month's use), and Delete organization (owners: type the name and the password). Account also lets you delete your account (password
required). Someone with no organization (for example after deleting their only one) sees a clear page with a link to Account.
**Platform admin** lives at `/platform` (not `/admin`, which nginx keeps closed for Django) and only opens for platform admins:
overview, users (suspend / allow), organizations (change plan, suspend), plans (create, edit limits, delete; a plan in use cannot be
deleted), usage, and error log. **Production:** `npm run build` makes `frontend/dist`; `frontend/Dockerfile` builds it and serves it
with nginx (`deploy/nginx.conf`), which falls back to `index.html` for dashboard addresses, proxies `/api/`, `/widget.js` and
`/voice-test/` to Django, caches `/assets/` for a year, and adds a content security policy and other security headers
(`deploy/security_headers.conf`) to dashboard pages. Set `FRONTEND_URL` in `.env.prod` to the public address so emailed links open
the dashboard.

Limits of 11E: the backend has no "invite or add a member" endpoint, so the Team tab cannot invite anyone; sign-in tokens live in
local storage; unverified emails are not blocked from using the app; platform provider/settings endpoints and the platform-wide
lists of websites, agents, conversations, API keys and agent logs have no screens yet; the policy allows inline styles; analytics
days are UTC days; the nginx image was not built with Docker (nginx 1.24 was run directly; the image uses 1.27).

## Phases

1. Foundation & architecture (done)
2. Auth & multi-tenancy (done)
3. Website / business management (done)
4. Knowledge base pipeline (done)
5. A: AI provider layer (done) / B: agent configuration and lifecycle (done)
6. Chat engine + playground (done)
7. Embed widget (done)
8. Voice agent: A: speech providers + voice preview (done) / B: voice calls + test page (done)
9. Conversations, leads, analytics: A: finding, ending and rating conversations (done) / B: lead capture and handoff (done) / C: analytics (done)
10. A: dashboard overview + analytics gaps (done) / B: API keys and plans (done) / C: platform admin panel (done) / D: hardening (done) / E: deployment (done)
11. Dashboard (React): A: foundation and sign-in (done) / B: websites, knowledge, agents (done) / C: playground, voice test, embed (done) / D: conversations, leads, analytics (done) / E: settings, admin, production build (done)
