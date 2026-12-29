# Standalone PDF analysis utility

This package provides a reusable PDF analysis flow separate from the legal
corpus ingestion endpoint. Its schemas, prompt templates, and analyzer are
contained in `schemas.py`, `prompts.py`, and `analyzer.py`.

It uses the configured Gemini API key and `GEMINI_MODEL`. The main chat API has
its own request-scoped PDF handling; the admin corpus upload uses the RAG
ingestion pipeline instead. See `services/main.py` before wiring this utility
into a user-facing route.
