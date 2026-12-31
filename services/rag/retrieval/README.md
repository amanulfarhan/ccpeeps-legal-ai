# Legal retrieval

`retrieval.py` combines BGE-M3 cosine similarity search with PostgreSQL full-text
search and reciprocal-rank fusion. It joins `legal_chunks` to `legal_documents`
for titles, citations, jurisdictions, and source URLs.

The database must provide `public.legal_chunks.embedding` as `vector(1024)`,
the chunk/document fields used in `retrieval.py`, and `public.legal_documents`
metadata columns. Run `hybrid_search_indexes.sql` after creating the tables to
add the HNSW cosine and full-text indexes.

Other modules provide legal answer generation, query translation, and the
deterministic IPC/BNS conversion path. The database and Supabase setup is
documented in [`supabase/README.md`](../../../supabase/README.md).
