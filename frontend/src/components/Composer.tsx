"use client";

import React, { useEffect, useRef, useState } from "react";
import {
  ArrowUp,
  BookOpenCheck,
  BrainCircuit,
  CheckCircle2,
  ChevronDown,
  FileText,
  FolderUp,
  Layers,
  Loader2,
  Plus,
  ShieldCheck,
  Square,
  WifiOff,
  X,
} from "lucide-react";
import type {
  DocumentItem,
  ProviderPreference,
  StudyMode,
  UserPreferences,
} from "@/types/rag";

interface ComposerProps {
  value: string;
  onChange: (next: string) => void;
  onSend: () => void;
  onStop?: () => void;
  isStreaming: boolean;
  subjects: string[];
  activeSubject: string | null;
  onSelectSubject: (subject: string | null) => void;
  preferences: UserPreferences;
  onUpdatePreferences: (patch: Partial<UserPreferences>) => void;
  isPdfPanelOpen: boolean;
  onTogglePdfPanel: () => void;
  onQuickUploadFiles: (files: FileList, subject: string) => Promise<void>;
  attachedDocs?: DocumentItem[];
  onOpenAttachedDoc?: (doc: DocumentItem) => void;
  onRemoveAttachedDoc?: (docId: string) => void;
  menuDirection?: "up" | "down";
}

const MODEL_OPTIONS: Array<{
  value: ProviderPreference;
  label: string;
  shortLabel: string;
}> = [
  { value: "auto", label: "Auto · Groq", shortLabel: "Auto · Groq" },
  { value: "gemini", label: "Gemini Flash", shortLabel: "Gemini Flash" },
  { value: "ollama", label: "Offline · Ollama", shortLabel: "Offline · Ollama" },
];

