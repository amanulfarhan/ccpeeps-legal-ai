import { createClient } from "@/lib/supabase/server";

// Authenticate chat requests, enforce payload limits, call the RAG API, and save titles.
const BACKEND_TIMEOUT_MS = 180_000;
const MAX_REQUEST_BYTES = 15 * 1024 * 1024;

class RequestBodyTooLargeError extends Error {}

async function readJsonBody(request: Request): Promise<unknown> {
  const reader = request.body?.getReader();
  if (!reader) throw new SyntaxError("Request body is empty.");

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

  const bodyBytes = new Uint8Array(totalBytes);
  let offset = 0;
  for (const chunk of chunks) {
    bodyBytes.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return JSON.parse(new TextDecoder().decode(bodyBytes)) as unknown;
}

export async function POST(request: Request) {
  const contentLength = Number(request.headers.get("content-length") ?? 0);
  if (Number.isFinite(contentLength) && contentLength > MAX_REQUEST_BYTES) {
    return Response.json({ error: "Request body exceeds the 15 MB limit." }, { status: 413 });
  }

  let payload: unknown;
  try {
    payload = await readJsonBody(request);
  } catch (error) {
    if (error instanceof RequestBodyTooLargeError) {
      return Response.json({ error: "Request body exceeds the 15 MB limit." }, { status: 413 });
    }
    return Response.json({ error: "Request body must be valid JSON." }, { status: 400 });
  }

  if (!payload || typeof payload !== "object") {
    return Response.json({ error: "Request body must be an object." }, { status: 400 });
  }

  const question = "question" in payload && typeof payload.question === "string"
    ? payload.question.trim()
    : "";
  const attachments = "attachments" in payload && Array.isArray(payload.attachments)
    ? payload.attachments
    : "document" in payload && payload.document
      ? [payload.document]
      : [];
  if ("attachments" in payload && payload.attachments !== undefined && !Array.isArray(payload.attachments)) {
    return Response.json({ error: "Attachments must be sent as a list." }, { status: 400 });
  }
  if (!question && attachments.length === 0) {
    return Response.json({ error: "Enter a question or attach a supported file to continue." }, { status: 400 });
  }

  const conversationId = "conversationId" in payload && typeof payload.conversationId === "string"
    ? payload.conversationId
    : "";
  if (!conversationId) return Response.json({ error: "Choose a conversation first." }, { status: 400 });

  const supabase = await createClient();
  const { data: { user } } = await supabase.auth.getUser();
  const { data: { session } } = await supabase.auth.getSession();
  if (!user || !session?.access_token) return Response.json({ error: "Sign in required." }, { status: 401 });

  const { data: conversation } = await supabase
    .from("conversations")
    .select("id, title")
    .eq("id", conversationId)
    .eq("user_id", user.id)
    .maybeSingle();
  if (!conversation) return Response.json({ error: "Conversation not found." }, { status: 404 });

  const responseLanguage =
    "response_language" in payload &&
    (payload.response_language === "English" || payload.response_language === "Malayalam")
      ? payload.response_language
      : "English";
  const backendUrl = (process.env.RAG_API_URL ?? "http://127.0.0.1:8000").replace(/\/+$/, "");

  try {
    const backendResponse = await fetch(`${backendUrl}/api/ask`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${session.access_token}`,
      },
      body: JSON.stringify({
        ...(question ? { question } : {}),
        response_language: responseLanguage,
        conversation_id: conversationId,
        ...(attachments.length ? { attachments } : {}),
      }),
      cache: "no-store",
      signal: AbortSignal.timeout(BACKEND_TIMEOUT_MS),
    });

    const result: unknown = await backendResponse.json().catch(() => null);
    if (!backendResponse.ok) {
      const detail =
        result && typeof result === "object" && "detail" in result && typeof result.detail === "string"
          ? result.detail
          : "The legal assistant could not process this question.";
      return Response.json({ error: detail }, { status: backendResponse.status });
    }

    const answer = result && typeof result === "object" && "answer" in result && typeof result.answer === "string"
      ? result.answer
      : null;
    const sources = result && typeof result === "object" && "sources" in result && Array.isArray(result.sources)
      ? result.sources
      : [];
    if (!answer) return Response.json({ error: "The RAG backend returned an invalid answer." }, { status: 502 });

    const title = conversation.title === "New chat"
      ? (question || "Document analysis").replace(/\s+/g, " ").slice(0, 60)
      : conversation.title;
    await supabase.from("conversations").update({ title })
      .eq("id", conversationId).eq("user_id", user.id);

    return Response.json({ answer, sources });
  } catch (error) {
    const timedOut = error instanceof Error && error.name === "TimeoutError";
    return Response.json(
      {
        error: timedOut
          ? "The request took too long. Please try again."
          : "The RAG backend is unavailable. Start the Python backend and try again.",
      },
      { status: timedOut ? 504 : 503 },
    );
  }
}
