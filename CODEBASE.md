# Codebase guide

This is a file-by-file map of the tracked project files and the purpose of each folder. It is meant to help a new contributor find where a behavior lives before editing it.

For the system architecture, see [README.md](README.md). For installation and local development, see [SETUP.md](SETUP.md).

## Repository root

| File or folder | What it contains |
|---|---|
| `.gitignore` | Files Git should ignore, including dependencies, build output, local environment files, Python caches, and generated ingestion output. |
| `.vscode/settings.json` | Workspace-specific editor settings. |
| `AGENTS.md` | Repository instructions for coding agents, including the project’s installed Next.js guidance requirement. |
| `README.md` | Project purpose, current architecture, request flow, security/data overview, APIs, and repository map. |
| `SETUP.md` | Local prerequisites, dependency installation, environment configuration, Supabase setup, run commands, and troubleshooting. |
| `CODEBASE.md` | This file-by-file guide. |
| `eslint.config.mjs` | ESLint configuration for the Next.js application. |
| `next.config.ts` | Next.js application configuration. |
| `package.json` | Frontend dependencies and npm scripts. |
| `package-lock.json` | Locked frontend dependency tree used by `npm ci`. |
| `postcss.config.mjs` | PostCSS and Tailwind CSS plugin configuration. |
| `requirements.txt` | Pinned Python environment snapshot. For normal backend setup, use `services/rag/requirements-rag.txt`. |
| `tsconfig.json` | TypeScript compiler options, aliases, and file inclusion rules. |

## `src/` — Next.js frontend

### `src/app/`

| File | What it contains |
|---|---|
| `src/app/layout.tsx` | Root Next.js layout, document metadata, and global page shell. |
| `src/app/globals.css` | Global styles and Tailwind CSS imports/utilities. |
| `src/app/page.tsx` | Main chat interface: conversation list, messages, response-language selector, multi-file attachment UI, image paste, and chat submission. |
| `src/app/login/page.tsx` | Email/password and Google sign-in UI using the Supabase browser client. |
| `src/app/auth/callback/route.ts` | Handles the Supabase auth callback and redirects after sign-in. |

### `src/app/api/`

| File | What it contains |
|---|---|
| `src/app/api/ask/route.ts` | Authenticates the current user with Supabase, verifies conversation ownership, and forwards the question/attachments and bearer access token to FastAPI. |
| `src/app/api/conversations/route.ts` | Lists and creates the signed-in user’s conversations through Supabase. |
| `src/app/api/conversations/[id]/route.ts` | Loads a conversation’s saved messages after checking that it belongs to the signed-in user. |
| `src/app/api/health/route.ts` | Next.js health endpoint. |

### `src/lib/` and proxy

| File | What it contains |
|---|---|
| `src/lib/supabase.ts` | Direct `supabase-js` client created from the public Supabase URL and publishable key. |
| `src/lib/supabase/client.ts` | Browser-side Supabase client for login and client interactions. |
| `src/lib/supabase/server.ts` | Server-side Supabase SSR client backed by request cookies. |
| `src/lib/supabase/proxy.ts` | Supabase session refresh and route protection/redirect logic used by the app proxy. |
| `src/proxy.ts` | Next.js proxy entry point that delegates to the Supabase proxy helper. |

## `services/` — Python backend

### Backend entry point

| File | What it contains |
|---|---|
| `services/__init__.py` | Marks the backend services directory as a Python package. |
| `services/main.py` | FastAPI app, request models, Supabase JWT validation, conversation ownership/history, attachment validation, guardrails calls, agent and answer pipeline orchestration, response validation, and transactional persistence. |

### `services/agent/`

| File | What it contains |
|---|---|
| `services/agent/__init__.py` | Agent package marker. |
| `services/agent/prompts.py` | Modular `SYSTEM_PROMPT` for the Gemini legal orchestration agent. |
| `services/agent/orchestrator.py` | `LegalAgent`, tool-call loop, legal intent/evidence result parsing, retrieval-call and `top_k` limits, PDF message construction, and IPC/BNS conversion routing. |
| `services/agent/validation.py` | Final response shape and citation/source validation helpers. |

### `services/document_analysis/`

This is the standalone document-analysis service. The chat request can also pass PDF bytes to the legal agent; this module has its own prompt and schema.

| File | What it contains |
|---|---|
| `services/document_analysis/__init__.py` | Document-analysis package marker. |
| `services/document_analysis/analyzer.py` | `DocumentAnalyzer`: validates a local PDF path, sends PDF bytes and an optional question to Gemini, and returns a structured analysis. |
| `services/document_analysis/prompts.py` | Document-specific Gemini prompt, separate from the normal Legal RAG and agent prompts. |
| `services/document_analysis/schemas.py` | Pydantic response schema for document-analysis results. |
| `services/document_analysis/test_analyzer.py` | Focused tests for PDF validation, prompt use, structured output, and analysis behavior. |

