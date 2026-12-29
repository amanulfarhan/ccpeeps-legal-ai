-- Add provider-neutral source identity while preserving existing Drive records.
ALTER TABLE public.legal_documents
  ADD COLUMN IF NOT EXISTS source_type text,
  ADD COLUMN IF NOT EXISTS source_id text;

UPDATE public.legal_documents
SET source_type = COALESCE(
      source_type,
      CASE WHEN source_drive_file_id IS NULL THEN 'legacy' ELSE 'google_drive' END
    ),
    source_id = COALESCE(
      source_id,
      source_drive_file_id,
      'legacy:' || id::text
    );

ALTER TABLE public.legal_documents
  ALTER COLUMN source_type SET NOT NULL,
  ALTER COLUMN source_id SET NOT NULL,
  ALTER COLUMN source_url DROP NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS legal_documents_source_type_source_id_key
  ON public.legal_documents (source_type, source_id);

COMMENT ON COLUMN public.legal_documents.source_type IS
  'Source provider, such as google_drive, direct_upload, or legacy.';
COMMENT ON COLUMN public.legal_documents.source_id IS
  'Provider-specific stable source identity; direct uploads use the PDF SHA-256 digest.';
