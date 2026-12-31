# CCpeeps Legal AI Assistant

This repository contains the Next.js frontend and the Python legal RAG service.

For a complete client handoff covering local prerequisites, Supabase setup, legal corpus provisioning, cloud deployment, and troubleshooting, see the [Client Setup and Deployment Guide](docs/CLIENT_SETUP_AND_DEPLOYMENT.md). For the repository tree and architecture overview, see [CODEBASE.md](CODEBASE.md).

## Run locally

Run both services from the repository root, in separate terminals.

Install the Python dependencies into the active virtual environment:

```powershell
python -m pip install -r services/rag/requirements-rag.txt
```

Start the Python API:

```powershell
python -m uvicorn services.main:app --reload --port 8000
```

Start the Next.js frontend:

```powershell
npm run dev
```

Open [http://localhost:3000](http://localhost:3000). The chat sends questions to the Next.js `/api/ask` route, which forwards them to the Python RAG API at `http://127.0.0.1:8000`. Set `RAG_API_URL` in the frontend environment when the Python API uses a different URL.

## Project map

- [src/README.md](src/README.md) - frontend routes, Supabase clients, and upload flow.
- [services/README.md](services/README.md) - Python service layout and startup.
- [services/agent/README.md](services/agent/README.md) - tool planning and answer validation.
- [services/guardrails/README.md](services/guardrails/README.md) - request and response safety checks.
- [services/rag/README.md](services/rag/README.md) - retrieval and ingestion overview.
- [services/rag/retrieval/README.md](services/rag/retrieval/README.md) - legal search and database expectations.
- [services/rag/ingestion/README.md](services/rag/ingestion/README.md) - PDF processing and staged corpus commands.
- [services/document_analysis/README.md](services/document_analysis/README.md) - standalone PDF analysis utility.
- [supabase/README.md](supabase/README.md) - database migrations and legal schema setup.
- [docs/README.md](docs/README.md) - project documentation index.
- `services/rag/test/` and other test folders contain automated checks, not runtime services.
- `services/evals/README.md` covers optional LLM quality evaluations.

## Authentication and chat history

The app uses Supabase Auth for email/password and Google sign-in. Before using chat, apply [`supabase/migrations/202612040001_chat_history.sql`](supabase/migrations/202612040001_chat_history.sql) in the Supabase SQL editor. The app requires `NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` in `.env.local`.

For Google sign-in, enable Google under Supabase Authentication → Sign In / Providers and add the Google OAuth client credentials. In Google Cloud, set the authorized redirect URI to the Supabase project's Auth callback URL shown in its provider settings. In Supabase URL configuration, allow `http://localhost:3000/auth/callback` and the deployed app's matching callback URL. For email/password, configure email confirmation and allow the same callback URL in Supabase. The authenticated Next.js route loads the selected user's saved chat turns and forwards up to the latest 40 messages as context to the RAG service; complete chat history remains saved in Supabase.

The RAG service needs `SUPABASE_DB_URL` (or `DATABASE_URL`), a Gemini API key, and the BGE-M3 model/cache configured as described in [the ingestion guide](services/rag/ingestion/README.md). Follow the [client setup guide](docs/CLIENT_SETUP_AND_DEPLOYMENT.md) to create the chat and legal corpus tables in a new Supabase project. The Python service exposes `GET /health` and `POST /api/ask`. The ask endpoint accepts a question and response language (`English` or `Malayalam`), and returns the generated answer with retrieved source metadata.

Signed-in administrators listed by UUID in the backend-only `ADMIN_USER_IDS` setting can use `/admin/ingest` to add one PDF at a time. The backend processes the upload temporarily, then writes accepted chunks and document metadata to Postgres. It does not retain the original PDF. See the [client setup and deployment guide](docs/CLIENT_SETUP_AND_DEPLOYMENT.md) for configuration and limits.

The main frontend page is [src/app/page.tsx](src/app/page.tsx). The API forwarding route is [src/app/api/ask/route.ts](src/app/api/ask/route.ts). The Python endpoint is [services/main.py](services/main.py).

## Learn Next.js

- [Next.js Documentation](https://nextjs.org/docs)
- [Learn Next.js](https://nextjs.org/learn)
- [Next.js on GitHub](https://github.com/vercel/next.js)