### `services/guardrails/`

| File or folder | What it contains |
|---|---|
| `services/guardrails/__init__.py` | Guardrails package marker. |
| `services/guardrails/guardrails_service.py` | Initializes NeMo Guardrails and exposes input and output checking methods. |
| `services/guardrails/detector.py` | Prompt Guard model loading, input preparation, and injection/jailbreak detection. |
| `services/guardrails/config/config.yml` | NeMo Guardrails runtime configuration. |
| `services/guardrails/config/rails.co` | NeMo Colang input/output rail definitions. |
| `services/guardrails/config/actions.py` | Actions called by the configured rails, including Prompt Guard checks. |
| `services/guardrails/tests/test_jailbreak.py` | Tests optional jailbreak-classifier behavior. |
| `services/guardrails/tests/test_nemo.py` | Tests application input rail behavior. |
| `services/guardrails/tests/test_prompt_guard.py` | Tests Prompt Guard classification behavior. |

### `services/rag/retrieval/`

| File | What it contains |
|---|---|
| `services/rag/retrieval/__init__.py` | Retrieval package marker. |
| `services/rag/retrieval/prompts.py` | Authoritative normal Legal RAG system prompt used for final answer generation. |
| `services/rag/retrieval/query_translator.py` | Malayalam-script detection and Malayalam-to-English retrieval query translation. |
| `services/rag/retrieval/retrieval.py` | `LegalRetriever`: BGE-M3 semantic search, PostgreSQL full-text/BM25 candidates, and RRF fusion. |
| `services/rag/retrieval/legal_qa.py` | `LegalQAPipeline`: retrieval query preparation, evidence/context formatting, Gemini final answer generation, and source return. |
| `services/rag/retrieval/ipc_bns_conversion.py` | Service for IPC/BNS section correspondence and provision comparison using database mappings and indexed text. |
| `services/rag/retrieval/hybrid_search_indexes.sql` | SQL definitions for the vector and full-text indexes used by hybrid retrieval. |
| `services/rag/retrieval/manual_check.py` | Interactive/manual local check for the RAG pipeline. |

### `services/rag/ingestion/`

These utilities prepare legal source documents and chunks for the PostgreSQL retrieval tables. See [the ingestion README](services/rag/ingestion/README.md) and [the ingestion dataflow](services/rag/ingestion/INGESTION_DATAFLOW.md) for operational details.

| File | What it contains |
|---|---|
| `services/rag/ingestion/__init__.py` | Ingestion package marker. |
| `services/rag/ingestion/README.md` | Ingestion commands, retrieval setup, corpus runner notes, and storage details. |
| `services/rag/ingestion/INGESTION_DATAFLOW.md` | Dataflow documentation for document ingestion. |
| `services/rag/ingestion/pdf_extractor.py` | Reads local PDF pages and extracts text and page metadata. |
| `services/rag/ingestion/text_cleaner.py` | Cleans extracted legal text while retaining useful structure. |
| `services/rag/ingestion/document_processor.py` | Coordinates PDF extraction, cleaning, and document-level processing. |
| `services/rag/ingestion/chunker.py` | General text chunking helpers. |
| `services/rag/ingestion/legal_chunker.py` | Legal-aware chunk construction with provision/section context and provenance. |
| `services/rag/ingestion/chunk_validator.py` | Checks generated legal chunks for expected structure and metadata. |
| `services/rag/ingestion/quality_selection.py` | Selects or quarantines extracted text based on quality/provenance checks. |
| `services/rag/ingestion/document_mapping.py` | Maps source documents and metadata to database/document records. |
| `services/rag/ingestion/embedder.py` | Embedding interface and BGE-M3 embedding implementation. |
| `services/rag/ingestion/vector_store.py` | PostgreSQL connection and vector storage helpers. |
| `services/rag/ingestion/drive_client.py` | Google Drive API client used by corpus ingestion. |
| `services/rag/ingestion/cli.py` | Command-line entry points for extraction/chunking/embedding tasks. |
| `services/rag/ingestion/batch_runner.py` | Discovers and processes batches of legal source PDFs. |
| `services/rag/ingestion/batch_validator.py` | Validates outputs from the batch ingestion process. |
| `services/rag/ingestion/run_legal_corpus.py` | Staged runner for embedding and loading the selected legal corpus. |

### Other `services/rag/` files

