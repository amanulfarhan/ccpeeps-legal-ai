-- Base schema for the legal corpus. Apply before the generic source migration.
-- The backend query code uses the vector type without a schema qualifier, so
-- install pgvector in public for the standard connection search path.
CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;

-- The app casts vectors without a schema qualifier. Relocate a pre-existing
-- Supabase `extensions.vector` installation so the runtime works consistently.
DO $$
DECLARE
  vector_schema text;
BEGIN
  SELECT n.nspname
    INTO vector_schema
    FROM pg_extension AS e
    JOIN pg_namespace AS n ON n.oid = e.extnamespace
   WHERE e.extname = 'vector';

  IF vector_schema IS DISTINCT FROM 'public' THEN
    EXECUTE 'ALTER EXTENSION vector SET SCHEMA public';
  END IF;
END;
$$;

CREATE TABLE IF NOT EXISTS public.legal_documents (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  title text NOT NULL,
  citation text,
  document_type text NOT NULL DEFAULT 'unknown',
  jurisdiction text NOT NULL DEFAULT 'central',
  language text NOT NULL DEFAULT 'unknown',
  source_url text,
  source_authority text,
  version_label text,
  legal_status text NOT NULL DEFAULT 'unknown',
  verification_status text NOT NULL DEFAULT 'unverified',
  source_drive_file_id text,
  ingestion_metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT legal_documents_source_drive_file_id_key UNIQUE (source_drive_file_id)
);

CREATE TABLE IF NOT EXISTS public.legal_chunks (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  document_id uuid NOT NULL REFERENCES public.legal_documents(id) ON DELETE CASCADE,
  chunk_index integer NOT NULL CHECK (chunk_index >= 0),
  section_number text,
  section_title text,
  subsection_number text,
  clause text,
  chapter text,
  page_number integer CHECK (page_number IS NULL OR page_number > 0),
  end_page integer CHECK (end_page IS NULL OR end_page > 0),
  content text NOT NULL,
  embedding public.vector(1024) NOT NULL,
  embedding_model text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT legal_chunks_document_id_chunk_index_key UNIQUE (document_id, chunk_index),
  CONSTRAINT legal_chunks_page_range_check CHECK (
    page_number IS NULL OR end_page IS NULL OR end_page >= page_number
  )
);

-- Legal records are accessed by the trusted Python backend's database
-- connection. Keep them unavailable to browser API roles unless explicit
-- user-facing policies are designed later.
ALTER TABLE public.legal_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.legal_chunks ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.legal_documents, public.legal_chunks FROM anon, authenticated;
