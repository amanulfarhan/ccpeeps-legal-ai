import { createClient } from "@/lib/supabase/server";

// List and create conversation records belonging to the signed-in user.
export async function GET() {
  const supabase = await createClient();
  const { data: { user } } = await supabase.auth.getUser();
  if (!user) return Response.json({ error: "Sign in required." }, { status: 401 });

  const { data, error } = await supabase
    .from("conversations")
    .select("id, title, created_at, updated_at")
    .eq("user_id", user.id)
    .order("updated_at", { ascending: false });
  if (error) return Response.json({ error: "Could not load conversations." }, { status: 500 });
  return Response.json({ conversations: data });
}

export async function POST() {
  const supabase = await createClient();
  const { data: { user } } = await supabase.auth.getUser();
  if (!user) return Response.json({ error: "Sign in required." }, { status: 401 });

  const { data, error } = await supabase
    .from("conversations")
    .insert({ user_id: user.id, title: "New chat" })
    .select("id, title, created_at, updated_at")
    .single();
  if (error) return Response.json({ error: "Could not create conversation." }, { status: 500 });
  return Response.json({ conversation: data }, { status: 201 });
}
