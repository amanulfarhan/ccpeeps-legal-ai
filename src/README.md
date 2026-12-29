# Next.js application

This directory contains the browser-facing application and its server routes.

## Main areas

- `app/page.tsx` is the authenticated legal chat interface.
- `app/login/` and `app/auth/callback/` handle Supabase sign-in.
- `app/admin/ingest/` provides the administrator PDF upload screen.
- `app/api/` contains server routes for chat, conversations, health, and admin ingestion.
- `lib/supabase/` contains browser, server, and request-proxy clients.
- `proxy.ts` refreshes the Supabase session for application requests.

## Run

From the repository root, set `NEXT_PUBLIC_SUPABASE_URL` and
`NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` in `.env.local`, then run:

```powershell
npm ci
npm run dev
```

See [the client setup guide](../docs/CLIENT_SETUP_AND_DEPLOYMENT.md) for Auth
redirects, Python API configuration, and production deployment.

The admin upload sends PDF bytes to FastAPI. It does not store the original
PDF in Google Drive.
