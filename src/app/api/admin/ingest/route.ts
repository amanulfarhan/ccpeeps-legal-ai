import { createClient } from "@/lib/supabase/server";

// Authenticate admin requests, enforce upload limits, and forward work to FastAPI.
const MAX_PDF_BYTES = 10 * 1024 * 1024;
const MAX_REQUEST_BYTES = MAX_PDF_BYTES + 256 * 1024;
const BACKEND_TIMEOUT_MS = 15 * 60 * 1000;

class RequestBodyTooLargeError extends Error {}

async function readBoundedFormData(request: Request): Promise<FormData> {
  const contentType = request.headers.get("content-type") ?? "";
  if (!contentType.toLowerCase().startsWith("multipart/form-data;")) {
    throw new TypeError("Upload must use multipart form data.");
  }
  const reader = request.body?.getReader();
  if (!reader) throw new TypeError("Upload body is empty.");

  const chunks: Uint8Array[] = [];
  let totalBytes = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      totalBytes += value.byteLength;
      if (totalBytes > MAX_REQUEST_BYTES) {
        await reader.cancel();
        throw new RequestBodyTooLargeError();
      }
      chunks.push(value);
    }
  } finally {
    reader.releaseLock();
  }

  const bytes = new Uint8Array(totalBytes);
  let offset = 0;
  for (const chunk of chunks) {
    bytes.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return new Response(bytes, { headers: { "content-type": contentType } }).formData();
}

async function getAccessToken() {
  const supabase = await createClient();
  const { data: { user } } = await supabase.auth.getUser();
  const { data: { session } } = await supabase.auth.getSession();
  if (!user || !session?.access_token) return null;
  return { accessToken: session.access_token, userId: user.id };
}

function backendUrl() {
  return (process.env.RAG_API_URL ?? "http://127.0.0.1:8000").replace(/\/+$/, "");
}

export async function GET() {
  // FastAPI verifies the token and makes the administrator allowlist decision.
  const identity = await getAccessToken();
  if (!identity) return Response.json({ error: "Sign in required." }, { status: 401 });

  try {
    const response = await fetch(`${backendUrl()}/api/admin/ingest`, {
      headers: { Authorization: `Bearer ${identity.accessToken}` },
      cache: "no-store",
      signal: AbortSignal.timeout(10_000),
    });
    const result: unknown = await response.json().catch(() => null);
    const responseBody = result && typeof result === "object"
      ? { ...result, ...(response.status === 403 ? { authenticated_user_id: identity.userId } : {}) }
      : { error: "Could not verify admin access." };
    return Response.json(responseBody, { status: response.status });
  } catch {
    return Response.json({ error: "The ingestion service is unavailable." }, { status: 503 });
  }
}

export async function POST(request: Request) {
  // Bound and validate the upload before forwarding it to the ingestion service.
  const contentLength = Number(request.headers.get("content-length") ?? 0);
  if (Number.isFinite(contentLength) && contentLength > MAX_REQUEST_BYTES) {
    return Response.json({ error: "PDF must be 10 MB or smaller." }, { status: 413 });
  }

  const identity = await getAccessToken();
  if (!identity) return Response.json({ error: "Sign in required." }, { status: 401 });

  let incoming: FormData;
  try {
    incoming = await readBoundedFormData(request);
  } catch (error) {
    if (error instanceof RequestBodyTooLargeError) {
      return Response.json({ error: "PDF must be 10 MB or smaller." }, { status: 413 });
    }
    return Response.json({ error: "Upload must use multipart form data." }, { status: 400 });
  }

  const file = incoming.get("file");
  if (!(file instanceof File)) {
    return Response.json({ error: "Choose one PDF file to ingest." }, { status: 400 });
  }
  if (file.size > MAX_PDF_BYTES) {
    return Response.json({ error: "PDF must be 10 MB or smaller." }, { status: 413 });
  }
  if (!file.name.toLowerCase().endsWith(".pdf")) {
    return Response.json({ error: "Only PDF files can be ingested." }, { status: 400 });
  }

  const outgoing = new FormData();
  outgoing.set("file", file, file.name);
  try {
    const response = await fetch(`${backendUrl()}/api/admin/ingest`, {
      method: "POST",
      headers: { Authorization: `Bearer ${identity.accessToken}` },
      body: outgoing,
      cache: "no-store",
      signal: AbortSignal.timeout(BACKEND_TIMEOUT_MS),
    });
    const result: unknown = await response.json().catch(() => null);
    if (!result || typeof result !== "object") {
      return Response.json({ error: "The ingestion service returned an invalid response." }, { status: 502 });
    }
    return Response.json(result, { status: response.status });
  } catch (error) {
    const timedOut = error instanceof Error && error.name === "TimeoutError";
    return Response.json(
      { error: timedOut ? "Ingestion is taking too long. Check the backend logs before retrying." : "The ingestion service is unavailable." },
      { status: timedOut ? 504 : 503 },
    );
  }
}
