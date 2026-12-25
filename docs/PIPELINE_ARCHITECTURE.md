# Legal AI pipeline architecture

This document describes the current application paths, including the authenticated chat flow, chat-time PDF attachments, and administrator ingestion into the shared legal search corpus. These are separate workflows: attaching a PDF to a chat does not add it to the corpus.

## 1. Normal chat request

```mermaid
flowchart TD
    A[Chat UI] --> B[Next.js POST /api/ask]
    B --> C[Supabase user and conversation ownership]
    C --> D[FastAPI POST /api/ask]
    D --> E[Verify bearer JWT and conversation owner]
    E --> F[Input guardrail]
    F --> G[Language detection and retrieval query preparation]
    G --> H[LegalAgent chooses bounded tools]
    H --> I[LegalRetriever hybrid search]
    H --> J[Optional IPC/BNS conversion]
    I --> K[LegalQAPipeline answer generation]
    J --> K
    K --> L[Citation shape and output guardrails]
    L --> M[Persist chat messages and sources]
    M --> N[Return answer and sources to UI]
```

`src/app/page.tsx` posts questions, response language, conversation ID, and optionally a PDF to `src/app/api/ask/route.ts`. The Next.js route verifies the Supabase session and conversation ownership before forwarding the bearer token to FastAPI.

`services/main.py` verifies the token against the configured Supabase signing algorithm and checks conversation ownership in Postgres. It runs the input guardrail, prepares the retrieval query, invokes `LegalAgent`, calls `LegalQAPipeline.answer`, validates source labels and output safety, and saves the user and assistant turns.

`services/agent/orchestrator.py` provides bounded Gemini tool calling. The agent can request legal retrieval and IPC/BNS conversion through registered tools. Python executes those tools and returns their results to Gemini. The model does not receive arbitrary database or shell access.

`services/rag/retrieval/retrieval.py` performs semantic and keyword retrieval against the legal database, then fuses candidate rankings. `services/rag/retrieval/legal_qa.py` prepares retrieved passages and conversation context for final answer generation. Legal passages are labeled for citation; the deterministic output check confirms cited labels exist in returned sources, but does not prove each claim is supported by its cited passage.

For Malayalam input, `QueryTranslator` uses a script-count heuristic and translates the query for retrieval when it detects Malayalam. The original question remains the answer-generation question. This detector can misclassify transliterated or mixed-script text.

## 2. Chat-time PDF attachment

The chat composer accepts a PDF up to 10 MB and can send it with a question or by itself. Next.js forwards the request to FastAPI, where `AskRequest` and `PDFRequest` validate the name, base64 bytes, PDF signature, readability, page count, and password protection.

The PDF bytes are passed to the agent as request context. This is a request-scoped document analysis path. It does not store the original in Drive, create legal corpus rows, or make the PDF available to other conversations. The standalone `services/document_analysis/analyzer.py` is a separate service and is not the admin ingestion pipeline.

## 3. Administrator legal corpus ingestion

```mermaid
flowchart TD
    A[Admin selects one PDF] --> B[POST /api/admin/ingest]
    B --> C[Next.js authenticates user and forwards bearer token]
    C --> D[FastAPI verifies JWT and ADMIN_USER_IDS allowlist]
    D --> E[Validate PDF and size]
    E --> F[Save source PDF in configured Google Drive folder]
    F --> G[Download source and extract, chunk, validate]
    G --> H[Apply quality selection]
    H --> I[Embed accepted chunks with BGE-M3]
    I --> J[Inspect schema and transactionally store document/chunks]
    J --> K[Report source link and stored chunk count]
```

The chat sidebar exposes **Admin · Ingest documents** after `GET /api/admin/ingest` confirms access. Both the UI access check and upload request are authenticated, but the security decision is made by FastAPI: the verified Supabase user UUID must appear in backend-only `ADMIN_USER_IDS`. Adding a link or changing user-editable profile metadata does not grant admin access.

FastAPI validates one PDF (maximum 10 MB) and saves it into `GOOGLE_DRIVE_FOLDER_ID` using a service account with permission to create files there. The existing read path then processes the Drive file, retaining the real Drive file ID and view link in document metadata. It runs `process_drive_document`, validation, the shared quality-selection decision rules, BGE-M3 embedding, live schema checks, and `SupabaseVectorStore.upsert_source_document_chunks`.

Only accepted chunks enter legal retrieval. Chunks rejected or quarantined by the current per-document quality selection are not embedded or written. The current metadata behavior is conservative: document type is inferred from filename terms where possible, jurisdiction uses the existing title-prefix rule (a title starting with “Kerala” is `state`, otherwise `central`), and citations are not invented or treated as verified. PDF text extraction does not run OCR.

Ingestion is synchronous and the API permits one in-process ingestion at a time. Embedding can take several minutes. The PDF is stored in Drive before database storage, so a later extraction, model, or database failure may leave the original in Drive without searchable chunks. Each upload creates a new Drive ID; uploading the same PDF again is not content-deduplicated. Check Drive and database state before retrying a failed request. Cloud providers may impose request time limits shorter than the Next.js route's configured 15-minute timeout; deployments must account for that or move ingestion to a durable job queue.

## 4. Data and service requirements

- Chat history uses `public.conversations` and `public.chat_messages`, created by `supabase/migrations/202612040001_chat_history.sql` with row-level security.
- Legal retrieval requires the separately provisioned `public.legal_documents` and `public.legal_chunks` schema. The chat migration does not create these tables.
- Search and ingestion require BGE-M3 vectors of dimension 1,024. The legal chunk vector column and query embedder must match.
- The backend needs a Gemini key/model and `SUPABASE_DB_URL` (or `DATABASE_URL`). It verifies user JWTs using the Supabase URL and configured signing algorithm.
- Admin ingestion additionally needs `ADMIN_USER_IDS`, a service-account credential file, `GOOGLE_DRIVE_FOLDER_ID`, Drive create/read permission, and access to BGE-M3 weights.
- Ingestion artifacts under `services/rag/processed/` are Git-ignored. A clean checkout needs an approved corpus import or a fresh ingestion run to populate a new client database.

## 5. Related documentation

- [Client setup and deployment](CLIENT_SETUP_AND_DEPLOYMENT.md)
- [Ingestion services](../services/rag/ingestion/README.md)
- [Ingestion dataflow](../services/rag/ingestion/INGESTION_DATAFLOW.md)
- [Prompt inventory](PROMPT_INVENTORY.md)
- [LLM evaluation guide](../services/evals/README.md)
