# CCpeeps Legal AI Assistant — Codebase Guide

This guide maps the current repository and explains what each major folder and file contains. For local setup, Docker commands, and environment configuration, see [SETUP.md](SETUP.md). For production deployment considerations, see the [Client Setup and Deployment Guide](docs/CLIENT_SETUP_AND_DEPLOYMENT.md).

## 1. Introduction

The application provides an authenticated legal research chat for Indian law. It combines a Next.js user interface, Supabase Auth and chat storage, and a Python service that coordinates guardrails, legal retrieval, and Gemini answer generation. Administrators can also add a legal PDF to the shared corpus through a protected ingestion flow.

## 2. Repository Organization

```text
legal-ai-assistant/
├── .env.example                         # Placeholder environment variable reference
├── .env / .env.local                    # Local backend/frontend settings (git-ignored)
├── AGENTS.md                            # Repository-specific Next.js development instructions
├── CODEBASE.md                          # Architecture and source map (this document)
├── Dockerfile.api                       # FastAPI container image definition
├── Dockerfile.web                       # Multi-stage Next.js container image definition
├── docker-compose.yml                   # Local API and web build/network/container definitions
├── .dockerignore                        # Files excluded from Docker build context
├── README.md                            # Project introduction and quick local start
├── package.json / package-lock.json     # Next.js dependencies and scripts
├── next.config.ts                       # Next.js runtime and build configuration
├── tsconfig.json                        # TypeScript options and @/* source alias
├── eslint.config.mjs                    # JavaScript and TypeScript lint configuration
├── requirements.txt                     # Python dependencies for the service
├── docs/                                # Architecture, prompt, deployment, and project handoff
├── src/
│   ├── proxy.ts                         # Next.js 16 request proxy entry point
│   ├── app/
│   │   ├── page.tsx                     # Main legal chat interface
│   │   ├── layout.tsx                   # Shared page layout and metadata
│   │   ├── login/page.tsx               # Email and Google sign-in
│   │   ├── auth/callback/route.ts       # OAuth code exchange
│   │   ├── admin/ingest/page.tsx        # Administrator PDF upload interface
│   │   └── api/
│   │       ├── ask/route.ts             # Authenticated chat proxy to FastAPI
│   │       ├── conversations/           # User-owned chat history routes
│   │       ├── admin/ingest/route.ts    # Authenticated admin upload proxy
│   │       └── health/route.ts          # Supabase database connectivity check
│   └── lib/
│       ├── supabase.ts                  # Supabase client for the database health route
│       └── supabase/                    # Browser/server clients and session refresh
├── services/
│   ├── main.py                          # FastAPI entry point and HTTP endpoints
│   ├── agent/                           # Legal request orchestration and response checks
│   ├── guardrails/                      # Prompt-injection detection and NeMo config
│   ├── rag/
│   │   ├── retrieval/                   # Hybrid legal search and answer pipeline
│   │   ├── ingestion/                   # PDF processing, embedding, and corpus storage
│   │   ├── test/                        # RAG and ingestion tests
│   │   ├── data/                        # Local legal source PDFs used by corpus workflows
│   │   └── reports/                     # Retained corpus processing reports
│   ├── document_analysis/               # Separate reusable PDF analysis utility
│   └── evals/                           # Optional LLM evaluation dataset and runner
└── supabase/migrations/                 # Supabase SQL migrations used by the app
```

### Directory Responsibilities

