# Local setup

This guide runs the Next.js frontend and FastAPI backend on macOS or Linux. Run commands from the repository root unless a step says otherwise.

## Prerequisites

- Python 3.12 recommended for the pinned backend stack.
- Node.js and npm versions supported by the installed Next.js version.
- A Supabase project with Auth and PostgreSQL enabled.
- A Gemini API key.
- Git and a terminal.

The BGE-M3 and Prompt Guard weights download on first use. Backend dependency installation and the first model startup can take several minutes.

## 1. Install Python dependencies

Create the virtual environment beside the repository. Keeping it outside the repo prevents the broad TypeScript file include from scanning Python packages.

```bash
python3.12 -m venv ../ccpeeps-legal-ai-venv
source ../ccpeeps-legal-ai-venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r services/rag/requirements-rag.txt
```

The maintained backend install manifest is `services/rag/requirements-rag.txt`; it includes the ingestion and BGE-M3 requirements. The root `requirements.txt` is a pinned environment snapshot.

## 2. Install frontend dependencies

In another terminal, from the repository root:

```bash
npm ci
```

## 3. Configure environment variables

Create a root `.env` for the backend and a root `.env.local` for the frontend. Both files are ignored by Git. Do not commit API keys, database credentials, or JWT secrets.

Backend `.env`:

```dotenv
GEMINI_API_KEY=your-gemini-api-key
GEMINI_MODEL=gemini-3.8-flash
SUPABASE_DB_URL=your-supabase-postgres-connection-string
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_JWT_ALGORITHM=your-project-signing-algorithm
```

Use `GOOGLE_API_KEY` instead of `GEMINI_API_KEY` if that is how the key is named in your setup. Use `DATABASE_URL` instead of `SUPABASE_DB_URL` if needed. For JWT verification, set the algorithm actually configured in the Supabase project. The backend supports `ES256` and `RS256` through Supabase JWKS, and legacy `HS256` with `SUPABASE_JWT_SECRET`.

Optional backend settings:

```dotenv
GEMINI_REQUEST_TIMEOUT_SECONDS=45
GEMINI_THINKING_LEVEL=low
```

Frontend `.env.local`:

```dotenv
NEXT_PUBLIC_SUPABASE_URL=https://your-project.supabase.co
NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=your-supabase-publishable-key
RAG_API_URL=http://127.0.0.1:8000
```

`RAG_API_URL` is optional when FastAPI runs at its default local address. The Gemini model must support the agent’s schema-constrained JSON and tool-calling flow; the current default is `gemini-3.8-flash`.

## 4. Configure Supabase

1. Apply `supabase/migrations/202612040001_chat_history.sql` in the Supabase SQL editor. It creates the conversation and message tables, indexes, and row-level security policies used by chat history.
2. In Supabase Authentication, enable the sign-in providers you intend to use.
3. Add the local callback URL `http://localhost:3000/auth/callback` to the Supabase redirect URL allow list. Add your deployed callback URL when deploying.
4. Set `SUPABASE_JWT_ALGORITHM` to the signing algorithm shown in your project’s Auth/JWT settings. For `HS256`, also set `SUPABASE_JWT_SECRET`. Do not copy a secret into documentation or Git.

## 5. Start the backend

In a terminal with the Python environment activated:

```bash
uvicorn services.main:app --reload --host 127.0.0.1 --port 8000
```

Check that it responds:

```bash
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/api/health
```

## 6. Start the frontend

In a separate terminal from the repository root:

```bash
npm run dev
```

Open [http://localhost:3000](http://localhost:3000), sign in, and start a conversation. A chat request is sent through the authenticated Next.js route to FastAPI. The composer supports PDFs, common image/audio/video types, and UTF-8 text files; pasted images appear as attachments. Up to five files are allowed with a 10 MB combined limit, and FastAPI validates them again.

## 7. Build and run with Docker Compose

The repository includes `Dockerfile.api` for FastAPI, `Dockerfile.web` for Next.js, and `docker-compose.yml` to build and run both services together. Install and start Docker Desktop (or Docker Engine with the Compose plugin) first.

Compose needs both environment files at the repository root:

- `.env` contains backend settings such as the Gemini key, database URL, and JWT verification configuration.
- `.env.local` contains the Supabase URL and publishable key used by the Next.js build. The Compose file also loads it into the API container.

Use the same private values described in section 3. Do not put secrets in Docker build arguments; Compose passes only the browser-safe Supabase URL and publishable key to the Next.js build.

Build the two Docker images:

```bash
docker compose --env-file .env.local build api web
```

The image tags configured in `docker-compose.yml` are `ccpeeps-api:local` and `ccpeeps-frontend:local`. Create and start both containers on Compose's internal network:

```bash
docker compose --env-file .env.local up -d
```

The frontend container reaches the backend at `http://api:8000` over that internal network. Open [http://localhost:3000](http://localhost:3000). The API health endpoints are available at `http://localhost:8000/health` and `http://localhost:8000/api/health`.

Useful commands:

```bash
docker compose ps                 # Show service/container state
docker compose logs -f api        # Follow backend logs
docker compose logs -f web        # Follow frontend logs
docker compose stop               # Stop containers, keep them
docker compose start              # Start stopped containers
docker compose down               # Stop and remove containers and network
docker compose --env-file .env.local up --build -d  # Rebuild and recreate after code changes
```

To build an image without starting containers, run the `build` command. `up` creates and starts the containers from those images. The current Compose file does not configure a persistent model-cache volume, so a newly created API container may download BGE-M3 or Prompt Guard weights again. Chat data remains in Supabase PostgreSQL.

## 8. Run checks

Activate the Python environment before running Python checks:

```bash
python -m pytest services/rag/test services/document_analysis/test_analyzer.py services/guardrails/tests -q
```

Run frontend checks from the repository root:

```bash
npx tsc --noEmit
npm run lint
npm run build
```

`package.json` does not currently define an `npm test` script.

## 9. Troubleshooting

- **Frontend cannot reach FastAPI:** check that the backend is running on port 8000 and that `RAG_API_URL` matches its address.
- **JWT verification is unavailable:** check `SUPABASE_URL` and `SUPABASE_JWT_ALGORITHM`. For HS256, check that `SUPABASE_JWT_SECRET` is configured. Never paste token or secret values into logs or chat.
- **No Gemini answer:** check the backend terminal for the first error from model initialization or generation. Confirm `GEMINI_MODEL` is a supported Gemini 3 or 4 model and that the API key is valid and has available quota.
- **First request is slow:** initial startup can load the local BGE-M3 and Prompt Guard models. Later requests should not need to download those weights again.
- **TypeScript checks run for a long time:** keep the Python virtual environment outside the repository as shown above; `tsconfig.json` includes TypeScript files recursively.
- **Compose says an environment variable is missing:** make sure `.env.local` exists and has both `NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY`; start Compose with `--env-file .env.local` as shown above. The API service also requires its backend values in `.env`.
- **The web container cannot reach the API:** use the Compose service URL `http://api:8000` inside Docker. `127.0.0.1` inside the web container refers to the web container itself.
- **Docker build fails or takes a long time:** the API image installs the BGE-M3 and ingestion dependency set. Check Docker's available disk space and inspect `docker compose logs api` after startup.

For the system components and request lifecycle, see [README.md](README.md). For a folder-by-folder source map, see [CODEBASE.md](CODEBASE.md).
