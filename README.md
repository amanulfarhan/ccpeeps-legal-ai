# CCpeeps Legal AI

CCpeeps Legal AI is a legal research chat application for Indian law. It combines a Next.js frontend, Supabase authentication and PostgreSQL, and a FastAPI service that coordinates Gemini, legal retrieval, and response validation.

For local installation and configuration, see [SETUP.md](SETUP.md).
For a file-by-file guide, see [CODEBASE.md](CODEBASE.md).

## Architecture

```mermaid
flowchart LR
    User --> UI[Next.js chat UI]
    UI --> Route[Next.js /api/ask]
    Route -->|Supabase access token + request| API[FastAPI /api/ask]
    API --> Auth[JWT validation and conversation ownership]
    Auth --> History[(Supabase PostgreSQL chat history)]
    Auth --> Guard[Input guardrails]
    Guard --> Agent[Gemini legal orchestration agent]
    Agent -->|legal search| Retrieval[Hybrid legal retrieval]
    Retrieval --> DB[(PostgreSQL legal chunks)]
    Agent -->|question, history, evidence, document context| Answer[LegalQAPipeline.answer]
    Answer --> Validate[Answer and source validation]
    Validate --> Persist[(Persist messages and sources)]
    Persist --> Route
    Route --> UI
```

### Request flow

1. The chat UI in `src/app/page.tsx` sends a question, conversation ID, selected response language, and optional supported attachments to the Next.js `POST /api/ask` route. It accepts PDFs, common images, audio/video files, and UTF-8 text files; pasted images appear as composer attachments.
2. `src/app/api/ask/route.ts` uses the Supabase server client to verify the signed-in user, checks conversation ownership, and forwards the Supabase access token as a bearer token to FastAPI.
3. `services/main.py` verifies the JWT signature and required claims. It takes the user UUID from the verified token, checks conversation ownership, and loads recent persisted history.
4. The backend runs its input guardrails. Malayalam questions are translated to English for retrieval; the original question remains the question used for the final answer.
5. `services/agent/orchestrator.py` gives Gemini the current request, recent history, requested response language, and optional PDF. It coordinates legal database search and the specialized IPC/BNS conversion path when applicable. Search calls use the existing bounded hybrid retriever.
6. `LegalQAPipeline.answer()` in `services/rag/retrieval/legal_qa.py` generates the user-facing answer from the original question, history, retrieved legal passages, evidence status, and any document context.
7. FastAPI validates the answer and source labels, checks the output guardrail, persists the user and assistant messages with sources, and returns `{ "answer", "sources" }` through the Next.js route.

### Main components

| Component | Responsibility |
|---|---|
| `src/app/page.tsx` | Chat UI, response-language selector, conversation display, and file attachment selection/paste. |
| `src/app/api/ask/route.ts` | Server-side Supabase user verification, conversation ownership check, and authenticated forwarding to FastAPI. |
| `services/main.py` | FastAPI endpoints, JWT verification, conversation history, attachment validation, guardrails, orchestration, answer checks, and transactional chat persistence. |
| `services/agent/prompts.py` | The modular `SYSTEM_PROMPT` used by the legal orchestration agent. |
| `services/agent/orchestrator.py` | Gemini tool loop, retrieval limits, evidence metadata, optional PDF context, and IPC/BNS conversion routing. |
| `services/rag/retrieval/retrieval.py` | Existing semantic and BM25 retrieval fused with Reciprocal Rank Fusion (RRF). |
| `services/rag/retrieval/query_translator.py` | Script-based language detection and Malayalam-to-English retrieval-query translation. |
| `services/rag/retrieval/legal_qa.py` | Final answer generation and legal source formatting. |
| `services/document_analysis/` | Separate PDF analysis service and prompt. It remains available independently of the chat agent. |
| `services/guardrails/` | NeMo input/output rails and Prompt Guard integration. |

## Data and security

- Supabase Auth manages user sessions in the frontend. FastAPI validates the forwarded access token and derives the authenticated UUID from its verified `sub` claim.
- The `conversations` and `chat_messages` tables store user-owned conversations, full chat turns, and source metadata. The migration is in `supabase/migrations/202612040001_chat_history.sql`.
- The chat route accepts up to five request-bound attachments with a combined 10 MB maximum. The backend checks supported media types, validates PDF and image content, and passes the attachment bytes directly to Gemini. Attachment bytes are not persisted as conversation history.
- Legal retrieval uses local BGE-M3 query embeddings, PostgreSQL vector search, BM25 text search, and RRF. The retrieval implementation is in `services/rag/retrieval/retrieval.py`.
- Input and output checks are implemented in `services/guardrails/`. They complement the agent and answer validation; they do not replace source grounding.

## API endpoints

| Service | Endpoint | Purpose |
|---|---|---|
| FastAPI | `GET /health` | Basic backend health check. |
| FastAPI | `GET /api/health` | Legal RAG service health check. |
| FastAPI | `POST /api/ask` | Authenticated legal question or supported attachment request. Requires `Authorization: Bearer <Supabase access token>`. |
| Next.js | `POST /api/ask` | Authenticates the browser session and forwards the request to FastAPI. |

## Repository map

```text
src/                         Next.js pages, Supabase clients, and API routes
services/main.py             FastAPI application and chat request lifecycle
services/agent/              Agent prompt, orchestration, and validation
services/rag/retrieval/      Query translation, hybrid retrieval, and final answers
services/rag/ingestion/      Legal document processing and embedding utilities
services/document_analysis/  Standalone PDF analysis service
services/guardrails/         NeMo rails and Prompt Guard
supabase/migrations/         Database migrations and row-level security policies
docs/                        Prompt and pipeline documentation
```

## Checks

The repository’s Python tests are under `services/rag/test`, `services/document_analysis`, and `services/guardrails/tests`. There is no `npm test` script in `package.json`.

```bash
python -m pytest services/rag/test services/document_analysis/test_analyzer.py services/guardrails/tests -q
npx tsc --noEmit
npm run lint
npm run build
```