| Directory or file | Responsibility |
| --- | --- |
| `Dockerfile.api` | Builds the Python/FastAPI image from the RAG dependency manifest and backend source. |
| `Dockerfile.web` | Builds the Next.js standalone production image; Supabase public settings are supplied as build arguments. |
| `docker-compose.yml` | Builds `ccpeeps-api:local` and `ccpeeps-frontend:local`, wires `web` to `api:8000`, and exposes ports 3000 and 8000. |
| `.dockerignore` | Excludes dependency installs, environment files, generated RAG data, and other local artifacts from Docker build context. |
| `.env.example` | Documents environment variable names with placeholders; it contains no usable credentials. |
| `SETUP.md` | Local Python/Node setup, environment configuration, Docker Compose, and check commands. |
| `README.md` | Project overview, architecture, and quick links to setup and codebase documentation. |
| `package.json` / `package-lock.json` | Frontend dependencies and reproducible npm install lock. |
| `requirements.txt` | Pinned Python environment snapshot; application installation is documented in `services/rag/requirements-rag.txt`. |
| `next.config.ts`, `tsconfig.json`, `eslint.config.mjs`, `postcss.config.mjs` | Next.js, TypeScript, ESLint, and CSS build configuration. |
| `src/app/` | App Router pages and request handlers for chat, authentication, conversations, health, and admin ingestion. |
| `src/app/page.tsx` | Main chat screen, including conversation state, response language, file attachments, and pasted-image handling. |
| `src/app/api/` | Next.js server routes that authenticate browser sessions and proxy chat, conversation, health, and admin requests. |
| `src/app/auth/` and `src/app/login/` | Login UI and the Supabase OAuth callback route. |
| `src/app/admin/` | Administrator-facing corpus ingestion screen. |
| `src/lib/supabase/` | Supabase browser and server clients; session cookie refresh logic. |
| `src/proxy.ts` | Next.js 16 Proxy entry point that delegates session refresh and page redirects. |
| `services/main.py` | FastAPI authentication, conversation persistence, admin access checks, chat orchestration, and endpoint lifecycle. |
| `services/agent/` | Bounded model tool orchestration, legal intent handling, citation checks, and prompt definitions. |
| `services/guardrails/` | NeMo Guardrails setup and Prompt Guard checks on incoming questions and generated answers. |
| `services/rag/retrieval/` | Malayalam query translation, hybrid semantic/keyword search, IPC/BNS lookup, and grounded answer generation. |
| `services/rag/ingestion/` | Direct admin PDF processing plus staged Drive access, legal chunking, validation, quality selection, embeddings, and schema-checked storage. |
| `services/rag/test/` | Tests for RAG, retrieval, chunking, and ingestion behavior; these are not runtime services. |
| `services/rag/notebook/` | Exploratory and historical ingestion notebooks; production runtime does not depend on them. |
| `services/rag/data/` | Local source/legal PDF inputs for corpus workflows; this data is excluded from Docker build context. |
| `services/rag/reports/` | Selected retained corpus-processing reports, not application runtime data. |
| `services/document_analysis/` | A standalone analysis utility; the chat API uses its own request-scoped PDF path in the agent. |
| `services/evals/` | Optional benchmark runner and dataset for reviewing answer quality. |
| `supabase/migrations/` | SQL migrations for chat history, pgvector legal corpus tables, and provider-neutral source identity. |
| `docs/` | Pipeline architecture, prompt inventory, deployment handoff, project report, and documentation index. |
| `models/jailbreak/` | Local Prompt Guard model cache/artifacts when created; these are not source code. |
| `.vscode/` | Optional editor workspace settings. |

## 3. Overall System Architecture

```mermaid
flowchart TD
    Browser[Next.js chat and admin UI]
    Proxy[Next.js route handlers]
    Auth[Supabase Auth and session]
    History[(Supabase Postgres chat history)]
    API[FastAPI services/main.py]
    Rails[Input and output guardrails]
    Agent[LegalAgent tool orchestration]
    Search[Hybrid legal retrieval]
    Convert[IPC/BNS conversion]
    Model[Gemini answer generation]
    Corpus[(legal_documents and legal_chunks)]
    Drive[Google Drive source PDFs]
    Embed[BGE-M3 embeddings]

    Browser --> Proxy
    Proxy --> Auth
    Proxy --> History
    Proxy --> API
    API --> History
    API --> Rails
    Rails --> Agent
    Agent --> Search
    Agent --> Convert
    Search --> Corpus
    Search --> Model
    Convert --> Model
    Model --> Rails
    Browser -->|admin upload| Proxy
    Proxy -->|authorized upload| API
    API --> Embed
    Embed --> Corpus
    Batch[Staged corpus tools] --> Drive
    Drive --> Corpus
```

