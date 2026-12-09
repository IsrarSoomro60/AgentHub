# AgentHub — Multi-Tenant AI Voice Agent & Chatbot Platform

[![Backend](https://img.shields.io/badge/Backend-Django%205%20%2B%20DRF-092E20?style=flat-square&logo=django&logoColor=white)](backend/)
[![Frontend](https://img.shields.io/badge/Frontend-React%2018%20%2B%20TypeScript-6366F1?style=flat-square&logo=react&logoColor=white)](frontend/)
[![Database](https://img.shields.io/badge/Database-PostgreSQL%20%2B%20pgvector-336791?style=flat-square&logo=postgresql&logoColor=white)](docker-compose.yml)
[![Async](https://img.shields.io/badge/Queue-Redis%20%2B%20Celery-DC382D?style=flat-square&logo=redis&logoColor=white)](docker-compose.yml)
[![Docker](https://img.shields.io/badge/Deploy-Docker%20Compose-2496ED?style=flat-square&logo=docker&logoColor=white)](compose.prod.yml)

**AgentHub** is a full-stack, multi-tenant SaaS platform for building, training, testing, and embedding **AI Chatbots** and **AI Voice Agents** on any website—complete with a knowledge base RAG pipeline, live chat & voice playgrounds, lead capture, analytics, and a platform admin panel.

---

## 🎥 Demo Video

> **Replace the placeholder below with your uploaded demo video.**
> On GitHub, edit this README and drag-and-drop your `.mp4`/`.mov` file directly here—GitHub automatically embeds a video player. Or replace the link below with your YouTube / Loom / MP4 URL.

<!-- Option A: GitHub drag-and-drop video URL (uncomment & paste your link)
https://github.com/user-attachments/assets/YOUR-VIDEO-ID
-->

<!-- Option B: Thumbnail linking to YouTube / Loom -->
<p align="center">
  <a href="https://YOUR-VIDEO-LINK-HERE" target="_blank">
    <img src="https://placehold.co/960x540/6366F1/FFFFFF?text=%E2%96%B6+Watch+AgentHub+Demo+Video" alt="Watch AgentHub Demo Video" width="100%" />
  </a>
</p>

---

## ✨ Key Features

- **Multi-Tenant Workspaces & RBAC** — Organization-scoped data isolation (`TenantModel`), JWT authentication with refresh rotation, scoped API keys, and `owner / admin / member / viewer` roles.
- **Knowledge Base & RAG Pipeline** — Automatic website crawling, single URL ingestion, PDF / Markdown / TXT uploads, FAQs, and product lists indexed into **pgvector** via Celery workers.
- **6-Step Agent Builder** — Create **Chatbot**, **Voice**, or **Conversational** agents with tone presets, prompt templates, knowledge linking, restricted topics, human handoff, and a live phone preview.
- **Playground & Voice Test Call** — Test chat with retrieved sources, latency, and logs; test voice calls with browser Web Speech recognition, live transcript, call timer, and real-time voice synthesis.
- **One-Line Embed Widget** — Zero-dependency Shadow DOM chat widget (`widget.js`) with custom colors, light/dark mode, suggested questions, lead capture, star ratings, and mobile full-screen support.
- **Conversations, Leads & Analytics** — 3-pane conversation inbox with lead profiles & timelines, CSV lead export, and Recharts analytics dashboards (date-range chips, conversation trends, agent performance, top & unanswered questions).
- **Platform Admin Panel** — Superuser dashboard (`/platform`) for managing users, organizations, subscription plans, AI provider configs, usage, and audit/error logs.

---

## 🏗️ Tech Stack & Architecture

| Layer | Technology |
|---|---|
| **Frontend** | React 18, TypeScript, Vite 5, Tailwind CSS, Radix UI (shadcn/ui), Lucide Icons, Recharts, Vitest |
| **Backend** | Django 5, Django REST Framework, SimpleJWT, drf-spectacular (OpenAPI), Celery, Redis |
| **Database** | PostgreSQL 16 + `pgvector` for vector similarity search |
| **Widget** | Vanilla JS inside Shadow DOM (`backend/apps/widget/widget.js`, zero dependencies) |
| **AI & Speech** | Provider-agnostic layer supporting Gemini, OpenAI, Anthropic, ElevenLabs, Deepgram, AssemblyAI, Azure, Local LLMs, and keyless Demo mode |

```text
ai-platform/
├── backend/
│   ├── config/             # Django settings, URLs, Celery config
│   └── apps/
│       ├── accounts/       # Users, organizations, memberships, plans, API keys
│       ├── websites/       # Website & business profiles, allowed domains
│       ├── knowledge/      # Knowledge bases, crawlers, chunking, pgvector search
│       ├── providers/      # Pluggable LLM / STT / TTS adapters & catalog
│       ├── agents/         # Agent config, lifecycle, readiness checks
│       ├── conversations/  # Chat engine, grounded prompts, leads, handoffs
│       ├── voice/          # Turn-based voice call engine & business hours
│       ├── widget/         # Public visitor API & embeddable widget.js
│       ├── analytics/      # Dashboard & reporting endpoints
│       └── platformadmin/  # Superuser platform administration API
├── frontend/               # React + TypeScript + Tailwind AgentHub dashboard
├── deploy/                 # Production nginx configs, backup & restore scripts
├── docs/DEPLOY.md          # Production deployment guide
├── docker-compose.yml      # Local development stack
└── compose.prod.yml        # Production Docker Compose stack
```

---

## 🚀 Quick Start

### 1. Configure environment variables

```bash
cp backend/.env.example backend/.env
```

Add at least one AI provider key in `backend/.env` (or leave all keys empty to test with the built-in keyless **demo** mode):

```env
# Recommended fast setup: Gemini (chat + STT) + ElevenLabs (fast TTS)
GOOGLE_API_KEY=your-gemini-api-key
GOOGLE_DEFAULT_MODEL=gemini-3.5-flash
ELEVENLABS_API_KEY=your-elevenlabs-api-key

# Or single-key all-in-one setup: OpenAI (chat + STT + TTS + embeddings)
# OPENAI_API_KEY=sk-your-openai-key
```

### 2. Start the backend (Docker Compose)

```bash
docker compose up --build -d
docker compose exec backend python manage.py createsuperuser
```

### 3. Start the frontend dashboard

```bash
cd frontend
npm install
npm run dev
```

### 4. Open the app

| Service | URL |
|---|---|
| **AgentHub Dashboard** | http://localhost:3000 |
| **Platform Admin UI** | http://localhost:3000/platform *(superuser account)* |
| **API Docs (Swagger)** | http://localhost:8000/api/docs/ |
| **API Health Check** | http://localhost:8000/api/v1/health/ |
| **Django Admin** | http://localhost:8000/admin/ |

---

## 🤖 Supported AI & Voice Providers

| Capability | Providers | Env Variable(s) |
|---|---|---|
| **LLM (Chat & Voice Replies)** | Google Gemini (`gemini-3.5-flash`), OpenAI, Anthropic Claude, Local (Ollama / vLLM), Demo | `GOOGLE_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `LOCAL_LLM_BASE_URL` |
| **Speech-to-Text (STT)** | Browser Web Speech API (instant), Google Gemini, OpenAI Whisper, Deepgram, AssemblyAI | `GOOGLE_API_KEY`, `OPENAI_API_KEY`, `DEEPGRAM_API_KEY`, `ASSEMBLYAI_API_KEY` |
| **Text-to-Speech (TTS)** | ElevenLabs (`eleven_flash_v2_5`), OpenAI, Google Gemini / Cloud, Azure Speech, Demo | `ELEVENLABS_API_KEY`, `OPENAI_API_KEY`, `GOOGLE_API_KEY`, `AZURE_SPEECH_KEY` |
| **Embeddings (RAG)** | OpenAI (`text-embedding-3-small`) or automatic local fallback | `OPENAI_API_KEY` (`EMBEDDING_PROVIDER=auto`) |

---

## 🧩 Embedding an Agent

Once an agent is **Published**, paste its snippet before the closing `</body>` tag (HTML, WordPress, Shopify, and React snippets are generated in **Agents → Embed**):

```html
<script src="https://YOUR-DOMAIN/widget.js" data-agent="agt_your_public_key" async></script>
```

---

## 🧪 Testing & Verification

```bash
# Backend test suite
docker compose exec backend python manage.py test

# Frontend typecheck, lint, unit tests, and production build
cd frontend
npm run typecheck
npm run lint
npm test
npm run build
```

---

## 📦 Production Deployment

Production configs (`compose.prod.yml`, `.env.prod.example`, Nginx, Celery Beat, backup/restore scripts, and security checks) are documented step by step in **[docs/DEPLOY.md](docs/DEPLOY.md)**.
