# Client Setup and Deployment Guide

This guide covers preparing, running, and deploying the CCpeeps Legal AI Assistant from a clean checkout. It describes the application as implemented in this repository and calls out the external services and legal corpus data that must be supplied separately.

## 1. What you are setting up

The application has two web services and a shared Supabase project:

```text
Browser
  └─ Next.js web app (UI, Supabase Auth, chat APIs)
       └─ Python FastAPI service (authentication verification, guardrails, agent, RAG)
            ├─ Supabase Postgres + pgvector (chat history and legal corpus)
            └─ Gemini API (agent decisions, optional query translation, final answer)
```

The Next.js server sends chat requests to the Python service. The Python service verifies the user's Supabase access token, uses the legal database and Gemini, and writes successful turns to Postgres. The legal search path uses BGE-M3 embeddings and Postgres full-text search with reciprocal-rank fusion.

The repository includes `Dockerfile.api`, `Dockerfile.web`, and `docker-compose.yml` for local container builds and runs. These files are not provider-specific cloud deployment manifests, and the complete legal corpus export is not included. Cloud deployment still requires configuring the Next.js and Python services, networking, secrets, and model storage for the chosen provider. See [SETUP.md](../SETUP.md) for local Docker Compose commands.

## 2. Accounts and prerequisites

Prepare these before setup:

- Git access to this repository.
- Node.js 20.9 or later and npm. The installed Next.js package declares Node.js `>=20.9.0`.
- 64-bit Python 3.11 recommended for the Python service and BGE-M3 dependencies.
- A Supabase project with Auth and a PostgreSQL database.
- A Gemini API key and a Gemini 3 or Gemini 4 model that is available to the project. The agent uses schema-constrained tool calling; the evaluation guide notes Gemini 2.5 is not supported for that flow.
- Hugging Face access/token for the Prompt Guard model if the model weights are not already cached. The account must have access to the model and its terms.
- Optional for corpus ingestion: a Google Cloud service account with Google Drive API access to the source folder.
- Internet access from both services to Supabase and Gemini. First startup may also download model weights.

For local BGE-M3 and Prompt Guard inference, use a machine with adequate memory and disk for PyTorch and model weights. CPU inference is supported but can be slow. GPU acceleration is optional. Cloud plans must allow sufficient memory, startup time, and outbound network access; a small serverless function may not be suitable for the Python service.

## 3. Secrets and environment configuration

Copy `.env.example` to `.env.local` at the repository root and replace placeholders. Never commit `.env.local`, database connection strings, API tokens, service-account JSON files, or model tokens. `.env.local` is ignored by Git; `.env.example` contains placeholders and is intentionally not ignored.

PowerShell:

```powershell
Copy-Item .env.example .env.local
notepad .env.local
```

Use these values in `.env.local`:

