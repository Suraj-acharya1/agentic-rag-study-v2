"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  Bookmark,
  BookmarkCheck,
  BrainCircuit,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  FileText,
  FolderOpen,
  Layers,
  Loader2,
  PanelLeftOpen,
  Sparkles,
} from "lucide-react";
import { Composer } from "@/components/Composer";
import { MarkdownMessage } from "@/components/MarkdownMessage";
import type {
  ChatMessage,
  CitationItem,
  DocumentItem,
  SavedCitation,
  ToastNotification,
  TraceStep,
  UserPreferences,
} from "@/types/rag";

interface ChatWorkspaceProps {
  sidebarCollapsed: boolean;
  onExpandSidebar: () => void;
  messages: ChatMessage[];
  input: string;
  onInputChange: (next: string) => void;
  onSend: () => void;
  onStop: () => void;
  isStreaming: boolean;
  subjects: string[];
  activeSubject: string | null;
  onSelectSubject: (subject: string | null) => void;
  documents: DocumentItem[];
  preferences: UserPreferences;
  onUpdatePreferences: (patch: Partial<UserPreferences>) => void;
  isPdfPanelOpen: boolean;
  onTogglePdfPanel: () => void;
  onQuickUploadFiles: (files: FileList, subject: string) => Promise<void>;
  attachedDocs: DocumentItem[];
  onOpenAttachedDoc: (doc: DocumentItem) => void;
  onRemoveAttachedDoc: (docId: string) => void;
  onOpenLibrary: () => void;
  onOpenCitation: (citation: CitationItem) => void;
  onMakeFlashcards: (topic?: string, citations?: CitationItem[]) => void;
  savedCitations: SavedCitation[];
  onToggleBookmark: (citation: CitationItem, query?: string) => void;
  toast: ToastNotification | null;
}

const NODE_LABELS: Record<string, string> = {
  subject_router: "Subject Router",
  full_doc_loader: "Fast Full-Document Loader",
  two_hop_retriever: "Two-Hop Cross-PDF Retriever",
  query_decomposer: "Query Decomposer",
  hybrid_retriever: "Hybrid Retriever (Qdrant + BM25 + RRF)",
  reranker: "Cross-Encoder Reranker + Parent Hydration",
  crag_grader: "CRAG Relevance Grader",
  query_rewriter: "Query Rewriter (CRAG Retry)",
  grounded_synthesizer: "Grounded Synthesizer",
};

function formatTraceDetail(step: TraceStep): string {
  if (step.node === "subject_router") {
    return `Scope: ${step.target_subject || "all"}`;
  }
  if (step.node === "full_doc_loader") {
    return `Loaded all ${step.passages_count ?? 0} page(s) in 1 pass`;
  }
  if (step.node === "two_hop_retriever") {
    return `Cross-PDF hop · ${step.passages_count ?? 0} passages`;
  }
  if (step.node === "query_decomposer") {
    return `${step.sub_queries?.length || 1} sub-query(s)`;
  }
  if (step.node === "hybrid_retriever") {
    return `${step.candidates_count ?? 0} fused candidates`;
  }
  if (step.node === "reranker") {
    return `Top ${step.passages_count ?? 0} parent passages`;
  }
  if (step.node === "crag_grader") {
    return step.is_relevant
      ? "Relevant evidence confirmed"
      : `Insufficient (${step.reason || "retrying"})`;
  }
  if (step.node === "query_rewriter") {
    return `Retry #${step.retry_count ?? 1}`;
  }
  if (step.node === "grounded_synthesizer") {
    return step.model
      ? `${step.model} · ${step.citations_count ?? 0} citations`
      : "Completed";
  }
  return "";
}

