-- Run after the legal corpus tables exist. These forms work in the Supabase
-- SQL Editor, which wraps statements in a transaction. Both indexes match the
-- operators/expressions used by retrieval.py. IF NOT EXISTS does not replace
-- an existing index with the same name, so inspect existing definitions first.
CREATE INDEX IF NOT EXISTS idx_legal_chunks_embedding
ON public.legal_chunks
USING hnsw (embedding vector_cosine_ops);

CREATE INDEX IF NOT EXISTS legal_chunks_content_fts_simple_idx
ON public.legal_chunks
USING GIN (to_tsvector('simple'::regconfig, content));