| Variable | Required for | Where to get it / notes |
|---|---|---|
| `NEXT_PUBLIC_SUPABASE_URL` | Web app and Python token verification | Supabase Project URL, e.g. `https://<project-ref>.supabase.co`. Copy it exactly. If the host returns `DNS_PROBE_FINISHED_NXDOMAIN`, it is wrong or no longer exists. |
| `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` | Web app | The publishable/anon key for the same Supabase project. It is intended for browser use; database passwords and service-role keys are not. |
| `SUPABASE_DB_URL` | Python chat persistence and legal retrieval | PostgreSQL connection string for the same project. Keep it only on the server. URL-encode special characters in the password. `DATABASE_URL` is accepted as a fallback. |
| `SUPABASE_JWT_ALGORITHM` | Python access-token verification | Usually `ES256` for a project using asymmetric signing keys. Match the project's Auth JWT signing configuration. For `HS256`, also configure `SUPABASE_JWT_SECRET` as a backend-only secret. |
| `ADMIN_USER_IDS` | Admin ingestion API | Comma-separated UUIDs of Supabase Auth users who may ingest documents. Configure on the Python backend only. Find the user's UUID in the client Supabase Auth user list; never use a user-editable metadata flag as the authorization source. |
| `GEMINI_API_KEY` | Python answer generation and agent | Gemini API key. `GOOGLE_API_KEY` is accepted as an alternative by the Python service. |
| `GEMINI_MODEL` | Python model calls | Set a model available to the API key and compatible with the agent's structured tool calling (Gemini 3 or 4 per `services/evals/README.md`). |
| `GEMINI_REQUEST_TIMEOUT_SECONDS` | Python Gemini calls | Optional timeout; example is 45 seconds for normal answers. |
| `HF_TOKEN` | Prompt Guard model download | Needed if Hugging Face weights are not cached and the model requires gated access. It is read by Hugging Face tooling; keep it server-side. |
| `RAG_API_URL` | Deployed Next.js app | Base URL of the Python service. Locally it defaults to `http://127.0.0.1:8000`. In cloud, use the backend's private service URL when the provider supports it. |
| `GOOGLE_APPLICATION_CREDENTIALS` | Staged Google Drive corpus ingestion | Filesystem path to a service-account JSON key. Not used by the admin PDF upload flow or normal chat. On cloud, mount the secret file securely and point this variable at the mounted path. |
| `GOOGLE_DRIVE_FOLDER_ID` | Staged Google Drive corpus ingestion | Drive folder scanned by the separate batch ingestion tools. Not used by the admin PDF upload flow. |
| `GOOGLE_DRIVE_FORCE_REPROCESS` | Optional batch ingestion | Set to `true` to reprocess already-seen Drive files. Leave `false` for normal resumable processing. |
| `BGE_M3_MODEL_PATH` | Optional custom BGE-M3 location | Default is the Hugging Face model/cache location, with a local cache path used by the staged runner when present. Set only when weights are stored elsewhere. |
| `LEGAL_CHUNK_OUTPUT_DIR` | Optional ingestion output location | Defaults to `services/rag/processed/legal_chunking/`, which is ignored by Git. |

`EMBEDDING_PROVIDER`, `EMBEDDING_MODEL`, `EMBEDDING_DIMENSION`, `EMBEDDING_DEVICE`, `EMBEDDING_BATCH_SIZE`, and `EMBEDDING_MAX_LENGTH` are ingestion settings shown in `.env.example`. The live RAG query path currently constructs `BgeM3Embedder`, whose implementation uses the BAAI/bge-m3 model and 1,024 dimensions. Keep the ingestion model and database vector dimension aligned with this runtime.

The backend loads `.env.local` and then `.env` when run locally. Existing process environment variables take precedence. In cloud, configure variables through the provider's environment/secret settings; do not upload `.env.local`.

## 4. Create and configure Supabase

### 4.1 Create the project and provision Postgres

1. In the Supabase dashboard, create a project owned by the client. Save the database password; it cannot be recovered in plain text later. Choose the region closest to the Python backend.
2. In **Project Settings → API**, copy the Project URL and publishable key into `NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY`. These two values are used by the Next.js app.
3. Open **SQL Editor** and run these files, in order:
   - [`supabase/migrations/202612040001_chat_history.sql`](../supabase/migrations/202612040001_chat_history.sql) creates per-user conversations and messages with RLS policies.
   - [`supabase/migrations/202612300000_legal_corpus_schema.sql`](../supabase/migrations/202612300000_legal_corpus_schema.sql) enables pgvector and creates the legal document and chunk tables with the columns, foreign keys, and uniqueness rules the backend expects. It enables RLS on corpus tables and gives browser roles no access.
   - [`supabase/migrations/202612300001_generic_legal_document_sources.sql`](../supabase/migrations/202612300001_generic_legal_document_sources.sql) adds stable generic source identity and makes `source_url` optional for direct PDF uploads. On an empty new database the backfill updates zero rows; on an existing corpus it preserves Drive identities.
   - [`services/rag/retrieval/hybrid_search_indexes.sql`](../services/rag/retrieval/hybrid_search_indexes.sql) creates the vector and full-text indexes used by legal search.
