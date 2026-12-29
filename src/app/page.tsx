
"use client";

import { useEffect, useRef, useState, type ClipboardEvent, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import Image from "next/image";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { createClient } from "@/lib/supabase/client";
import Link from "next/link";

// The chat screen owns conversation state, document attachments, and legal source display.
type LegalSource = {
  title?: string | null;
  section_number?: string | null;
  section_title?: string | null;
  page_number?: number | null;
  end_page?: number | null;
  citation?: string | null;
  source_url?: string | null;
  content?: string | null;
};

type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  sources?: LegalSource[];
};

type Conversation = { id: string; title: string; updated_at: string };

const MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024;
const MAX_ATTACHMENTS = 5;
const SUPPORTED_MIME_TYPES = new Set([
  "application/pdf",
  "image/jpeg", "image/png", "image/webp", "image/gif",
  "audio/mpeg", "audio/wav", "audio/x-wav", "audio/ogg", "audio/flac",
  "audio/aac", "audio/mp4", "audio/webm",
  "video/mp4", "video/webm", "video/quicktime",
  "text/plain", "text/markdown", "text/csv", "application/json",
]);
const MIME_BY_EXTENSION: Record<string, string> = {
  pdf: "application/pdf",
  jpg: "image/jpeg", jpeg: "image/jpeg", png: "image/png", webp: "image/webp", gif: "image/gif",
  mp3: "audio/mpeg", wav: "audio/wav", m4a: "audio/mp4", ogg: "audio/ogg", flac: "audio/flac", aac: "audio/aac",
  mp4: "video/mp4", mov: "video/quicktime", webm: "video/webm",
  txt: "text/plain", md: "text/markdown", csv: "text/csv", json: "application/json",
};

function attachmentMimeType(file: File): string | null {
  const providedType = file.type.trim().toLowerCase();
  if (SUPPORTED_MIME_TYPES.has(providedType)) return providedType;
  const extension = file.name.split(".").pop()?.toLowerCase() ?? "";
  return MIME_BY_EXTENSION[extension] ?? null;
}

function attachmentIcon(file: File): string {
  const type = attachmentMimeType(file) ?? "";
  if (type === "application/pdf") return "📄";
  if (type.startsWith("image/")) return "🖼️";
  if (type.startsWith("audio/")) return "🎧";
  if (type.startsWith("video/")) return "🎬";
  return "📎";
}

function AttachmentThumbnail({ file }: { file: File }) {
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);

  useEffect(() => {
    if (!attachmentMimeType(file)?.startsWith("image/")) return;
    const url = URL.createObjectURL(file);
    setPreviewUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);

  return previewUrl ? (
    <Image src={previewUrl} alt="Attached image preview" width={36} height={36} unoptimized className="h-9 w-9 rounded-md object-cover" />
  ) : (
    <span aria-hidden="true" className="text-base">{attachmentIcon(file)}</span>
  );
}

function readFileAsBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error("Could not read the selected file."));
    reader.onload = () => {
      const result = reader.result;
      if (typeof result !== "string") {
        reject(new Error("Could not read the selected file."));
        return;
      }
      const comma = result.indexOf(",");
      if (comma < 0) {
        reject(new Error("Could not encode the selected file."));
        return;
      }
      resolve(result.slice(comma + 1));
    };
    reader.readAsDataURL(file);
  });
}

type MarkdownNode = {
  type: string;
  value?: unknown;
  url?: string;
  children?: MarkdownNode[];
};

// Convert answer citation labels into links to the matching source cards.
function sourceCitationPlugin(sourceIds: Set<string>, messageId: string) {
  return () => (tree: MarkdownNode) => {
    const visit = (node: MarkdownNode) => {
      if (["code", "inlineCode", "link", "linkReference"].includes(node.type) || !node.children) return;

      const nextChildren: MarkdownNode[] = [];
      for (const child of node.children) {
        if (child.type !== "text" || typeof child.value !== "string") {
          visit(child);
          nextChildren.push(child);
          continue;
        }

        const citationPattern = /\[((?:S\d+)(?:\s*,\s*S\d+)*)\]/g;
        let cursor = 0;
        let replaced = false;
        let match: RegExpExecArray | null;
        while ((match = citationPattern.exec(child.value)) !== null) {
          replaced = true;
          if (match.index > cursor) {
            nextChildren.push({ type: "text", value: child.value.slice(cursor, match.index) });
          }

          const ids = match[1].match(/S\d+/g) ?? [];
          ids.forEach((id, index) => {
            if (index > 0) nextChildren.push({ type: "text", value: ", " });
            if (sourceIds.has(id)) {
              nextChildren.push({
                type: "link",
                url: `#${messageId}-source-${id}`,
                children: [{ type: "text", value: `[${id}]` }],
              });
            } else {
              nextChildren.push({
                type: "inlineCode",
                value: `[${id}] (source unavailable)`,
              });
            }
          });
          cursor = match.index + match[0].length;
        }

        if (!replaced) {
          nextChildren.push(child);
          continue;
        }
        if (cursor < child.value.length) {
          nextChildren.push({ type: "text", value: child.value.slice(cursor) });
        }
      }

      node.children = nextChildren;
    };

    visit(tree);
  };
}

