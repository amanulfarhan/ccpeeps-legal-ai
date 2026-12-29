# RAG and ingestion checks

This directory contains automated checks for PDF extraction, cleaning,
chunking, retrieval, quality selection, vector storage, and chat backend
behavior. The tests use fixtures and fake database/model collaborators where
possible; they do not require the client's production Supabase project.

From the repository root, run the RAG checks with:

```powershell
python -m pytest services/rag/test -q
```

Do not point test fixtures or local experiments at a production database.
