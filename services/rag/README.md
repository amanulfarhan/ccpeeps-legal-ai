# Retrieval augmented generation

This package provides the legal retrieval and answer pipeline used by the
FastAPI service.

- `retrieval/` embeds questions, runs Postgres vector and keyword search, and
  assembles source-grounded answers.
- `ingestion/` extracts and chunks PDFs, validates content, creates BGE-M3
  vectors, and writes legal records.
- `test/` contains RAG and ingestion checks.
- `processed/` and report folders contain generated or historical artifacts;
  generated processing artifacts are Git-ignored.

The runtime expects `public.legal_documents`, `public.legal_chunks`, and
1024-dimensional BGE-M3 vectors. The `/admin/ingest` endpoint processes PDF
bytes directly. The staged batch runner is a separate Drive-backed workflow.
See [the ingestion guide](ingestion/README.md) and
[the client setup guide](../../docs/CLIENT_SETUP_AND_DEPLOYMENT.md).