const markdownComponents: Components = {
  h1: ({ children }) => <h1 className="mb-4 mt-7 text-2xl font-bold tracking-tight text-slate-900 first:mt-0">{children}</h1>,
  h2: ({ children }) => <h2 className="mb-3 mt-7 text-xl font-bold tracking-tight text-slate-900 first:mt-0">{children}</h2>,
  h3: ({ children }) => <h3 className="mb-2 mt-5 text-lg font-semibold text-slate-900 first:mt-0">{children}</h3>,
  p: ({ children }) => <p className="my-3 leading-7 text-slate-700 first:mt-0 last:mb-0">{children}</p>,
  ul: ({ children }) => <ul className="my-3 list-disc space-y-1 pl-6 marker:text-indigo-500">{children}</ul>,
  ol: ({ children }) => <ol className="my-3 list-decimal space-y-1 pl-6 marker:font-semibold marker:text-indigo-600">{children}</ol>,
  li: ({ children }) => <li className="pl-1 leading-7">{children}</li>,
  blockquote: ({ children }) => <blockquote className="my-4 border-l-4 border-indigo-200 pl-4 italic text-slate-600">{children}</blockquote>,
  code: ({ children, className }) => (
    <code className={className ? "font-mono text-[0.9em]" : "rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[0.9em] text-indigo-800"}>
      {children}
    </code>
  ),
  pre: ({ children }) => <pre className="my-4 overflow-x-auto rounded-xl bg-slate-900 p-4 text-sm leading-6 text-slate-100">{children}</pre>,
  table: ({ children }) => <div className="my-4 overflow-x-auto"><table className="w-full border-collapse text-left text-sm">{children}</table></div>,
  th: ({ children }) => <th className="border border-slate-200 bg-slate-50 px-3 py-2 font-semibold text-slate-800">{children}</th>,
  td: ({ children }) => <td className="border border-slate-200 px-3 py-2 align-top text-slate-700">{children}</td>,
  a: ({ children, href }) => <a href={href} target={href?.startsWith("http") ? "_blank" : undefined} rel={href?.startsWith("http") ? "noreferrer" : undefined} className="text-indigo-700 underline decoration-indigo-300 underline-offset-2 hover:text-indigo-900">{children}</a>,
  hr: () => <hr className="my-6 border-slate-200" />,
};

const suggestions = [
  {
    icon: "⚖️",
    title: "Understand a legal provision",
    description: "Explain a section of Indian law in simple terms.",
    prompt: "Explain a provision of Indian law in simple language.",
  },
  {
    icon: "📚",
    title: "Compare old and new laws",
    description: "Explore IPC to BNS and CrPC to BNSS changes.",
    prompt: "Help me compare an IPC provision with its BNS equivalent.",
  },
  {
    icon: "📄",
    title: "Simplify a legal document",
    description: "Understand complex legal language more easily.",
    prompt: "How can I simplify a legal document?",
  },
];

const initialMessages: ChatMessage[] = [
  {
    id: "welcome",
    role: "assistant",
    content:
      "Hello! I'm your Indian Legal AI assistant. I can help you explore legal concepts, understand statutory provisions, and make complex legal language easier to understand.",
  },
];