4. In the dashboard's **Connect** panel, copy the PostgreSQL URI into `SUPABASE_DB_URL`. Use the direct connection for a persistent backend when its network supports IPv6. If the backend network is IPv4-only, use the **Session pooler** URI instead. Copy the exact host and username shown by Supabase; URL-encode special characters in the password. Keep this URI in the Python backend's secret environment only. Do not use the publishable key or a browser key as a PostgreSQL password. Supabase explains the [direct and pooler connection modes](https://supabase.com/docs/guides/database/connecting-to-postgres).
5. In **Project Settings → JWT Settings**, set `SUPABASE_JWT_ALGORITHM` to the active signing algorithm. For asymmetric signing (normally `ES256`), the backend validates tokens against the project's public JWKS endpoint. For `HS256`, also set backend-only `SUPABASE_JWT_SECRET` to the matching signing secret.
6. Use the SQL checks below to confirm the schema and vector dimension before starting the services.

The chat and legal corpus use the same Supabase Postgres database. The API runs database queries through the backend-only `SUPABASE_DB_URL`; the browser uses Supabase Auth and does not connect directly to the legal tables. `source_url` can be null for admin-uploaded PDFs because the uploaded original is processed temporarily and is not stored in Drive.

| Table | What it stores | Required behavior |
|---|---|---|
| `public.conversations` | Conversation owner, title, and timestamps | RLS allows each signed-in user to manage their own conversations. |
| `public.chat_messages` | User/assistant messages and JSON source metadata | RLS ties every message to a conversation owned by that same user. |
| `public.legal_documents` | One row per source document and its citation/status metadata | `source_type` plus `source_id` uniquely identify a source; `source_url` may be null. |
| `public.legal_chunks` | Accepted searchable text chunks, page/section fields, and vectors | `document_id` references `legal_documents.id`; `(document_id, chunk_index)` is unique; vectors are `vector(1024)`. |

#### Verify the database setup

Run this in SQL Editor. It should show both corpus tables, `vector(1024)`, RLS enabled, and the unique source/document chunk indexes:

```sql
SELECT table_name, column_name, data_type, udt_name, is_nullable
FROM information_schema.columns
WHERE table_schema = 'public'
  AND table_name IN ('legal_documents', 'legal_chunks')
ORDER BY table_name, ordinal_position;

SELECT format_type(a.atttypid, a.atttypmod) AS embedding_type
FROM pg_attribute a
JOIN pg_class c ON c.oid = a.attrelid
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname = 'legal_chunks'
  AND a.attname = 'embedding'
  AND NOT a.attisdropped;

SELECT c.relname AS table_name, c.relrowsecurity AS rls_enabled
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
  AND c.relname IN ('conversations', 'chat_messages', 'legal_documents', 'legal_chunks')
ORDER BY c.relname;

SELECT indexname, tablename, indexdef
FROM pg_indexes
WHERE schemaname = 'public'
  AND tablename IN ('legal_documents', 'legal_chunks')
ORDER BY tablename, indexname;
```

If the vector extension is already installed in the `extensions` schema, the legal schema migration moves it to `public` because the current backend uses unqualified `vector` casts and the `vector_cosine_ops` operator class.

### 4.2 Provide the legal corpus

The repository contains historical ingestion reports, but generated ingestion artifacts under `services/rag/processed/legal_chunking/` are Git-ignored. A clean Git checkout may therefore lack the chunks and quality-selection artifacts needed by `run_legal_corpus.py`.

The migrations create empty legal tables; they do not copy the 47-document development corpus. To populate a new project, use one of these routes:

- Deliver an approved database backup/export that includes the legal schema, documents, chunks, and 1,024-dimensional vectors; or
- Securely transfer the complete, approved ingestion artifact directory and provide the client with Drive access and credentials so they can ingest it; or
- Give the client the source PDFs and have them run the ingestion pipeline under their own data and service-account access.

Do not put confidential source PDFs, generated chunk exports, service-account JSON, or database backups in a public Git repository. Confirm source-document redistribution rights before transferring corpus files. For a small initial corpus, use the admin page to upload each PDF; that flow needs no Google Drive credentials and retains only accepted chunks plus document metadata.

If using the staged corpus runner, its `one` and `all` stages expect the prior quality-selection files and Drive metadata. They are not a one-command bootstrap from a clean checkout. Follow [`services/rag/ingestion/README.md`](../services/rag/ingestion/README.md) and [`INGESTION_DATAFLOW.md`](../services/rag/ingestion/INGESTION_DATAFLOW.md), verify the approved artifacts exist, inspect the live schema, and complete a one-document pilot before the full corpus. The runner expects a 47-document curated selection in this checked-in code; do not use it unchanged for a different corpus.

### 4.3 Configure admin ingestion

1. Create the client admin's account using the normal email or Google sign-in flow.
2. Find that user's UUID in the client Supabase project's Auth users list.
3. Set backend-only `ADMIN_USER_IDS` to that UUID. Multiple administrators can be comma-separated. Do not put the list in browser-visible variables.
4. Restart/redeploy the Python backend. Sign in as the allowlisted user; an **Admin · Ingest documents** link appears in the chat sidebar and opens `/admin/ingest`.

The admin accepts one readable PDF up to 10 MB per request. It processes the uploaded bytes in temporary local storage, extracts text, chunks and validates it, applies the existing quality-selection rules, creates BGE-M3 embeddings for accepted chunks, verifies the live legal database schema, and writes the document and chunks through the existing transactional vector-store method. Rejected/quarantined chunks are not added to retrieval. Scanned PDFs without extractable text are not OCR-processed. The original upload is not retained. SHA-256 bytes provide a stable source identity, so retrying the same PDF updates the existing source record.

The ingestion request is synchronous and permits one in-process upload at a time. Large PDFs may take several minutes. The Next.js route has a 15-minute request timeout, but cloud providers can impose shorter limits; confirm the selected plan supports the request duration. For high-volume or production workloads, move ingestion to a durable background job queue before relying on long-running uploads.

### 4.4 Search indexes

The legal schema migration creates `legal_chunks.embedding` as `vector(1024)`. Run [`services/rag/retrieval/hybrid_search_indexes.sql`](../services/rag/retrieval/hybrid_search_indexes.sql) after the tables exist. It creates the cosine HNSW index and full-text GIN index with statements that work in Supabase SQL Editor. If the corpus grows large, schedule index creation during a maintenance window because building indexes uses CPU and can hold locks.

## 5. Configure authentication

Email/password and Google sign-in are supported.

1. In Supabase Auth, configure email confirmation behavior and the project's site URL.
2. Add the local callback `http://localhost:3000/auth/callback` to the allowed redirect URLs.
3. Add the deployed app's exact callback URL, such as `https://<your-frontend-domain>/auth/callback`, to the allowed redirect URLs.
4. For Google sign-in, enable Google as a Supabase Auth provider and enter the OAuth client ID and secret from Google Cloud.
5. In Google Cloud, set the authorized redirect URI to the Supabase Auth callback URL displayed by Supabase for that provider. This is the Supabase callback URL, not the application's `/auth/callback` route.
6. Test email/password and Google sign-in in the browser after verifying the Supabase hostname resolves.

If the browser reports `ERR_NAME_NOT_RESOLVED` or `DNS_PROBE_FINISHED_NXDOMAIN`, check the Project URL first. OAuth provider settings cannot fix an invalid or nonexistent Supabase hostname.

## 6. Run locally on Windows

Run commands from the repository root in PowerShell. Keep the frontend and backend running in separate terminals.

### 6.1 Install JavaScript dependencies

```powershell
npm ci
```

Copy the template before editing it on any platform:

```powershell
Copy-Item .env.example .env.local
```

On macOS/Linux, use `cp .env.example .env.local` instead.

### 6.2 Create a Python environment and install RAG dependencies

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r services/rag/requirements-rag.txt
```

If PowerShell blocks activation, use `Set-ExecutionPolicy -Scope Process Bypass` in that terminal and activate again. This changes policy only for the current process. Alternatively invoke `.venv\Scripts\python.exe` directly instead of activating.

On macOS/Linux, create and activate the environment with `python3.11 -m venv .venv` and `source .venv/bin/activate`, then run the same `python -m pip install -r services/rag/requirements-rag.txt` command.

The RAG requirements include the API, ingestion, PyTorch, and local BGE-M3 dependencies. They are large and the first model use may download weights. The runtime's Prompt Guard model can also download on the first guarded request; provide a permitted `HF_TOKEN` or pre-cache the model before starting a restricted cloud deployment.

### 6.3 Start the Python API

Terminal 1:

```powershell
.\.venv\Scripts\Activate.ps1
python -m uvicorn services.main:app --reload --host 127.0.0.1 --port 8000
```

Confirm `http://127.0.0.1:8000/health` returns JSON with `status: ok`. This health route only proves the API process is responding; it does not verify the Gemini key, database schema, or model downloads.

### 6.4 Start the Next.js app

Terminal 2:

```powershell
npm run dev
```

Open `http://localhost:3000`. Sign in, create a conversation, and ask a legal question. The first request can take longer while Python initializes local models. A successful answer should include source metadata. Try both response-language options if needed. Chat accepts up to five supported attachments with a 10 MB combined limit; the backend validates them. The separate admin ingestion endpoint accepts one PDF up to 10 MB.

## 7. Deploy to cloud

The app needs two separately configured services. A typical setup is a Node.js host for Next.js and a persistent Python web service/container for FastAPI. Provider terminology differs, so use the provider's current Node and Python deployment instructions.

### 7.1 Deploy the Python service

- Build/install from the repository root with `python -m pip install -r services/rag/requirements-rag.txt`.
- Start with `python -m uvicorn services.main:app --host 0.0.0.0 --port <PORT>`, replacing `<PORT>` with the port supplied/configured by the provider. Do not use `--reload` in production.
- Configure backend-only environment variables: Supabase URL/JWT algorithm, database URL, Gemini key/model, `ADMIN_USER_IDS`, and Hugging Face token if needed. Mount Google Drive credentials and set the Drive folder ID only if using the separate staged corpus tools.
- Allow outbound HTTPS access to Supabase, Gemini, and the model registry if weights are fetched at runtime.
- Provide sufficient RAM, disk, and startup timeout for BGE-M3 and Prompt Guard. Consider pre-caching weights or mounting a persistent cache volume so deploys do not download models on every restart.
- Keep the database URL and model/API credentials in the provider's secret store. Do not expose them as `NEXT_PUBLIC_*` variables.
- Prefer a private/internal backend URL reachable by the Next.js server. If the backend must be publicly reachable, use HTTPS and the provider's access/network controls. The backend validates Supabase bearer tokens, but should still be protected from unnecessary public traffic.

### 7.2 Deploy the Next.js service

- Build from the repository root with `npm ci` followed by `npm run build`.
- Start the production server with `npm run start` (or the provider's equivalent Node.js start command).
- Set `NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` to the client project values.
- Set `RAG_API_URL` to the deployed Python service's reachable URL, without needing a trailing slash.
- Ensure the host supports server-rendered Next.js and the Next.js 16 `proxy.ts` convention. Do not use static export for this application.
- Rebuild/redeploy whenever `NEXT_PUBLIC_*` values change because they are embedded into browser-side code at build time.

### 7.3 Finalize production auth and database access

- Add the production app callback URL to Supabase Auth's allowed redirects and set the production site URL.
- Complete the Google OAuth production setup with the Supabase callback URI from the provider settings.
- Apply the chat and legal schema migrations, then run this guide's SQL verification queries.
- Import or ingest legal corpus data; empty legal tables return no sources.
- Use separate client-owned credentials and projects; do not reuse internship/developer credentials.
- Verify deployment from a real browser: login, create conversation, ask a question, confirm citations/sources, refresh the page, and confirm history persists.

Cloud deployment is not fully automated by this repository. Docker Compose supports a local two-container setup, but there is no provider-specific cloud configuration. The commands above are the application build and start commands; the platform's service creation, network wiring, secrets, model cache, database provisioning, and scaling settings must also be completed.

## 8. Troubleshooting

| Symptom | Likely cause | What to check |
|---|---|---|
| `DNS_PROBE_FINISHED_NXDOMAIN`, `ERR_NAME_NOT_RESOLVED`, `AuthRetryableFetchError` | Supabase host is misspelled, deleted, or not resolvable from the network | Copy the Project URL from the correct Supabase project. Check DNS/VPN. Restart Next.js after editing `.env.local`. |
| Browser repeatedly requests `grant_type=refresh_token` | A previously stored browser session is being refreshed | Fix the Supabase URL first, then clear site data for the local/deployed app and sign in again. |
| Login succeeds but chat API returns 401 | Missing/expired bearer token or backend JWT settings do not match Supabase | Confirm Next.js can access Supabase; check `SUPABASE_JWT_ALGORITHM`, URL, and signing configuration in Python environment. |
| Chat request returns 503 | Backend cannot initialize pipeline, access DB/Gemini, or persist chat | Read Python logs; check `SUPABASE_DB_URL`, Gemini key/model, connectivity, required tables, vector dimensions, and model cache. |
| Response says conversation not found | Conversation ID does not belong to authenticated user or chat migration/data is missing | Confirm migration ran and client is signed into the expected project. |
| Retrieval returns no sources | Legal tables are empty, corpus was not imported, or query indexes/schema mismatch | Check `legal_documents` and `legal_chunks`, 1,024-dimension embeddings, full-text/vector columns, and retrieval indexes. |
| Prompt Guard fails on first request | Weights are not cached and Hugging Face access/token is unavailable | Grant model access, provide `HF_TOKEN` to backend, or pre-cache weights. Review Python startup/request logs. |
| Gemini tool-call/model error | Model is unavailable to key or not compatible with the agent flow | Set `GEMINI_MODEL` to an available Gemini 3/4 model and restart/redeploy. |
| Cloud deploy times out or restarts during first request | Model downloads/loads exceed memory or startup/request limits | Pre-cache model files, use persistent storage, raise memory/timeouts, or choose an appropriate persistent service. |
| Google sign-in returns to an error page | Redirect URI mismatch or Supabase host/provider config issue | Distinguish the Google-to-Supabase callback URI from the Supabase-to-app `/auth/callback` URL and check both allowlists. |

## 9. Handoff checklist

- [ ] Client has the repository and a copy of this guide.
- [ ] Client owns/controls Supabase, Gemini, Google OAuth, Hugging Face, and (if used) Google Drive credentials.
- [ ] New client credentials have been issued; prior development credentials are rotated/revoked where applicable.
- [ ] `.env.local` is created locally or cloud variables are stored in the hosting provider's secret store; no secrets are committed.
- [ ] Chat migration has been applied to the client Supabase project.
- [ ] Legal corpus schema, documents, chunks, and matching 1,024-dimensional vectors have been transferred or ingested and verified.
- [ ] Supabase redirect URLs are configured for local and production environments.
- [ ] Both services are running and the end-to-end login, question, source, and persistence flow has been checked.
- [ ] Client has an agreed procedure for corpus updates, database backup/restore, credential rotation, and model upgrades.

## 10. Related project documentation

- [`README.md`](../README.md) — brief developer startup notes.
- [`services/rag/ingestion/README.md`](../services/rag/ingestion/README.md) — ingestion commands and embedding/storage details.
- [`services/rag/ingestion/INGESTION_DATAFLOW.md`](../services/rag/ingestion/INGESTION_DATAFLOW.md) — ingestion stages and data identity rules.
- [`docs/PIPELINE_ARCHITECTURE.md`](PIPELINE_ARCHITECTURE.md) — request/pipeline scenarios and implementation status; compare older statements with current code.
- [`docs/PROMPT_INVENTORY.md`](PROMPT_INVENTORY.md) — model prompts and guardrail notes.
- [`services/evals/README.md`](../services/evals/README.md) — evaluation commands and model compatibility notes.