export function Composer({
  value,
  onChange,
  onSend,
  onStop,
  isStreaming,
  subjects,
  activeSubject,
  onSelectSubject,
  preferences,
  onUpdatePreferences,
  isPdfPanelOpen,
  onTogglePdfPanel,
  onQuickUploadFiles,
  attachedDocs = [],
  onOpenAttachedDoc,
  onRemoveAttachedDoc,
  menuDirection = "up",
}: ComposerProps) {
  const [menuOpen, setMenuOpen] = useState(false);
  const [modelOpen, setModelOpen] = useState(false);
  const [uploadSubject, setUploadSubject] = useState(
    activeSubject && activeSubject.toLowerCase() !== "string"
      ? activeSubject
      : "General"
  );
  const [isUploading, setIsUploading] = useState(false);
  const [uploadCount, setUploadCount] = useState(0);
  const [uploadError, setUploadError] = useState<string | null>(null);

  const fileInputRef = useRef<HTMLInputElement>(null);
  const menuContainerRef = useRef<HTMLDivElement>(null);
  const modelContainerRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    setUploadSubject(
      activeSubject && activeSubject.toLowerCase() !== "string"
        ? activeSubject
        : "General"
    );
  }, [activeSubject]);

  useEffect(() => {
    const handleOutside = (e: MouseEvent) => {
      const target = e.target as Node;
      if (
        menuContainerRef.current &&
        !menuContainerRef.current.contains(target)
      ) {
        setMenuOpen(false);
      }
      if (
        modelContainerRef.current &&
        !modelContainerRef.current.contains(target)
      ) {
        setModelOpen(false);
      }
    };
    document.addEventListener("mousedown", handleOutside);
    return () => document.removeEventListener("mousedown", handleOutside);
  }, []);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 180)}px`;
  }, [value]);

  const activeModelValue: ProviderPreference = preferences.offlineMode
    ? "ollama"
    : preferences.provider;

  const activeModelOption =
    MODEL_OPTIONS.find((opt) => opt.value === activeModelValue) ||
    MODEL_OPTIONS[0];

  const handleModelSelect = (next: ProviderPreference) => {
    if (next === "ollama") {
      onUpdatePreferences({ offlineMode: true, provider: "ollama" });
    } else {
      onUpdatePreferences({ offlineMode: false, provider: next });
    }
    setModelOpen(false);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      if (!isStreaming && value.trim()) {
        onSend();
      }
    }
  };

  const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files;
    if (!files || files.length === 0) return;
    setUploadError(null);
    setUploadCount(files.length);
    setIsUploading(true);
    try {
      const targetSubject =
        uploadSubject.trim() && uploadSubject.trim().toLowerCase() !== "string"
          ? uploadSubject.trim()
          : "General";
      await onQuickUploadFiles(files, targetSubject);
      setMenuOpen(false);
    } catch (err) {
      setUploadError(
        err instanceof Error ? err.message : "Failed to upload PDF."
      );
    } finally {
      setIsUploading(false);
      setUploadCount(0);
      e.target.value = "";
    }
  };

  return (
    <div className="w-full max-w-[740px] mx-auto">
      <input
        ref={fileInputRef}
        type="file"
        accept=".pdf,application/pdf"
        multiple
        className="hidden"
        onChange={handleFileChange}
      />

      {/* Pill-shaped floating composer */}
      <div className="relative rounded-3xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3.5 py-2.5 shadow-[0_12px_40px_rgba(0,0,0,0.35)] transition-colors focus-within:border-[var(--accent-blue)]/60">
        {attachedDocs.length > 0 && (
          <div className="mb-2 flex flex-wrap items-center gap-1.5 px-1">
            {attachedDocs.map((doc) => (
              <div
                key={doc.doc_id}
                className="inline-flex items-center gap-1 rounded-full border border-emerald-500/35 bg-emerald-500/12 px-2.5 py-1 text-xs text-emerald-300"
              >
                <button
                  type="button"
                  onClick={() => onOpenAttachedDoc?.(doc)}
                  className="inline-flex items-center gap-1.5 hover:opacity-85 cursor-pointer"
                  title={`Open ${doc.file_name} (${doc.subject}) in PDF Viewer`}
                >
                  <CheckCircle2 className="h-3 w-3 shrink-0 text-emerald-400" />
                  <FileText className="h-3 w-3 shrink-0" />
                  <span className="font-medium max-w-[190px] truncate">
                    {doc.file_name}
                  </span>
                  <span className="text-emerald-400/80">
                    · {doc.page_count}p
                  </span>
                </button>
                <button
                  type="button"
                  onClick={() => onRemoveAttachedDoc?.(doc.doc_id)}
                  aria-label={`Remove ${doc.file_name}`}
                  className="ml-0.5 rounded-full p-0.5 hover:bg-emerald-500/20 cursor-pointer"
                >
                  <X className="h-3 w-3" />
                </button>
              </div>
            ))}
          </div>
        )}

        <textarea
          ref={textareaRef}
          rows={1}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder={
            activeSubject
              ? `Ask about ${activeSubject} PDFs…`
              : "Ask anything across your uploaded PDFs…"
          }
          className="w-full resize-none bg-transparent px-2 pt-1 pb-2 text-[15.5px] leading-relaxed text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:outline-none"
        />

        <div className="flex items-center justify-between gap-2 pt-1">
          {/* Left + Popover trigger & Subject badge */}
          <div className="relative flex items-center gap-2" ref={menuContainerRef}>
            <button
              type="button"
              onClick={() => {
                setUploadError(null);
                setMenuOpen((prev) => !prev);
              }}
              aria-label="Open RAG controls menu"
              className={`flex h-9 w-9 items-center justify-center rounded-full border transition-all cursor-pointer ${
                menuOpen
                  ? "border-[var(--accent-blue)]/50 bg-[var(--bg-surface-hover)] text-[var(--text-primary)]"
                  : "border-[var(--border-subtle)] bg-transparent text-[var(--text-muted)] hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)]"
              }`}
            >
              {menuOpen ? <X className="h-4 w-4" /> : <Plus className="h-4 w-4" />}
            </button>

            {activeSubject && (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-[var(--accent-blue)]/35 bg-[var(--accent-blue)]/10 px-2.5 py-1 text-xs font-medium text-[var(--accent-blue)]">
                <Layers className="h-3 w-3" />
                <span>{activeSubject}</span>
                <button
                  type="button"
                  onClick={() => onSelectSubject(null)}
                  className="hover:opacity-75 cursor-pointer"
                  aria-label="Clear subject filter"
                >
                  <X className="h-3 w-3" />
                </button>
              </span>
            )}

            {/* Floating RAG controls popover */}
            {menuOpen && (
              <div
                className={`absolute left-0 z-40 w-[310px] rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-2 shadow-2xl ${
                  menuDirection === "down" ? "top-11" : "bottom-11"
                }`}
              >
                <div className="px-2 py-1.5">
                  <label className="block text-[11px] font-medium uppercase tracking-wider text-[var(--text-muted)] mb-1">
                    Upload Target Subject
                  </label>
                  <div className="flex items-center gap-1.5">
                    <input
                      type="text"
                      value={uploadSubject}
                      onChange={(e) => setUploadSubject(e.target.value)}
                      placeholder="General"
                      className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2.5 py-1 text-xs text-[var(--text-primary)] focus:border-[var(--accent-blue)] focus:outline-none"
                    />
                    <button
                      type="button"
                      disabled={isUploading}
                      onClick={() => fileInputRef.current?.click()}
                      className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-[var(--accent-blue)] px-2.5 py-1 text-xs font-medium text-white hover:opacity-90 disabled:opacity-50 cursor-pointer"
                    >
                      {isUploading ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <FolderUp className="h-3.5 w-3.5" />
                      )}
                      <span>
                        {isUploading
                          ? `Uploading ${uploadCount > 1 ? `${uploadCount} PDFs` : "PDF"}…`
                          : "Upload PDFs"}
                      </span>
                    </button>
                  </div>
                  {uploadError && (
                    <p className="mt-1.5 text-[11px] text-rose-400">
                      {uploadError}
                    </p>
                  )}
                </div>

                <div className="px-2 py-1.5">
                  <label className="block text-[11px] font-medium uppercase tracking-wider text-[var(--text-muted)] mb-1">
                    Subject Scope
                  </label>
                  <select
                    value={activeSubject || ""}
                    onChange={(e) =>
                      onSelectSubject(e.target.value ? e.target.value : null)
                    }
                    className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2.5 py-1.5 text-xs text-[var(--text-primary)] focus:border-[var(--accent-blue)] focus:outline-none"
                  >
                    <option value="">All Subjects</option>
                    {subjects.map((subj) => (
                      <option key={subj} value={subj}>
                        {subj}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="my-1.5 border-t border-[var(--border-subtle)]" />

                <ToggleMenuRow
                  icon={<FileText className="h-4 w-4" />}
                  label="PDF Viewer Panel"
                  checked={isPdfPanelOpen}
                  onToggle={onTogglePdfPanel}
                />
                <ToggleMenuRow
                  icon={<BrainCircuit className="h-4 w-4" />}
                  label="Show Agent Reasoning"
                  checked={preferences.showReasoning}
                  onToggle={() =>
                    onUpdatePreferences({
                      showReasoning: !preferences.showReasoning,
                    })
                  }
                />
                <ToggleMenuRow
                  icon={<ShieldCheck className="h-4 w-4" />}
                  label="Strict Grounding"
                  checked={preferences.strictGrounding}
                  onToggle={() =>
                    onUpdatePreferences({
                      strictGrounding: !preferences.strictGrounding,
                    })
                  }
                />

                <div className="my-1.5 border-t border-[var(--border-subtle)]" />

                <ToggleMenuRow
                  icon={<WifiOff className="h-4 w-4" />}
                  label="Offline Mode (Ollama)"
                  checked={preferences.offlineMode}
                  onToggle={() =>
                    onUpdatePreferences({
                      offlineMode: !preferences.offlineMode,
                      provider: !preferences.offlineMode ? "ollama" : "auto",
                    })
                  }
                />
              </div>
            )}
          </div>

          {/* Right Model/Mode dropdown + Send/Stop */}
          <div className="flex items-center gap-2">
            <div className="relative" ref={modelContainerRef}>
              <button
                type="button"
                onClick={() => setModelOpen((prev) => !prev)}
                className="inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-medium text-[var(--text-muted)] hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)] transition-colors cursor-pointer"
              >
                <span>{activeModelOption.shortLabel}</span>
                <ChevronDown className="h-3.5 w-3.5" />
              </button>

              {modelOpen && (
                <div
                  className={`absolute right-0 z-40 w-48 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-1 shadow-xl ${
                    menuDirection === "down" ? "top-10" : "bottom-10"
                  }`}
                >
                  {MODEL_OPTIONS.map((opt) => {
                    const selected = opt.value === activeModelValue;
                    return (
                      <button
                        key={opt.value}
                        type="button"
                        onClick={() => handleModelSelect(opt.value)}
                        className={`flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-xs transition-colors cursor-pointer ${
                          selected
                            ? "bg-[var(--accent-blue)]/15 text-[var(--accent-blue)] font-medium"
                            : "text-[var(--text-primary)] hover:bg-[var(--bg-surface-hover)]"
                        }`}
                      >
                        <span>{opt.label}</span>
                        {selected && (
                          <span className="h-2 w-2 rounded-full bg-[var(--accent-blue)]" />
                        )}
                      </button>
                    );
                  })}
                </div>
              )}
            </div>

            {isStreaming ? (
              <button
                type="button"
                onClick={onStop}
                aria-label="Stop response"
                className="flex h-9 w-9 items-center justify-center rounded-full bg-[var(--text-primary)] text-[var(--bg-canvas)] hover:opacity-85 transition-opacity cursor-pointer"
              >
                <Square className="h-3.5 w-3.5 fill-current" />
              </button>
            ) : (
              <button
                type="button"
                disabled={!value.trim()}
                onClick={onSend}
                aria-label="Send message"
                className="flex h-9 w-9 items-center justify-center rounded-full bg-[var(--accent-blue)] text-white transition-all hover:opacity-90 disabled:opacity-35 disabled:cursor-not-allowed cursor-pointer"
              >
                <ArrowUp className="h-4 w-4" />
              </button>
            )}
          </div>
        </div>
      </div>

      {/* Study Chat | Exam Prep pill tabs directly under the composer */}
      <div className="mt-2.5 flex items-center justify-center gap-2">
        {(
          [
            { id: "study", label: "Study Chat", icon: Layers },
            { id: "exam", label: "Exam Prep", icon: BookOpenCheck },
          ] as Array<{ id: StudyMode; label: string; icon: typeof Layers }>
        ).map((tab) => {
          const Icon = tab.icon;
          const active = preferences.studyMode === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => onUpdatePreferences({ studyMode: tab.id })}
              className={`inline-flex items-center gap-1.5 rounded-full border px-3.5 py-1 text-xs font-medium transition-colors cursor-pointer ${
                active
                  ? "border-[var(--accent-blue)]/50 bg-[var(--accent-blue)]/14 text-[var(--accent-blue)]"
                  : "border-[var(--border-subtle)] bg-[var(--bg-surface)]/70 text-[var(--text-muted)] hover:text-[var(--text-primary)]"
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              <span>{tab.label}</span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

function ToggleMenuRow({
  icon,
  label,
  checked,
  onToggle,
}: {
  icon: React.ReactNode;
  label: string;
  checked: boolean;
  onToggle: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onToggle}
      className="flex w-full items-center justify-between rounded-xl px-2.5 py-2 text-xs text-[var(--text-primary)] hover:bg-[var(--bg-surface-hover)] transition-colors cursor-pointer"
    >
      <span className="flex items-center gap-2.5">
        <span className="text-[var(--text-muted)]">{icon}</span>
        <span>{label}</span>
      </span>
      <span
        className={`relative inline-flex h-5 w-9 shrink-0 items-center rounded-full transition-colors ${
          checked ? "bg-[#3B82F6]" : "bg-[var(--border-subtle)]"
        }`}
      >
        <span
          className={`inline-block h-3.5 w-3.5 transform rounded-full bg-white transition-transform ${
            checked ? "translate-x-4" : "translate-x-1"
          }`}
        />
      </span>
    </button>
  );
}
