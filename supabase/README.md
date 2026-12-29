# Supabase database setup

This directory contains SQL for a client-owned Supabase project. Follow the
[client setup guide](../docs/CLIENT_SETUP_AND_DEPLOYMENT.md) for the complete
project, Auth, connection string, and deployment steps.

## SQL files

1. `migrations/202612040001_chat_history.sql` creates `conversations` and
   `chat_messages`, with row-level security policies that scope chat history
   to the signed-in Supabase user.
2. `migrations/202612300000_legal_corpus_schema.sql` enables pgvector and
   creates `legal_documents` and `legal_chunks`. It includes a
   `vector(1024)` embedding column, document/chunk identity constraints, and
   RLS that keeps corpus tables unavailable to browser roles.
3. `migrations/202612300001_generic_legal_document_sources.sql` adds
   `source_type` and `source_id`, backfills existing Drive records, and makes
   `source_url` nullable for direct uploads.
4. `../services/rag/retrieval/hybrid_search_indexes.sql` creates indexes used
   by semantic and keyword search.

Run the SQL files in Supabase SQL Editor using the client project's database
administrator account. The chat migration can run before or after the legal
schema; run the legal schema before the generic source migration. Apply the
search indexes after both legal tables exist.

The migrations create an empty corpus. They do not copy documents, chunks, or
embeddings from a development project. Admin uploads process PDF bytes
temporarily and store accepted chunks plus metadata. Keep all PostgreSQL
connection strings on the Python backend; never put them in `NEXT_PUBLIC_*`
variables.