The main chat page is a Client Component because it manages interactive conversation state, file selection, and source panels. Its API requests go through Next.js route handlers. Those handlers validate the signed-in Supabase session and, for chat requests, verify conversation ownership before forwarding the bearer token to FastAPI.

FastAPI verifies the Supabase JWT independently. The chat endpoint applies input checks, calls the bounded legal agent, runs retrieval or conversion tools as needed, validates the returned citation labels and output, and persists the turn. The model does not get direct shell or arbitrary database access.

Legal search combines PostgreSQL full-text candidates with BGE-M3 vector candidates and fuses their rankings. Retrieved legal passages are labeled as sources for answer citations. The output validator checks citation labels against returned sources; it does not establish that each legal claim is supported by its cited passage.

## 4. Chat-Time Attachments

The chat composer supports PDFs, common images, selected audio/video formats, and UTF-8 text formats. It accepts up to five attachments with a combined 10 MB limit and can add an image pasted from the clipboard. The Next.js chat route forwards attachments with the question to FastAPI. The backend validates attachment metadata and content where supported (including PDF readability and image format). Attachment bytes are request-scoped: they are not saved in chat history, uploaded to Drive, or added to the shared retrieval corpus.

## 5. Administrator Corpus Ingestion

The admin page first calls `GET /api/admin/ingest` to check access. The Next.js route forwards the signed-in access token, and FastAPI permits ingestion only when the verified Supabase user UUID is included in backend-only `ADMIN_USER_IDS`.

The protected upload flow validates one PDF, processes its bytes in temporary local storage, applies quality selection, creates BGE-M3 embeddings, inspects the existing database schema, and stores accepted document and chunk records. Direct uploads use a SHA-256 source identity for safe retries; the uploaded original is not retained. Existing corpus Drive sources remain supported. Scanned-page OCR is not performed.

The ingestion request runs synchronously. Re-uploading identical PDF bytes resolves to the same source record and upserts its chunks.

## 6. Data and Security Boundaries

- Supabase Auth identifies users. User-editable profile metadata does not grant administrator access.
- Conversation queries are scoped to the authenticated user's UUID.
- `public.conversations` and `public.chat_messages` are created by the checked-in chat history migration.
- `public.legal_documents` and `public.legal_chunks` are separate corpus tables and must match the 1,024-dimensional BGE-M3 vectors.
- The backend requires a Supabase URL and JWT signing algorithm, database access, and Gemini credentials.
- Admin ingestion additionally requires `ADMIN_USER_IDS`, the generic source identity columns on `public.legal_documents`, and BGE-M3 model access. Google Drive credentials remain necessary only for the separate staged corpus tools.
- Secrets belong in server-side environment settings. Only the Supabase URL and publishable key use browser-visible `NEXT_PUBLIC_` names.

## 7. Configuration and Local Development

The root [README](README.md) contains the project overview. [SETUP.md](SETUP.md) documents local environment setup and Docker Compose. The [Client Setup and Deployment Guide](docs/CLIENT_SETUP_AND_DEPLOYMENT.md) documents Supabase setup, corpus provisioning, and cloud deployment. Use the ingestion [README](services/rag/ingestion/README.md) and [dataflow guide](services/rag/ingestion/INGESTION_DATAFLOW.md) for corpus workflows.

The repository has separate Python dependency files for the API, ingestion commands, and local BGE-M3 model. Install only the sets needed for the task. Generated processing artifacts under `services/rag/processed/` are ignored by Git; retained reports describe specific runs and can become stale after inputs or code change.

## 8. Quality and Maintenance

- RAG and ingestion tests live under `services/rag/test/`; guardrail and document utility tests are near their respective packages.
- `services/evals/` provides an optional live Gemini evaluation run. It may incur model usage and is not part of normal application startup.
- `docs/PIPELINE_ARCHITECTURE.md` explains the request flows, and `docs/PROMPT_INVENTORY.md` maps model and guardrail prompts.
- Read the installed Next.js guides under `node_modules/next/dist/docs/` before changing framework APIs; this project’s Next.js version has updated conventions.

