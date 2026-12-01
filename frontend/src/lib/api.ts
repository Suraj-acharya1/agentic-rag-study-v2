import type {
  CitationItem,
  DocumentItem,
  FlashcardsResponse,
  HealthResponse,
  LLMMode,
  ProviderPreference,
  SearchTestResponse,
  StudyMode,
  TraceStep,
  UploadResponse,
} from "@/types/rag";

export const API_BASE_URL = (
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"
).replace(/\/$/, "");

export function getPdfUrl(docId: string): string {
  return `${API_BASE_URL}/pdf/${encodeURIComponent(docId)}`;
}

async function parseErrorDetail(res: Response): Promise<string> {
  try {
    const data = await res.json();
    if (data && typeof data.detail === "string") return data.detail;
  } catch {
    // ignore JSON parse failure
  }
  return `HTTP ${res.status} ${res.statusText}`.trim();
}

export async function fetchHealth(): Promise<HealthResponse> {
  const res = await fetch(`${API_BASE_URL}/health`, { cache: "no-store" });
  if (!res.ok) throw new Error(await parseErrorDetail(res));
  return res.json();
}

export async function fetchDocuments(subject?: string): Promise<DocumentItem[]> {
  const url = new URL(`${API_BASE_URL}/documents`);
  if (subject) {
    url.searchParams.set("subject", subject);
  }
  const res = await fetch(url.toString(), { cache: "no-store" });
  if (!res.ok) throw new Error(await parseErrorDetail(res));
  return res.json();
}

export async function uploadPdf(
  file: File,
  subject: string
): Promise<UploadResponse> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("subject", subject);

  const res = await fetch(`${API_BASE_URL}/upload`, {
    method: "POST",
    body: formData,
  });
  if (!res.ok) throw new Error(await parseErrorDetail(res));
  return res.json();
}

export async function deleteDocument(docId: string): Promise<void> {
  const res = await fetch(`${API_BASE_URL}/documents/${encodeURIComponent(docId)}`, {
    method: "DELETE",
  });
  if (!res.ok) throw new Error(await parseErrorDetail(res));
}

export async function renameSubject(
  oldSubject: string,
  newSubject: string
): Promise<{ status: string; old_subject: string; new_subject: string; updated_documents: number }> {
  const res = await fetch(`${API_BASE_URL}/subjects/rename`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      old_subject: oldSubject,
      new_subject: newSubject,
    }),
  });
  if (!res.ok) throw new Error(await parseErrorDetail(res));
  return res.json();
}

export async function searchTest(params: {
  query: string;
  subject?: string | null;
  doc_id?: string | null;
  top_k?: number;
}): Promise<SearchTestResponse> {
  const res = await fetch(`${API_BASE_URL}/search-test`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      query: params.query,
      subject: params.subject || null,
      doc_id: params.doc_id || null,
      top_k: params.top_k ?? 8,
    }),
  });
  if (!res.ok) throw new Error(await parseErrorDetail(res));
  return res.json();
}

export interface StreamChatParams {
  message: string;
  subject?: string | null;
  doc_id?: string | null;
  attached_doc_ids?: string[];
  mode?: LLMMode;
  provider?: ProviderPreference;
  study_mode?: StudyMode;
  strict_grounding?: boolean;
}

export interface StreamChatHandlers {
  onTrace: (trace: TraceStep) => void;
  onToken: (token: string) => void;
  onCitations: (citations: CitationItem[]) => void;
  onDone: (payload: {
    answer: string;
    model?: string | null;
    retries?: number;
    target_subject?: string | null;
  }) => void;
  onError: (detail: string) => void;
}

export async function streamChat(
  params: StreamChatParams,
  handlers: StreamChatHandlers,
  signal?: AbortSignal
): Promise<void> {
  const res = await fetch(`${API_BASE_URL}/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      message: params.message,
      subject: params.subject || null,
      doc_id: params.doc_id || null,
      attached_doc_ids: params.attached_doc_ids ?? [],
      mode: params.mode || "auto",
      provider: params.provider || "auto",
      study_mode: params.study_mode || "study",
      strict_grounding: params.strict_grounding ?? true,
    }),
    signal,
  });

  if (!res.ok) {
    throw new Error(await parseErrorDetail(res));
  }
  if (!res.body) {
    throw new Error("Streaming response body is unavailable.");
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  const processBlock = (rawBlock: string) => {
    const trimmed = rawBlock.trim();
    if (!trimmed) return;
    let eventName = "message";
    const dataLines: string[] = [];

    for (const line of trimmed.split(/\r?\n/)) {
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice(5).trim());
      }
    }

    if (dataLines.length === 0) return;
    const rawJson = dataLines.join("\n");
    const parsed = JSON.parse(rawJson);

    if (eventName === "trace") {
      handlers.onTrace(parsed as TraceStep);
    } else if (eventName === "token") {
      handlers.onToken(String(parsed.token ?? ""));
    } else if (eventName === "citations") {
      handlers.onCitations((parsed.citations ?? []) as CitationItem[]);
    } else if (eventName === "done") {
      handlers.onDone(parsed);
    } else if (eventName === "error") {
      handlers.onError(String(parsed.detail ?? "Streaming error"));
    }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split(/\r?\n\r?\n/);
    buffer = parts.pop() ?? "";
    for (const part of parts) {
      processBlock(part);
    }
  }

  if (buffer.trim()) {
    processBlock(buffer);
  }
}

export async function generateFlashcards(params: {
  subject?: string | null;
  doc_ids?: string[];
  topic?: string | null;
  count?: number;
  mode?: LLMMode;
  provider?: ProviderPreference;
}): Promise<FlashcardsResponse> {
  const res = await fetch(`${API_BASE_URL}/flashcards`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      subject: params.subject || "all",
      doc_ids: params.doc_ids ?? [],
      topic: params.topic || null,
      count: params.count ?? 10,
      mode: params.mode || "auto",
      provider: params.provider || "auto",
    }),
  });
  if (!res.ok) throw new Error(await parseErrorDetail(res));
  return res.json();
}
