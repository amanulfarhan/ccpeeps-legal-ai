"use client";

import { useEffect, useState, type FormEvent } from "react";
import Link from "next/link";

// Check administrator access before showing the single-PDF upload form.
type IngestionResult = {
  filename: string;
  source_url: string | null;
  source_type: string;
  source_id: string;
  document_uuid: string;
  document_created: boolean;
  chunks_upserted: number;
  chunks_reviewed: number;
  embedding_model: string;
};

const MAX_PDF_BYTES = 10 * 1024 * 1024;

export default function AdminIngestPage() {
  const [access, setAccess] = useState<"checking" | "allowed" | "denied">("checking");
  const [accessFailure, setAccessFailure] = useState<"sign-in" | "admin" | "service" | "unknown">("unknown");
  const [signedInUserId, setSignedInUserId] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [result, setResult] = useState<IngestionResult | null>(null);

  useEffect(() => {
    // Keep the upload page unavailable until the backend confirms admin authorization.
    let cancelled = false;
    fetch("/api/admin/ingest", { cache: "no-store" })
      .then(async (response) => {
        const body = await response.json().catch(() => null);
        if (cancelled) return;
        setAccess(response.ok ? "allowed" : "denied");
        if (!response.ok) {
          setAccessFailure(
            response.status === 401 ? "sign-in" :
              response.status === 403 ? "admin" :
                response.status >= 500 ? "service" : "unknown",
          );
          setError(body && typeof body.error === "string"
            ? body.error
            : body && typeof body.detail === "string"
              ? body.detail
              : "You do not have permission to ingest documents.");
          if (body && typeof body.authenticated_user_id === "string") {
            setSignedInUserId(body.authenticated_user_id);
          }
        }
      })
      .catch(() => {
        if (!cancelled) {
          setAccess("denied");
          setAccessFailure("service");
          setError("Could not reach the ingestion service.");
        }
      });
    return () => { cancelled = true; };
  }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    // The browser performs quick checks; the API route and backend validate the upload again.
    event.preventDefault();
    setError("");
    setResult(null);
    if (!file) {
      setError("Choose a PDF file first.");
      return;
    }
    if (!file.name.toLowerCase().endsWith(".pdf") || file.size > MAX_PDF_BYTES) {
      setError("Choose a PDF file that is 10 MB or smaller.");
      return;
    }

    const body = new FormData();
    body.set("file", file);
    setBusy(true);
    setMessage("Sending the PDF to the legal processing service...");
    try {
      const response = await fetch("/api/admin/ingest", {
        method: "POST",
        body,
        cache: "no-store",
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        setError(payload && typeof payload.error === "string"
          ? payload.error
          : payload && typeof payload.detail === "string"
            ? payload.detail
            : "Document ingestion failed.");
        setMessage("");
        return;
      }
      setResult(payload as IngestionResult);
      setMessage("Document ingested successfully. It is now available to legal search.");
      setFile(null);
      const input = document.getElementById("legal-pdf") as HTMLInputElement | null;
      if (input) input.value = "";
    } catch {
      setError("The ingestion request failed. Check the service logs before retrying.");
      setMessage("");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="min-h-screen bg-slate-50 px-4 py-10 text-slate-800 sm:px-8">
      <div className="mx-auto max-w-3xl">
        <Link href="/" className="text-sm font-medium text-indigo-700 hover:underline">← Back to chat</Link>
        <header className="mb-8 mt-5">
          <p className="text-xs font-bold uppercase tracking-[0.16em] text-indigo-600">Administrator</p>
          <h1 className="mt-2 text-3xl font-bold tracking-tight">Ingest a legal document</h1>
          <p className="mt-3 max-w-2xl leading-7 text-slate-600">
            Upload one PDF. The service extracts and validates its text, creates legal chunks,
            embeds them with BGE-M3, and writes the document and chunks to the legal database.
            The original PDF is processed temporarily and is not saved to Google Drive.
          </p>
          <p className="mt-3 max-w-2xl text-sm leading-6 text-slate-500">
            Document type and jurisdiction use the current filename-based rules. Citations are not
            invented or verified automatically, and scanned pages are not OCR-processed.
          </p>
          <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-500">
            Identical PDF bytes use the same source identity, so retrying an upload updates the
            existing document instead of creating a duplicate.
          </p>
        </header>

        <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8">
          {access === "checking" ? (
            <p className="text-sm text-slate-600">Checking administrator access…</p>
          ) : access === "denied" ? (
            <div role="alert" className="rounded-xl bg-rose-50 p-4 text-sm text-rose-800">
              {error || "Administrator access is required."}
              {accessFailure === "admin" && (
                <>
                  <p className="mt-2 text-rose-700">Compare this signed-in UUID with the UUID in the backend `ADMIN_USER_IDS` setting:</p>
                  {signedInUserId && <code className="mt-2 block break-all rounded-lg bg-white/70 p-2 text-xs text-rose-900">{signedInUserId}</code>}
                </>
              )}
              {accessFailure === "service" && (
                <p className="mt-2 text-rose-700">Check that FastAPI is running and that `RAG_API_URL` points to it. Locally, the default is `http://127.0.0.1:8000`.</p>
              )}
              {accessFailure === "sign-in" && (
                <p className="mt-2 text-rose-700">Sign in to the app, then reload this page.</p>
              )}
            </div>
          ) : (
            <form onSubmit={submit} className="space-y-5">
              <div>
                <label htmlFor="legal-pdf" className="mb-2 block text-sm font-semibold">PDF document</label>
                <input
                  id="legal-pdf"
                  type="file"
                  accept="application/pdf,.pdf"
                  disabled={busy}
                  onChange={(event) => {
                    setFile(event.target.files?.[0] ?? null);
                    setError("");
                    setResult(null);
                  }}
                  className="block w-full rounded-xl border border-slate-300 px-3 py-3 text-sm file:mr-4 file:rounded-lg file:border-0 file:bg-indigo-50 file:px-3 file:py-2 file:font-semibold file:text-indigo-700"
                />
                <p className="mt-2 text-xs text-slate-500">PDF only, maximum 10 MB. Image-only scans may extract little or no text; this pipeline does not run OCR.</p>
              </div>

              {file && <p className="text-sm text-slate-600">Selected: {file.name} ({(file.size / (1024 * 1024)).toFixed(2)} MB)</p>}

              {message && <p role="status" aria-live="polite" className="rounded-xl bg-indigo-50 px-4 py-3 text-sm text-indigo-800">{message}{busy ? " Processing may take several minutes." : ""}</p>}
              {error && <p role="alert" className="rounded-xl bg-rose-50 px-4 py-3 text-sm text-rose-800">{error}</p>}

              {result && (
                <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-900">
                  <p className="font-semibold">{result.filename}</p>
                  <p className="mt-1">Chunks stored: {result.chunks_upserted} of {result.chunks_reviewed} reviewed</p>
                  <p>Embedding model: {result.embedding_model}</p>
                  {result.source_url ? (
                    <a href={result.source_url} target="_blank" rel="noreferrer" className="mt-2 inline-block font-medium underline">Open source document</a>
                  ) : (
                    <p className="mt-2 text-xs">Original PDF is not stored. Source ID: {result.source_id}</p>
                  )}
                </div>
              )}

              <button
                type="submit"
                disabled={busy || !file}
                className="rounded-xl bg-indigo-600 px-5 py-3 text-sm font-semibold text-white hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {busy ? "Ingesting document…" : "Ingest PDF"}
              </button>
            </form>
          )}
        </section>
      </div>
    </main>
  );
}
