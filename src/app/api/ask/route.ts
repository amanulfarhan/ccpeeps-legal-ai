import { createClient } from "@/lib/supabase/server";

const BACKEND_TIMEOUT_MS = 180_000;

export async function POST(request: Request) {
  let payload: unknown;
  try {
    payload = await request.json();
  } catch {
    return Response.json({ error: "Request body must be valid JSON." }, { status: 400 });
  }

  if (
    !payload ||
    typeof payload !== "object" ||
    !("question" in payload) ||
    typeof payload.question !== "string" ||
    !payload.question.trim()
  ) {
    return Response.json({ error: "Enter a question to continue." }, { status: 400 });
  }

  const conversationId = "conversationId" in payload && typeof payload.conversationId === "string"
    ? payload.conversationId
    : "";
  if (!conversationId) return Response.json({ error: "Choose a conversation first." }, { status: 400 });

  const supabase = await createClient();
  const { data: { user } } = await supabase.auth.getUser();
  if (!user) return Response.json({ error: "Sign in required." }, { status: 401 });

  const { data: conversation } = await supabase
    .from("conversations")
    .select("id, title")
    .eq("id", conversationId)
    .eq("user_id", user.id)
    .maybeSingle();
  if (!conversation) return Response.json({ error: "Conversation not found." }, { status: 404 });

  const { data: history, error: historyError } = await supabase
    .from("chat_messages")
    .select("role, content")
    .eq("conversation_id", conversationId)
    .eq("user_id", user.id)
    .order("created_at", { ascending: true });
  if (historyError) return Response.json({ error: "Could not load conversation history." }, { status: 500 });

  const responseLanguage =
    "response_language" in payload &&
    (payload.response_language === "English" || payload.response_language === "Malayalam")
      ? payload.response_language
      : "English";
  const backendUrl = (process.env.RAG_API_URL ?? "http://127.0.0.1:8000").replace(/\/+$/, "");

  try {
    const backendResponse = await fetch(`${backendUrl}/api/ask`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        question: payload.question.trim(),
        response_language: responseLanguage,
        history: (history ?? []).slice(-40),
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

    const { error: userInsertError } = await supabase.from("chat_messages").insert({
      conversation_id: conversationId, user_id: user.id, role: "user", content: payload.question.trim(),
    });
    if (userInsertError) return Response.json({ error: "The answer was generated but could not be saved." }, { status: 500 });
    const { error: assistantInsertError } = await supabase.from("chat_messages").insert({
      conversation_id: conversationId, user_id: user.id, role: "assistant", content: answer, sources,
    });
    if (assistantInsertError) return Response.json({ error: "The answer was generated but could not be saved." }, { status: 500 });

    const title = conversation.title === "New chat"
      ? payload.question.trim().replace(/\s+/g, " ").slice(0, 60)
      : conversation.title;
    await supabase.from("conversations").update({ title, updated_at: new Date().toISOString() })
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