export default function Home() {
  // Session, conversation, composer, navigation, and source-panel state for the chat page.
  const [supabase] = useState(createClient);
  
  const router = useRouter();
  const [question, setQuestion] = useState("");
  const [messages, setMessages] = useState(initialMessages);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeConversationId, setActiveConversationId] = useState<string | null>(null);
  const [displayName, setDisplayName] = useState("");
  const [isAdmin, setIsAdmin] = useState(false);
  const [language, setLanguage] = useState("English");
  const [activeNav, setActiveNav] = useState("Legal Assistant");
  const [conversionOpen, setConversionOpen] = useState(false);
  const [conversionDirection, setConversionDirection] = useState<"ipc_to_bns" | "bns_to_ipc">("ipc_to_bns");
  const [conversionSection, setConversionSection] = useState("");
  const [conversionError, setConversionError] = useState("");
  const [showSources, setShowSources] = useState(true);
  const [isSending, setIsSending] = useState(false);
  const [selectedAttachments, setSelectedAttachments] = useState<File[]>([]);
  const [attachmentError, setAttachmentError] = useState("");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [expandedSources, setExpandedSources] = useState<Set<string>>(() => new Set());
  const [selectedSource, setSelectedSource] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const sendLock = useRef(false);

  // Conversation API helpers keep the sidebar history in sync with saved chats.
  async function refreshConversations() {
    const response = await fetch("/api/conversations", { cache: "no-store" });
    if (!response.ok) return;
    const result = await response.json();
    if (Array.isArray(result.conversations)) setConversations(result.conversations);
  }

  useEffect(() => {
    let cancelled = false;
    async function loadUserChats() {
      const { data: { user } } = await supabase.auth.getUser();
      if (cancelled) return;
      const metadata = user?.user_metadata ?? {};
      const profileName = [metadata.username, metadata.full_name, metadata.name]
        .find((value): value is string => typeof value === "string" && value.trim().length > 0);
      setDisplayName(profileName ?? user?.email?.split("@")[0] ?? "");
      void fetch("/api/admin/ingest", { cache: "no-store" })
        .then((adminResponse) => {
          if (!cancelled) setIsAdmin(adminResponse.ok);
        })
        .catch(() => {
          if (!cancelled) setIsAdmin(false);
        });
      const response = await fetch("/api/conversations", { cache: "no-store" });
      if (!response.ok || cancelled) return;
      const result = await response.json();
      const rows: Conversation[] = Array.isArray(result.conversations) ? result.conversations : [];
      setConversations(rows);
      if (rows.length) {
        const chatResponse = await fetch(`/api/conversations/${rows[0].id}`, { cache: "no-store" });
        const chat = await chatResponse.json();
        if (!cancelled && chatResponse.ok) {
          setActiveConversationId(rows[0].id);
          setMessages(chat.messages ?? []);
        }
      }
    }
    void loadUserChats();
    return () => { cancelled = true; };
  }, [supabase]);

  // Chat actions load history, open source cards, and submit questions or PDFs.
  function startNewChat() {
    setMessages(initialMessages);
    setActiveConversationId(null);
    setQuestion("");
    setSelectedAttachments([]);
    setAttachmentError("");
    setActiveNav("Legal Assistant");
    setExpandedSources(new Set());
    setSelectedSource(null);
    setSidebarOpen(false);
  }

  async function openConversation(id: string) {
    const response = await fetch(`/api/conversations/${id}`, { cache: "no-store" });
    const result = await response.json();
    if (!response.ok) return;
    setActiveConversationId(id);
    setMessages(result.messages ?? []);
    setQuestion("");
    setSelectedAttachments([]);
    setAttachmentError("");
    setExpandedSources(new Set());
    setSelectedSource(null);
    setSidebarOpen(false);
  }

  function openSource(domId: string) {
    setExpandedSources((previous) => new Set(previous).add(domId));
    setSelectedSource(domId);
    window.setTimeout(() => {
      document.getElementById(domId)?.scrollIntoView({ behavior: "smooth", block: "center" });
    }, 0);
  }

  async function sendQuestion(value = question, includeSelectedAttachments = true) {
    const trimmed = value.trim();
    const attachments = includeSelectedAttachments ? selectedAttachments : [];
    if ((!trimmed && attachments.length === 0) || isSending || sendLock.current) return;
    sendLock.current = true;

    const userMessageId = `${Date.now()}-user`;
    const answerMessageId = `${Date.now()}-assistant`;

    setMessages((previous) => [
      ...previous,
      {
        id: userMessageId,
        role: "user",
        content: attachments.length
          ? `${trimmed ? `${trimmed}\n\n` : ""}${attachments.map((file) => `${attachmentIcon(file)} ${file.name}`).join("\n")}`
          : trimmed,
      },
      {
        id: answerMessageId,
        role: "assistant",
        content: "Searching the legal sources...",
      },
    ]);

    setQuestion("");
    setActiveNav("Legal Assistant");
    setIsSending(true);

    try {
      let conversationId = activeConversationId;
      if (!conversationId) {
        const created = await fetch("/api/conversations", { method: "POST" });
        const createdResult = await created.json();
        if (!created.ok || !createdResult.conversation?.id) {
          throw new Error(createdResult.error || "Could not start a new chat.");
        }
        conversationId = createdResult.conversation.id;
        setActiveConversationId(conversationId);
        setConversations((previous) => [createdResult.conversation, ...previous]);
      }
      const encodedAttachments = await Promise.all(attachments.map(async (file) => {
        const mimeType = attachmentMimeType(file);
        if (!mimeType) throw new Error(`${file.name} is not a supported file type.`);
        return {
          filename: file.name,
          mime_type: mimeType,
          data_base64: await readFileAsBase64(file),
        };
      }));
      const response = await fetch("/api/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...(trimmed ? { question: trimmed } : {}),
          response_language: language,
          conversationId,
          ...(encodedAttachments.length ? { attachments: encodedAttachments } : {}),
        }),
      });
      const result = await response.json();
      if (!response.ok) {
        throw new Error(result.error || "The legal assistant could not process this question.");
      }
      if (typeof result.answer !== "string") {
        throw new Error("The RAG backend returned an invalid answer.");
      }

      setMessages((previous) =>
        previous.map((message) =>
          message.id === answerMessageId
            ? { ...message, content: result.answer, sources: Array.isArray(result.sources) ? result.sources : [] }
            : message,
        ),
      );
      await refreshConversations();
      if (attachments.length) setSelectedAttachments([]);
      setAttachmentError("");
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : "Something went wrong. Please try again.";
      setMessages((previous) =>
        previous.map((message) =>
          message.id === answerMessageId
            ? { ...message, content: `I couldn't get an answer: ${errorMessage}` }
            : message,
        ),
      );
    } finally {
      sendLock.current = false;
      setIsSending(false);
    }
  }

  // IPC/BNS conversion requests use the same authenticated legal Q&A flow.
  function submitConversion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const section = conversionSection.trim();
    if (!/^\d{1,3}[A-Za-z]{0,2}(?:\(\d+\))?(?:\([A-Za-z]\))?$/.test(section)) {
      setConversionError("Enter a section like 302, 304A, or 302(1).");
      return;
    }

    const prompt = conversionDirection === "ipc_to_bns"
      ? `Convert IPC section ${section} to its BNS counterpart.`
      : `Convert BNS section ${section} to its IPC counterpart.`;
    setConversionError("");
    setConversionOpen(false);
    void sendQuestion(prompt, false);
  }

  function addAttachments(incoming: File[]) {
    let next = [...selectedAttachments];
    let error = "";

    for (const file of incoming) {
      const mimeType = attachmentMimeType(file);
      if (!mimeType) {
        error = `${file.name} is not a supported file type.`;
        continue;
      }
      if (file.size === 0) {
        error = `${file.name} is empty.`;
        continue;
      }
      if (file.size > MAX_ATTACHMENT_BYTES) {
        error = `${file.name} is larger than 10 MB.`;
        continue;
      }
      if (next.length >= MAX_ATTACHMENTS) {
        error = `You can attach up to ${MAX_ATTACHMENTS} files.`;
        break;
      }
      if (next.reduce((total, item) => total + item.size, 0) + file.size > MAX_ATTACHMENT_BYTES) {
        error = "Attachments must total 10 MB or less.";
        break;
      }
      next = [...next, file];
    }

    setSelectedAttachments(next);
    setAttachmentError(error);
  }

  function pasteImage(event: ClipboardEvent<HTMLTextAreaElement>) {
    const imageFiles = Array.from(event.clipboardData.items)
      .filter((item) => item.type.startsWith("image/"))
      .map((item, index) => {
        const file = item.getAsFile();
        if (!file) return null;
        const extension = file.type === "image/jpeg" ? "jpg" : file.type.split("/")[1] || "png";
        return new File([file], `pasted-image-${Date.now()}-${index + 1}.${extension}`, { type: file.type });
      })
      .filter((file): file is File => file !== null);

    if (!imageFiles.length) return;
    event.preventDefault();
    addAttachments(imageFiles);
  }

  function renderComposer(compact: boolean) {
    return (
      <form
        onSubmit={(event) => {
          event.preventDefault();
          void sendQuestion();
        }}
        className={`${compact ? "mt-6" : "mt-9"} rounded-2xl border border-slate-200 bg-white p-3 shadow-lg shadow-slate-200/40 transition focus-within:border-indigo-300 focus-within:ring-4 focus-within:ring-indigo-50`}
      >
        <textarea
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          onPaste={pasteImage}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey) {
              event.preventDefault();
              void sendQuestion();
            }
          }}
          placeholder={compact ? "Ask another question..." : "Ask a question about Indian law..."}
          rows={compact ? 2 : 3}
          className="w-full resize-none border-0 bg-transparent px-3 py-2 text-sm leading-6 outline-none placeholder:text-slate-400"
        />
        <input
          ref={fileInputRef}
          type="file"
          accept=".pdf,application/pdf,image/jpeg,image/png,image/webp,image/gif,audio/mpeg,audio/wav,audio/ogg,audio/flac,audio/aac,audio/mp4,audio/webm,video/mp4,video/webm,video/quicktime,.txt,.md,.csv,.json"
          multiple
          className="hidden"
          onChange={(event) => {
            addAttachments(Array.from(event.currentTarget.files ?? []));
            event.currentTarget.value = "";
          }}
        />
        {selectedAttachments.length > 0 && (
          <div className="mx-2 mb-2 flex flex-wrap gap-2">
            {selectedAttachments.map((file, index) => (
              <div key={`${file.name}-${file.size}-${index}`} className="flex max-w-full items-center gap-2 rounded-lg border border-indigo-100 bg-indigo-50 px-2 py-1.5 text-xs text-indigo-950">
                <AttachmentThumbnail file={file} />
                <span className="max-w-48 truncate">{file.name}</span>
                <button
                  type="button"
                  aria-label={`Remove ${file.name}`}
                  disabled={isSending}
                  onClick={() => setSelectedAttachments((previous) => previous.filter((_, itemIndex) => itemIndex !== index))}
                  className="ml-1 shrink-0 font-semibold text-indigo-700 hover:text-indigo-900 disabled:opacity-50"
                >
                  ×
                </button>
              </div>
            ))}
          </div>
        )}
        {(attachmentError || (selectedAttachments.length > 0 && !isSending)) && (
          <p role={attachmentError ? "alert" : undefined} className={`px-3 pb-2 text-xs ${attachmentError ? "text-red-600" : "text-slate-500"}`}>
            {attachmentError || "Files attached · 10 MB total maximum"}
          </p>
        )}
        <div className="flex items-center justify-between border-t border-slate-100 pt-3">
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={isSending}
              onClick={() => fileInputRef.current?.click()}
              aria-label="Attach a file"
              title="Attach a file"
              className="flex h-10 w-10 items-center justify-center rounded-full border border-slate-200 text-2xl font-light text-slate-600 hover:bg-slate-50 disabled:opacity-50"
            >
              +
            </button>
            {!compact && <p className="hidden px-2 text-[11px] text-slate-400 sm:block">PDF, images, audio, video, or text · Paste an image · Enter to send</p>}
          </div>
          <button
            type="submit"
            disabled={(!question.trim() && selectedAttachments.length === 0) || isSending}
            className="rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-40"
          >
            {isSending ? "Uploading…" : compact ? "Send ↑" : "Ask ↑"}
          </button>
        </div>
      </form>
    );
  }

  return (
    <main className="h-screen overflow-hidden bg-[#f7f8fc] text-slate-800">
      {/* Sidebar */}
      {sidebarOpen && <button aria-label="Close navigation" onClick={() => setSidebarOpen(false)} className="fixed inset-0 z-20 bg-slate-900/30 md:hidden" />}
      <aside className={`fixed inset-y-0 left-0 z-30 flex h-screen w-[260px] flex-col overflow-y-auto border-r border-slate-200 bg-white p-5 transition-transform md:translate-x-0 ${sidebarOpen ? "translate-x-0" : "-translate-x-full"}`}>
        <div className="mb-9 flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-indigo-600 text-xl text-white shadow-lg shadow-indigo-200">
            ⚖
          </div>
          <div>
            <h1 className="text-lg font-bold tracking-tight">
              CCpeeps
            </h1>
            <p className="text-xs text-slate-500">
              Indian Legal AI
            </p>
          </div>
        </div>

        <button
          onClick={startNewChat}
          className="flex items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 py-3 text-sm font-semibold text-white shadow-md shadow-indigo-100 transition hover:bg-indigo-700"
        >
          <span className="text-lg">＋</span>
          New conversation
        </button>
        {isAdmin && (
          <Link
            href="/admin/ingest"
            className="mt-3 flex items-center justify-center rounded-xl border border-indigo-200 bg-indigo-50 px-4 py-3 text-sm font-semibold text-indigo-700 transition hover:bg-indigo-100"
          >
            Admin · Ingest documents
          </Link>
        )}
<div className="mt-9">
          <div className="mb-3 flex items-center justify-between">
            <p className="text-[11px] font-bold uppercase tracking-[0.16em] text-slate-400">
              Recent chats
            </p>
            <span className="text-xs text-slate-400">{conversations.length}</span>
          </div>
          <div className="max-h-[34vh] space-y-1 overflow-y-auto">
            {conversations.length === 0 ? <p className="rounded-lg px-3 py-2 text-sm text-slate-400">Your conversations will appear here.</p> : conversations.map((conversation) => (
              <button key={conversation.id} onClick={() => void openConversation(conversation.id)} title={conversation.title} className={`w-full truncate rounded-lg px-3 py-2 text-left text-sm transition ${activeConversationId === conversation.id ? "bg-indigo-50 font-medium text-indigo-700" : "text-slate-600 hover:bg-slate-50"}`}>
                {conversation.title}
              </button>
            ))}
          </div>
        </div>

        <div className="mt-auto rounded-2xl border border-indigo-100 bg-indigo-50/70 p-4">
          <div className="mb-2 flex items-center gap-2">
            <span>🛡️</span>
            <p className="text-sm font-semibold text-slate-800">
              Legal information
            </p>
          </div>
          <p className="text-xs leading-5 text-slate-600">
            Verify legal provisions and consult a qualified
            lawyer for advice on your specific situation.
          </p>
        </div>

        <div className="mt-5 flex items-center gap-3 border-t border-slate-100 pt-5">
          <div className="flex h-10 w-10 items-center justify-center rounded-full bg-slate-100 font-bold text-slate-600">
            U
          </div>
          <div>
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-semibold">{displayName || "Signed in"}</p>
              <button onClick={async () => { await supabase.auth.signOut(); router.push("/login"); }} className="cursor-pointer text-xs text-slate-500 hover:text-indigo-700">Sign out</button>
            </div>
          </div>
        </div>
      </aside>

      {/* Main application */}
      <section className="flex h-screen min-h-0 min-w-0 flex-col overflow-hidden md:ml-[260px]">
        {/* Header */}
        <header className="sticky top-0 z-10 flex items-center justify-between border-b border-slate-200/80 bg-white/90 px-4 py-4 backdrop-blur-xl sm:px-8">
          <div className="flex items-center gap-3">
            <button aria-label="Open navigation" onClick={() => setSidebarOpen(true)} className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-600 text-sm text-white md:hidden">☰</button>
            <div className="hidden h-10 w-10 items-center justify-center rounded-xl bg-indigo-600 text-lg text-white md:hidden">
              ⚖
            </div>
            <div>
              <h2 className="text-sm font-bold sm:text-base">
                {activeNav}
              </h2>
              <p className="mt-0.5 text-xs text-slate-500">
                Indian law, made easier to understand
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2 sm:gap-4">
            <button
              type="button"
              onClick={() => {
                setConversionError("");
                setConversionOpen(true);
              }}
              disabled={isSending}
              className="rounded-xl border border-indigo-200 bg-indigo-50 px-3 py-2 text-xs font-semibold text-indigo-700 transition hover:bg-indigo-100 disabled:opacity-50 sm:text-sm"
            >
              Convert IPC ↔ BNS
            </button>
            <label className="hidden text-xs text-slate-500 sm:block">
              Response language
            </label>
            <select
              value={language}
              onChange={(event) => setLanguage(event.target.value)}
              className="max-w-[130px] rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-medium outline-none focus:border-indigo-400 sm:text-sm"
            >
              <option>English</option>
              <option>Malayalam</option>
            </select>
          </div>
        </header>

        {/* Conversation */}
        <div className="mx-auto flex min-h-0 w-full max-w-5xl flex-1 flex-col overflow-hidden px-4 py-8 sm:px-8 sm:py-12">
          {messages.length === initialMessages.length ? (
            <div className="my-auto">
              <div className="mx-auto max-w-3xl">
                <div className="mb-6 inline-flex items-center gap-2 rounded-full border border-indigo-100 bg-white px-3 py-2 text-xs font-medium text-indigo-700 shadow-sm">
                  <span className="h-2 w-2 rounded-full bg-emerald-500" />
                  Your legal research workspace
                </div>

                <h1 className="max-w-2xl text-4xl font-bold leading-tight tracking-tight text-slate-900 sm:text-5xl">
                  Understand the law.
                  <span className="block text-indigo-600">
                    Find clarity.
                  </span>
                </h1>

                <p className="mt-5 max-w-2xl text-sm leading-7 text-slate-500 sm:text-base">
                  Explore Indian legal concepts, understand
                  statutory provisions, and simplify legal
                  documents through one conversational interface.
                </p>

                {/* Question and attachment composer */}
                {renderComposer(false)}

                {/* Suggestions */}
                <div className="mt-10">
                  <p className="mb-4 text-xs font-semibold uppercase tracking-widest text-slate-400">
                    Explore what you can do
                  </p>
                  <div className="grid gap-3 sm:grid-cols-3">
                    {suggestions.map((item) => (
                      <button
                        key={item.title}
                        onClick={() => {
                          setQuestion(item.prompt);
                        }}
                        className="group rounded-2xl border border-slate-200 bg-white p-4 text-left transition hover:-translate-y-0.5 hover:border-indigo-200 hover:shadow-lg hover:shadow-indigo-100/50"
                      >
                        <span className="mb-4 flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-50 text-xl transition group-hover:bg-indigo-100">
                          {item.icon}
                        </span>
                        <span className="block text-sm font-semibold text-slate-800">
                          {item.title}
                        </span>
                        <span className="mt-2 block text-xs leading-5 text-slate-500">
                          {item.description}
                        </span>
                      </button>
                    ))}
                  </div>
                </div>

                <p className="mt-8 text-center text-xs leading-5 text-slate-400">
                  Educational information only. Always verify
                  important legal information against authoritative
                  sources.
                </p>
              </div>
            </div>
          ) : (
            <div className="flex min-h-0 flex-1 flex-col">
              <div className="mb-6 flex items-center justify-between">
                <p className="text-xs text-slate-500">
                  Conversation
                </p>
                <button
                  onClick={() => setShowSources(!showSources)}
                  className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs text-slate-600 hover:bg-slate-50"
                >
                  {showSources ? "Hide source panel" : "Show source panel"}
                </button>
              </div>

              <div className="min-h-0 flex-1 space-y-6 overflow-y-auto pb-4">
                {messages.map((message) => (
                  <div
                    key={message.id}
                    className={`flex gap-3 sm:gap-4 ${
                      message.role === "user"
                        ? "flex-row-reverse"
                        : ""
                    }`}
                  >
                    <div
                      className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-xl text-sm ${
                        message.role === "assistant"
                          ? "bg-indigo-600 text-white"
                          : "bg-slate-200 font-semibold text-slate-700"
                      }`}
                    >
                      {message.role === "assistant" ? "⚖" : "U"}
                    </div>

                    <div className={message.role === "assistant" ? "w-full max-w-3xl min-w-0" : "max-w-[85%] sm:max-w-[75%]"}>
                      <div
                          className={`rounded-2xl px-5 py-5 text-[15px] leading-7 sm:px-6 ${
                          message.role === "assistant"
                            ? "border border-slate-200 bg-white text-slate-700"
                            : "bg-indigo-600 text-white"
                        }`}
                      >
                        {message.role === "assistant" ? (
                          <ReactMarkdown
                            remarkPlugins={[
                              remarkGfm,
                              sourceCitationPlugin(
                                new Set((message.sources ?? []).map((_, index) => `S${index + 1}`)),
                                message.id,
                              ),
                            ]}
                            components={{
                              ...markdownComponents,
                              a: ({ children, href }) => {
                                const prefix = `#${message.id}-source-`;
                                if (href?.startsWith(prefix)) {
                                  const domId = href.slice(1);
                                  const sourceId = domId.slice(prefix.length);
                                  return (
                                    <a
                                      href={href}
                                      onClick={(event) => {
                                        event.preventDefault();
                                        if ((message.sources ?? []).some((_, index) => `S${index + 1}` === sourceId)) openSource(domId);
                                      }}
                                      className="mx-0.5 inline-flex items-center rounded-md bg-indigo-50 px-1.5 py-0.5 align-baseline text-xs font-semibold text-indigo-700 no-underline ring-1 ring-inset ring-indigo-200 hover:bg-indigo-100 focus:outline-none focus:ring-2 focus:ring-indigo-500"
                                    >
                                      {children}
                                    </a>
                                  );
                                }
                                return (
                                  <a
                                    href={href}
                                    target={href?.startsWith("http") ? "_blank" : undefined}
                                    rel={href?.startsWith("http") ? "noreferrer" : undefined}
                                    className="text-indigo-700 underline decoration-indigo-300 underline-offset-2 hover:text-indigo-900"
                                  >
                                    {children}
                                  </a>
                                );
                              },
                            }}
                          >
                            {message.content}
                          </ReactMarkdown>
                        ) : (
                          message.content
                        )}
                      </div>
                      {message.role === "assistant" && showSources && message.sources && message.sources.length > 0 && (
                        <div className="mt-3 rounded-xl border border-slate-200 bg-white p-3">
                          <p className="mb-2 text-xs font-semibold text-slate-700">Retrieved legal sources</p>
                          <ul className="space-y-2">
                            {message.sources.map((source, sourceIndex) => (
                              <li
                                key={`${message.id}-source-${sourceIndex}`}
                                id={`${message.id}-source-S${sourceIndex + 1}`}
                                className={`rounded-lg border p-3 text-xs leading-5 transition ${selectedSource === `${message.id}-source-S${sourceIndex + 1}` ? "border-indigo-300 bg-indigo-50 ring-2 ring-indigo-100" : "border-slate-200 bg-white"}`}
                              >
                                <span className="font-semibold">[S{sourceIndex + 1}] </span>
                                {source.source_url ? (
                                  <a href={source.source_url} target="_blank" rel="noreferrer" className="font-medium text-indigo-700 hover:underline">
                                    {source.title || "Legal document"}
                                  </a>
                                ) : (
                                  <span className="font-medium">{source.title || "Legal document"}</span>
                                )}
                                <span>{` · Section ${source.section_number || "?"}${source.section_title ? `, ${source.section_title}` : ""} · Pages ${source.page_number ?? "?"}-${source.end_page ?? "?"}${source.citation ? ` · ${source.citation}` : ""}`}</span>
                                {source.content && (
                                  <>
                                    <p className="mt-2 line-clamp-2 text-slate-500">{source.content}</p>
                                    <details
                                      open={expandedSources.has(`${message.id}-source-S${sourceIndex + 1}`)}
                                      onToggle={(event) => {
                                        const domId = `${message.id}-source-S${sourceIndex + 1}`;
                                        const isOpen = event.currentTarget.open;
                                        setExpandedSources((previous) => {
                                          if (previous.has(domId) === isOpen) return previous;
                                          const next = new Set(previous);
                                          if (isOpen) next.add(domId);
                                          else next.delete(domId);
                                          return next;
                                        });
                                      }}
                                      className="mt-2 border-t border-slate-100 pt-2"
                                    >
                                      <summary className="cursor-pointer font-medium text-indigo-700 hover:text-indigo-900">Show full retrieved passage</summary>
                                      <p className="max-h-80 overflow-y-auto whitespace-pre-wrap pt-2 text-slate-600">{source.content}</p>
                                    </details>
                                  </>
                                )}
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}
                    </div>
                  </div>
                ))}
              </div>

              {renderComposer(true)}
            </div>
          )}
        </div>

        {/* Footer */}
        <footer className="shrink-0 border-t border-slate-200/80 bg-white/60 px-4 py-4 text-center">
          <p className="text-[11px] leading-5 text-slate-400">
            CCpeeps Legal AI · Frontend prototype · Not legal advice
          </p>
        </footer>
      </section>

      {conversionOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4" onMouseDown={(event) => {
          if (event.target === event.currentTarget) setConversionOpen(false);
        }}>
          <form onSubmit={submitConversion} className="w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl">
            <div className="mb-5 flex items-start justify-between gap-4">
              <div>
                <h2 className="text-lg font-bold text-slate-900">IPC ↔ BNS section conversion</h2>
                <p className="mt-1 text-sm text-slate-500">Look up a section using the official correspondence tool.</p>
              </div>
              <button type="button" aria-label="Close conversion form" onClick={() => setConversionOpen(false)} className="rounded-lg px-2 py-1 text-slate-500 hover:bg-slate-100">✕</button>
            </div>

            <label className="mb-2 block text-sm font-medium text-slate-700" htmlFor="conversion-direction">Conversion direction</label>
            <select
              id="conversion-direction"
              value={conversionDirection}
              onChange={(event) => setConversionDirection(event.target.value as "ipc_to_bns" | "bns_to_ipc")}
              className="mb-4 w-full rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm outline-none focus:border-indigo-400"
            >
              <option value="ipc_to_bns">IPC to BNS</option>
              <option value="bns_to_ipc">BNS to IPC</option>
            </select>

            <label className="mb-2 block text-sm font-medium text-slate-700" htmlFor="conversion-section">Section number</label>
            <input
              id="conversion-section"
              autoFocus
              value={conversionSection}
              onChange={(event) => setConversionSection(event.target.value)}
              placeholder="e.g. 302"
              className="w-full rounded-xl border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-indigo-400"
            />
            {conversionError && <p role="alert" className="mt-2 text-sm text-red-600">{conversionError}</p>}

            <div className="mt-6 flex justify-end gap-2">
              <button type="button" onClick={() => setConversionOpen(false)} className="rounded-xl border border-slate-200 px-4 py-2.5 text-sm font-medium text-slate-600 hover:bg-slate-50">Cancel</button>
              <button type="submit" disabled={isSending || !conversionSection.trim()} className="rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-40">Convert section</button>
            </div>
          </form>
        </div>
      )}
    </main>
  );
}
