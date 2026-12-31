import { createClient } from "@/lib/supabase/server";

// Read one conversation and its messages only when it belongs to the signed-in user.
export async function GET(_request: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const supabase = await createClient();
  const { data: { user } } = await supabase.auth.getUser();
  if (!user) return Response.json({ error: "Sign in required." }, { status: 401 });

  const { data: conversation, error } = await supabase
    .from("conversations")
    .select("id, title, created_at, updated_at")
    .eq("id", id)
    .eq("user_id", user.id)
    .maybeSingle();
  if (error) return Response.json({ error: "Could not load conversation." }, { status: 500 });
  if (!conversation) return Response.json({ error: "Conversation not found." }, { status: 404 });

  const { data: messages, error: messageError } = await supabase
    .from("chat_messages")
    .select("id, role, content, sources, created_at")
    .eq("conversation_id", id)
    .eq("user_id", user.id)
    .order("created_at", { ascending: true });
  if (messageError) return Response.json({ error: "Could not load messages." }, { status: 500 });
  return Response.json({ conversation, messages });
}
