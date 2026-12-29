# Python services

`services/` contains the FastAPI application and the Python modules it calls.

## Runtime

- `main.py` verifies Supabase access tokens, enforces the admin UUID allowlist,
  handles chat requests, and writes conversation history.
- `agent/` plans legal requests and validates tool results.
- `guardrails/` checks user input and generated output.
- `rag/` embeds queries, searches the legal corpus, and prepares grounded answers.
- `document_analysis/` is a separate reusable PDF analysis utility.
- `evals/` contains optional model and retrieval evaluations.

Start the API from the repository root after installing
`services/rag/requirements-rag.txt` and configuring `.env.local`:

```powershell
python -m uvicorn services.main:app --reload --host 127.0.0.1 --port 8000
```

The backend uses the `SUPABASE_DB_URL` PostgreSQL connection string and does not
use browser Supabase keys for SQL access. Admin PDF uploads are processed from
temporary bytes; the separate staged corpus commands can still read Google
Drive when configured.