| File or folder | What it contains |
|---|---|
| `services/rag/requirements-rag.txt` | Dependency manifest for the full application-facing RAG backend. |
| `services/rag/requirements-ingestion.txt` | Dependencies for ingestion and related Google Drive/Gemini/PDF tasks. |
| `services/rag/requirements-bge-m3.txt` | Optional local BGE-M3 embedding stack dependencies. |
| `services/rag/data/` | Checked-in source PDF input currently used by ingestion/evaluation work. |
| `services/rag/notebook/data_ingestion.ipynb` | Exploratory ingestion notebook; production-style scripts live under `ingestion/`. |
| `services/rag/reports/legal_chunking/` | Checked-in final legal chunking/ingestion report in Markdown and JSON. |
| `services/rag/test/__init__.py` | Test package marker. |
| `services/rag/test/test_agent.py` | Agent prompt, orchestration, tool limits, evidence, and PDF message tests. |
| `services/rag/test/test_chat_backend.py` | FastAPI authentication, ownership, history, persistence, and request-path tests. |
| `services/rag/test/test_retrieval.py` | Query translation and retrieval/answer behavior tests. |
| `services/rag/test/test_pdf_extractor.py` | PDF extraction tests. |
| `services/rag/test/test_document_processor.py` | Document processing tests. |
| `services/rag/test/test_text_cleaner.py` | Text cleanup tests. |
| `services/rag/test/test_chunker.py` | General chunker tests. |
| `services/rag/test/test_legal_chunker.py` | Legal-aware chunking tests. |
| `services/rag/test/test_quality_selection.py` | Text quality selection tests. |
| `services/rag/test/test_ingestion_services.py` | Ingestion service and storage helper tests. |

### `services/evals/`

| File or folder | What it contains |
|---|---|
| `services/evals/__init__.py` | Evaluation package marker. |
| `services/evals/README.md` | Evaluation usage and result interpretation notes. |
| `services/evals/datasets/legal_qa.jsonl` | Legal question/answer evaluation examples in JSON Lines format. |
| `services/evals/run_llm_eval.py` | Runs the configured LLM evaluation workflow and writes reports. |
| `services/evals/reports/*.json` | Machine-readable evaluation results from recorded runs. |
| `services/evals/reports/*.md` | Human-readable summaries of those evaluation runs. |

## `supabase/`

| File | What it contains |
|---|---|
| `supabase/migrations/202612040001_chat_history.sql` | Creates conversations and chat messages, indexes, foreign keys, grants, and row-level security policies. |

## `docs/` — project documentation

| File | What it contains |
|---|---|
| `docs/PIPELINE_ARCHITECTURE.md` | Older scenario audit. It is marked historical because its implementation-status tables predate current PDF and agent integration. |
| `docs/PROMPT_INVENTORY.md` | Prompt text inventory and review for application, translation, document analysis, and guardrails prompts. |

## `models/` — local model cache

`models/jailbreak/` contains local Hugging Face cache metadata/lock files associated with Prompt Guard. Model weights are local runtime artifacts, not application source, and should not be committed.

## Checked-in data and evaluation artifacts

| File | What it contains |
|---|---|
| `services/rag/data/Bharatiya_Nagarik_Suraksha_Sanhita_2023 (1).pdf` | Legal source PDF used by the repository’s ingestion work. |
| `services/rag/reports/legal_chunking/final_ingestion_report.md` | Human-readable final chunking/ingestion report. |
| `services/rag/reports/legal_chunking/final_ingestion_report.json` | Machine-readable final chunking/ingestion report. |
| `services/evals/reports/llm_eval_20261214T193737Z.md` | Human-readable summary of one recorded LLM evaluation run. |
| `services/evals/reports/llm_eval_20261214T193737Z.json` | Machine-readable results for that evaluation run. |
| `services/evals/reports/llm_eval_20261214T194538Z.md` | Human-readable summary of another recorded LLM evaluation run. |
| `services/evals/reports/llm_eval_20261214T194538Z.json` | Machine-readable results for that evaluation run. |

## Local and generated files

These paths are local configuration, caches, or generated output rather than application source:

- `.env`, `.env.local`, and other `.env*` files: local keys, URLs, and configuration. `.gitignore` excludes them.
- `node_modules/` and `.next/`: installed frontend packages and Next.js build/development output.
- Python virtual environments and `__pycache__/`: local Python packages and interpreter cache. Keep the virtual environment outside the repo because `tsconfig.json` includes TypeScript files recursively.
- Downloaded BGE-M3 and Prompt Guard weights: model cache files, normally outside the repository.
- `services/rag/processed/`: local ingestion output and cache files, ignored by Git.
- New files under `services/rag/reports/` may be ignored run output; the final checked-in report files are listed above.
- `next-env.d.ts` and `tsconfig.tsbuildinfo`: generated Next.js/TypeScript files; do not edit as application source.
- `.git/`: Git object database and repository metadata; not application source.