function ReasoningAccordion({
  traces,
  isStreaming,
}: {
  traces: TraceStep[];
  isStreaming?: boolean;
}) {
  const [open, setOpen] = useState(false);

  return (
    <div className="mb-3 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]/70 overflow-hidden">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        className="flex w-full items-center justify-between px-3.5 py-2 text-xs text-[var(--text-muted)] hover:text-[var(--text-primary)] transition-colors cursor-pointer"
      >
        <span className="flex items-center gap-2 font-medium">
          {isStreaming ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin text-[#3B82F6]" />
          ) : (
            <BrainCircuit className="h-3.5 w-3.5 text-[#3B82F6]" />
          )}
          <span>
            Agent Reasoning ({traces.length} step{traces.length === 1 ? "" : "s"})
          </span>
        </span>
        {open ? (
          <ChevronDown className="h-3.5 w-3.5" />
        ) : (
          <ChevronRight className="h-3.5 w-3.5" />
        )}
      </button>

      {open && (
        <div className="border-t border-[var(--border-subtle)] px-3.5 py-2.5 space-y-2">
          {traces.map((step, idx) => (
            <div
              key={`${step.node}-${idx}`}
              className="flex items-start justify-between gap-3 text-xs"
            >
              <span className="flex items-center gap-2 text-[var(--text-primary)]">
                <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
                <span>{NODE_LABELS[step.node] || step.node}</span>
              </span>
              <span className="text-right text-[var(--text-muted)]">
                {formatTraceDetail(step)}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function SourcesCollapseBar({
  sources,
  model,
  retries,
  savedKeySet,
  prevUserMsg,
  onOpenCitation,
  onToggleBookmark,
}: {
  sources: CitationItem[];
  model?: string | null;
  retries?: number;
  savedKeySet: Set<string>;
  prevUserMsg?: string;
  onOpenCitation: (cit: CitationItem) => void;
  onToggleBookmark: (cit: CitationItem, query?: string) => void;
}) {
  const [expanded, setExpanded] = useState(false);

  const uniquePdfCount = useMemo(
    () => new Set(sources.map((s) => s.doc_id)).size,
    [sources]
  );

  return (
    <div className="mt-4 pt-2.5 border-t border-[var(--border-subtle)]">
      <div className="flex items-center justify-between gap-2">
        <button
          type="button"
          onClick={() => setExpanded((prev) => !prev)}
          className="inline-flex items-center gap-1.5 text-xs text-[#9CA3AF] hover:text-white transition-colors cursor-pointer"
        >
          <span>
            Sources ({uniquePdfCount} PDF{uniquePdfCount === 1 ? "" : "s"} ·{" "}
            {sources.length} page{sources.length === 1 ? "" : "s"})
          </span>
          {expanded ? (
            <ChevronDown className="h-3.5 w-3.5" />
          ) : (
            <ChevronRight className="h-3.5 w-3.5" />
          )}
        </button>

        {model && (
          <span className="font-mono-code text-[11px] lowercase text-[var(--text-muted)]">
            {model}
            {retries ? ` · ${retries} retry` : ""}
          </span>
        )}
      </div>

      {expanded && (
        <div className="mt-2.5 flex flex-wrap gap-1.5">
          {sources.map((cit) => {
            const bookmarkKey = `${cit.doc_id}:${cit.page_number}:${cit.child_id}`;
            const isSaved = savedKeySet.has(bookmarkKey);
            return (
              <div
                key={`${cit.source_id}-${cit.doc_id}-${cit.page_number}`}
                className="inline-flex items-center overflow-hidden rounded-full border border-[#34363E] bg-[#222328] text-xs text-[#C8CCD4] hover:border-[#60A5FA] transition-colors"
              >
                <button
                  type="button"
                  onClick={() => onOpenCitation(cit)}
                  className="inline-flex items-center gap-1.5 px-2 py-0.5 hover:text-white transition-colors cursor-pointer"
                  title={cit.section_heading}
                >
                  <FileText className="h-3 w-3 shrink-0 opacity-75" />
                  <span className="font-medium">
                    {cit.file_name} · p. {cit.page_number}
                  </span>
                </button>
                <button
                  type="button"
                  onClick={() => onToggleBookmark(cit, prevUserMsg)}
                  title={isSaved ? "Remove saved citation" : "Save citation"}
                  className="border-l border-[#34363E] px-1.5 py-0.5 hover:text-white transition-colors cursor-pointer"
                >
                  {isSaved ? (
                    <BookmarkCheck className="h-3 w-3 text-[#60A5FA]" />
                  ) : (
                    <Bookmark className="h-3 w-3" />
                  )}
                </button>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

export function ChatWorkspace({
  sidebarCollapsed,
  onExpandSidebar,
  messages,
  input,
  onInputChange,
  onSend,
  onStop,
  isStreaming,
  subjects,
  activeSubject,
  onSelectSubject,
  documents,
  preferences,
  onUpdatePreferences,
  isPdfPanelOpen,
  onTogglePdfPanel,
  onQuickUploadFiles,
  attachedDocs,
  onOpenAttachedDoc,
  onRemoveAttachedDoc,
  onOpenLibrary,
  onOpenCitation,
  onMakeFlashcards,
  savedCitations,
  onToggleBookmark,
  toast,
}: ChatWorkspaceProps) {
  const bottomRef = useRef<HTMLDivElement>(null);
  const lastMessageContent = messages[messages.length - 1]?.content;

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length, lastMessageContent]);

  const savedKeySet = useMemo(() => {
    const set = new Set<string>();
    for (const item of savedCitations) {
      set.add(`${item.doc_id}:${item.page_number}:${item.child_id}`);
    }
    return set;
  }, [savedCitations]);

  const isEmpty = messages.length === 0;

  return (
    <main className="relative flex min-w-0 flex-1 flex-col bg-[var(--bg-canvas)]">
      {/* Top Floating Bar */}
      <header className="flex h-12 shrink-0 items-center justify-between px-4">
        <div className="flex items-center gap-2">
          {sidebarCollapsed && (
            <button
              type="button"
              onClick={onExpandSidebar}
              title="Expand sidebar"
              className="rounded-lg p-1.5 text-[var(--text-muted)] hover:bg-[var(--bg-surface)] hover:text-[var(--text-primary)] transition-colors cursor-pointer"
            >
              <PanelLeftOpen className="h-4 w-4" />
            </button>
          )}
          {activeSubject && (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2.5 py-0.5 text-xs text-[var(--text-muted)]">
              <span className="h-1.5 w-1.5 rounded-full bg-[#3B82F6]" />
              <span>Subject: {activeSubject}</span>
            </span>
          )}
        </div>

        <div className="flex items-center gap-2">
          {toast && (
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium shadow-sm ${
                toast.variant === "success"
                  ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                  : toast.variant === "error"
                    ? "border-rose-500/40 bg-rose-500/15 text-rose-300"
                    : "border-[#3B82F6]/40 bg-[#3B82F6]/15 text-[#93C5FD]"
              }`}
            >
              {toast.variant === "success" && (
                <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
              )}
              <span>{toast.message}</span>
            </span>
          )}
          <button
            type="button"
            onClick={onTogglePdfPanel}
            className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium transition-colors cursor-pointer ${
              isPdfPanelOpen
                ? "border-[#3B82F6]/50 bg-[#3B82F6]/15 text-[#3B82F6]"
                : "border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[var(--text-muted)] hover:text-[var(--text-primary)]"
            }`}
          >
            <FileText className="h-3.5 w-3.5" />
            <span>PDF Viewer</span>
          </button>
        </div>
      </header>

      {isEmpty ? (
        /* Empty State with subtle radial navy-indigo ambient glow behind composer */
        <div className="ambient-empty-glow flex flex-1 flex-col items-center justify-center px-4 pb-16">
          <div className="w-full max-w-[740px] text-center mb-7">
            <div className="mx-auto mb-3 flex h-10 w-10 items-center justify-center rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] text-[#3B82F6]">
              <Sparkles className="h-5 w-5" />
            </div>
            <h1 className="font-serif-display text-3xl sm:text-4xl font-normal tracking-tight text-[var(--text-primary)]">
              Where should we start?
            </h1>
          </div>

          <Composer
            value={input}
            onChange={onInputChange}
            onSend={onSend}
            onStop={onStop}
            isStreaming={isStreaming}
            subjects={subjects}
            activeSubject={activeSubject}
            onSelectSubject={onSelectSubject}
            preferences={preferences}
            onUpdatePreferences={onUpdatePreferences}
            isPdfPanelOpen={isPdfPanelOpen}
            onTogglePdfPanel={onTogglePdfPanel}
            onQuickUploadFiles={onQuickUploadFiles}
            attachedDocs={attachedDocs}
            onOpenAttachedDoc={onOpenAttachedDoc}
            onRemoveAttachedDoc={onRemoveAttachedDoc}
            menuDirection="down"
          />

          {documents.length === 0 && (
            <button
              type="button"
              onClick={onOpenLibrary}
              className="mt-6 inline-flex items-center gap-2 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)]/80 px-4 py-1.5 text-xs text-[var(--text-muted)] hover:border-[#3B82F6]/50 hover:text-[var(--text-primary)] transition-colors cursor-pointer"
            >
              <FolderOpen className="h-3.5 w-3.5 text-[#3B82F6]" />
              <span>Upload your study PDFs in PDF Library to get started</span>
            </button>
          )}
        </div>
      ) : (
        /* Active Chat Thread */
        <>
          <div className="flex-1 overflow-y-auto px-4 pt-4 pb-8">
            <div className="mx-auto max-w-[68ch] space-y-7">
              {messages.map((msg, index) => {
                if (msg.role === "user") {
                  return (
                    <div key={msg.id} className="flex justify-end">
                      <div className="max-w-[85%] rounded-3xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-4.5 py-3 text-[15.5px] leading-relaxed text-[var(--text-primary)]">
                        {msg.content}
                      </div>
                    </div>
                  );
                }

                // Deduplicate Sources Checked by (doc_id, page_number)
                const dedupedSources: CitationItem[] = [];
                const seenDocPage = new Set<string>();
                for (const cit of msg.citations || []) {
                  const key = `${cit.doc_id}:${cit.page_number}`;
                  if (!seenDocPage.has(key)) {
                    seenDocPage.add(key);
                    dedupedSources.push(cit);
                  }
                }

                const prevUserMsg =
                  index > 0 && messages[index - 1].role === "user"
                    ? messages[index - 1].content
                    : undefined;

                return (
                  <div key={msg.id} className="w-full">
                    {preferences.showReasoning &&
                      msg.traces &&
                      msg.traces.length > 0 && (
                        <ReasoningAccordion
                          traces={msg.traces}
                          isStreaming={msg.isStreaming}
                        />
                      )}

                    {msg.error ? (
                      <div className="rounded-2xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-sm text-rose-300">
                        {msg.error}
                      </div>
                    ) : msg.content ? (
                      <MarkdownMessage
                        content={msg.content}
                        citations={msg.citations}
                        theme={preferences.theme}
                        onCitationClick={onOpenCitation}
                      />
                    ) : (
                      <div className="flex items-center gap-2 text-sm text-[var(--text-muted)]">
                        <Loader2 className="h-4 w-4 animate-spin text-[#3B82F6]" />
                        <span>Searching & verifying PDF sources…</span>
                      </div>
                    )}

                    {/* Collapsed-by-default Sources Toggle & Make Flashcards */}
                    {!msg.isStreaming && msg.content && (
                      <div className="mt-4 pt-2.5 border-t border-[var(--border-subtle)] space-y-2">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          {dedupedSources.length > 0 ? (
                            <SourcesCollapseBar
                              sources={dedupedSources}
                              model={msg.model}
                              retries={msg.retries}
                              savedKeySet={savedKeySet}
                              prevUserMsg={prevUserMsg}
                              onOpenCitation={onOpenCitation}
                              onToggleBookmark={onToggleBookmark}
                            />
                          ) : (
                            <span />
                          )}
                          <button
                            type="button"
                            onClick={() =>
                              onMakeFlashcards(prevUserMsg, msg.citations)
                            }
                            className="inline-flex items-center gap-1.5 rounded-full border border-[#34363E] bg-[#222328] px-2.5 py-1 text-xs font-medium text-[#C8CCD4] hover:border-[#60A5FA] hover:text-white transition-colors cursor-pointer"
                          >
                            <Layers className="h-3.5 w-3.5 text-[#60A5FA]" />
                            <span>Make Flashcards</span>
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}
              <div ref={bottomRef} />
            </div>
          </div>

          <div className="shrink-0 px-4 pb-4 pt-2 bg-gradient-to-t from-[var(--bg-canvas)] via-[var(--bg-canvas)] to-transparent">
            <Composer
              value={input}
              onChange={onInputChange}
              onSend={onSend}
              onStop={onStop}
              isStreaming={isStreaming}
              subjects={subjects}
              activeSubject={activeSubject}
              onSelectSubject={onSelectSubject}
              preferences={preferences}
              onUpdatePreferences={onUpdatePreferences}
              isPdfPanelOpen={isPdfPanelOpen}
              onTogglePdfPanel={onTogglePdfPanel}
              onQuickUploadFiles={onQuickUploadFiles}
              attachedDocs={attachedDocs}
              onOpenAttachedDoc={onOpenAttachedDoc}
              onRemoveAttachedDoc={onRemoveAttachedDoc}
              menuDirection="up"
            />
          </div>
        </>
      )}
    </main>
  );
}
