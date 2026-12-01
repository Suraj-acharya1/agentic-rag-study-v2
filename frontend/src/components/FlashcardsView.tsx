"use client";

import React, { useEffect, useMemo, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  FileText,
  GitBranch,
  Layers,
  Loader2,
  Menu,
  PanelLeftOpen,
  RotateCcw,
  Sparkles,
} from "lucide-react";
import type {
  ActivePdfTarget,
  DocumentItem,
  FlashcardItem,
  TopicLinkItem,
} from "@/types/rag";

interface FlashcardsViewProps {
  sidebarCollapsed: boolean;
  onExpandSidebar: () => void;
  onOpenMobileDrawer: () => void;
  subjects: string[];
  documents: DocumentItem[];
  activeSubject: string | null;
  cards: FlashcardItem[];
  topicLinks: TopicLinkItem[];
  isGenerating: boolean;
  error: string | null;
  selectedSubject: string;
  topicInput: string;
  cardCount: number;
  onSelectedSubjectChange: (subj: string) => void;
  onTopicInputChange: (topic: string) => void;
  onCardCountChange: (count: number) => void;
  onGenerate: () => void;
  onBackToChat: () => void;
  onOpenPdfTarget: (target: ActivePdfTarget) => void;
  onRateCard?: (card: FlashcardItem, status: "got_it" | "review_again") => void;
}

const DIFFICULTY_BADGES: Record<string, string> = {
  Easy: "border-emerald-500/35 bg-emerald-500/12 text-emerald-500",
  Medium: "border-amber-500/35 bg-amber-500/12 text-amber-500",
  Hard: "border-rose-500/35 bg-rose-500/12 text-rose-500",
};

export function FlashcardsView({
  sidebarCollapsed,
  onExpandSidebar,
  onOpenMobileDrawer,
  subjects,
  documents,
  cards,
  topicLinks,
  isGenerating,
  error,
  selectedSubject,
  topicInput,
  cardCount,
  onSelectedSubjectChange,
  onTopicInputChange,
  onCardCountChange,
  onGenerate,
  onBackToChat,
  onOpenPdfTarget,
  onRateCard,
}: FlashcardsViewProps) {
  const [currentIndex, setCurrentIndex] = useState(0);
  const [flipped, setFlipped] = useState(false);
  const [statuses, setStatuses] = useState<
    Record<string, "got_it" | "review_again">
  >({});

  useEffect(() => {
    setCurrentIndex(0);
    setFlipped(false);
    setStatuses({});
  }, [cards]);

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" ||
          target.isContentEditable)
      ) {
        return;
      }
      if (cards.length === 0) return;

      if (e.code === "Space") {
        e.preventDefault();
        setFlipped((prev) => !prev);
      } else if (e.key === "ArrowRight") {
        e.preventDefault();
        setFlipped(false);
        setCurrentIndex((prev) => Math.min(cards.length - 1, prev + 1));
      } else if (e.key === "ArrowLeft") {
        e.preventDefault();
        setFlipped(false);
        setCurrentIndex((prev) => Math.max(0, prev - 1));
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [cards.length]);

  const progress = useMemo(() => {
    let gotIt = 0;
    let reviewAgain = 0;
    for (const val of Object.values(statuses)) {
      if (val === "got_it") gotIt += 1;
      else if (val === "review_again") reviewAgain += 1;
    }
    return { gotIt, reviewAgain };
  }, [statuses]);

  const activeCard = cards[currentIndex] || null;

  const markCard = (status: "got_it" | "review_again") => {
    if (!activeCard) return;
    setStatuses((prev) => ({ ...prev, [activeCard.id]: status }));
    onRateCard?.(activeCard, status);
    if (currentIndex < cards.length - 1) {
      setFlipped(false);
      setCurrentIndex((prev) => prev + 1);
    }
  };

  return (
    <main className="flex min-w-0 flex-1 flex-col bg-[var(--bg-canvas)] overflow-hidden">
      {/* Header */}
      <header className="flex h-12 shrink-0 items-center justify-between border-b border-[var(--border-subtle)] px-3 sm:px-4">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={onOpenMobileDrawer}
            aria-label="Open menu"
            className="rounded-lg p-2 text-[var(--text-muted)] hover:bg-[var(--bg-surface)] hover:text-[var(--text-primary)] md:hidden cursor-pointer"
          >
            <Menu className="h-4 w-4" />
          </button>
          {sidebarCollapsed && (
            <button
              type="button"
              onClick={onExpandSidebar}
              title="Expand sidebar"
              className="hidden md:inline-flex rounded-lg p-1.5 text-[var(--text-muted)] hover:bg-[var(--bg-surface)] hover:text-[var(--text-primary)] cursor-pointer"
            >
              <PanelLeftOpen className="h-4 w-4" />
            </button>
          )}
          <Layers className="h-4 w-4 text-[#3B82F6]" />
          <h1 className="font-serif-display text-lg font-normal text-[var(--text-primary)]">
            Flashcards &amp; Topic Links
          </h1>
        </div>

        <button
          type="button"
          onClick={onBackToChat}
          className="rounded-full border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1 text-xs text-[var(--text-muted)] hover:text-[var(--text-primary)] transition-colors cursor-pointer"
        >
          Back to Chat
        </button>
      </header>

      <div className="flex-1 overflow-y-auto px-4 py-6">
        <div className="mx-auto max-w-[780px] space-y-6">
          {/* Deck Generator Bar */}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              onGenerate();
            }}
            className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-4 shadow-lg"
          >
            <div className="grid grid-cols-1 sm:grid-cols-12 gap-2.5 items-end">
              <div className="sm:col-span-3">
                <label className="block text-[11px] font-medium uppercase tracking-wider text-[var(--text-muted)] mb-1">
                  Subject
                </label>
                <select
                  value={selectedSubject}
                  onChange={(e) => onSelectedSubjectChange(e.target.value)}
                  className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-xs text-[var(--text-primary)] focus:border-[#3B82F6] focus:outline-none"
                >
                  <option value="all">All Subjects</option>
                  {subjects.map((subj) => (
                    <option key={subj} value={subj}>
                      {subj}
                    </option>
                  ))}
                </select>
              </div>

              <div className="sm:col-span-5">
                <label className="block text-[11px] font-medium uppercase tracking-wider text-[var(--text-muted)] mb-1">
                  Topic Focus (optional)
                </label>
                <input
                  type="text"
                  value={topicInput}
                  onChange={(e) => onTopicInputChange(e.target.value)}
                  placeholder="e.g. Process Scheduling, Automata"
                  className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-3 py-2 text-xs text-[var(--text-primary)] focus:border-[#3B82F6] focus:outline-none"
                />
              </div>

              <div className="sm:col-span-2">
                <label className="block text-[11px] font-medium uppercase tracking-wider text-[var(--text-muted)] mb-1">
                  Cards
                </label>
                <select
                  value={cardCount}
                  onChange={(e) => onCardCountChange(Number(e.target.value))}
                  className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-2.5 py-2 text-xs text-[var(--text-primary)] focus:border-[#3B82F6] focus:outline-none"
                >
                  <option value={5}>5</option>
                  <option value={10}>10</option>
                  <option value={15}>15</option>
                </select>
              </div>

              <div className="sm:col-span-2">
                <button
                  type="submit"
                  disabled={isGenerating || documents.length === 0}
                  className="inline-flex w-full items-center justify-center gap-1.5 rounded-xl bg-[#3B82F6] px-3 py-2 text-xs font-medium text-white hover:opacity-90 disabled:opacity-40 cursor-pointer"
                >
                  {isGenerating ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Sparkles className="h-3.5 w-3.5" />
                  )}
                  <span>{isGenerating ? "Building…" : "Generate"}</span>
                </button>
              </div>
            </div>

            {documents.length === 0 && (
              <p className="mt-2.5 text-xs text-[var(--text-muted)]">
                Upload at least one PDF first to generate flashcards and topic links.
              </p>
            )}
          </form>

          {error && (
            <div className="rounded-2xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-xs text-rose-300">
              {error}
            </div>
          )}

          {/* 3D Flip-Card Deck */}
          {activeCard ? (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[var(--text-muted)]">
                <div className="flex items-center gap-2">
                  <span className="font-medium text-[var(--text-primary)]">
                    Card {currentIndex + 1} of {cards.length}
                  </span>
                  <span
                    className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${
                      DIFFICULTY_BADGES[activeCard.difficulty] ||
                      DIFFICULTY_BADGES.Medium
                    }`}
                  >
                    {activeCard.difficulty}
                  </span>
                </div>

                <div className="flex items-center gap-3">
                  <span className="text-emerald-400">
                    Got it: {progress.gotIt}
                  </span>
                  <span className="text-amber-400">
                    Review again: {progress.reviewAgain}
                  </span>
                </div>
              </div>

              {/* 3D Perspective Card */}
              <div
                onClick={() => setFlipped((prev) => !prev)}
                className="cursor-pointer select-none"
                style={{ perspective: "1000px" }}
              >
                <div
                  className="relative h-[260px] w-full transition-transform duration-500"
                  style={{
                    transformStyle: "preserve-3d",
                    transform: flipped ? "rotateY(180deg)" : "rotateY(0deg)",
                  }}
                >
                  {/* Front */}
                  <div
                    className="absolute inset-0 flex flex-col justify-between rounded-3xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] p-6 shadow-xl"
                    style={{ backfaceVisibility: "hidden" }}
                  >
                    <span className="text-[11px] font-medium uppercase tracking-wider text-[var(--text-muted)]">
                      Prompt · Click or press Space to flip
                    </span>
                    <p className="font-serif-display text-xl sm:text-2xl text-center text-[var(--text-primary)] leading-snug px-4">
                      {activeCard.front}
                    </p>
                    <div className="flex justify-end text-[11px] text-[var(--text-muted)]">
                      <span>{activeCard.file_name}</span>
                    </div>
                  </div>

                  {/* Back */}
                  <div
                    className="absolute inset-0 flex flex-col justify-between rounded-3xl border border-[var(--accent-blue)]/40 bg-[var(--bg-sidebar)] p-6 shadow-xl"
                    style={{
                      backfaceVisibility: "hidden",
                      transform: "rotateY(180deg)",
                    }}
                  >
                    <span className="text-[11px] font-medium uppercase tracking-wider text-[var(--accent-blue)]">
                      Answer
                    </span>
                    <p className="text-[15px] leading-relaxed text-[var(--text-primary)] text-center px-4 overflow-y-auto">
                      {activeCard.back}
                    </p>
                    <div className="flex justify-end">
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onOpenPdfTarget({
                            doc_id: activeCard.doc_id,
                            file_name: activeCard.file_name,
                            page_number: activeCard.page_number,
                            highlight_snippet: activeCard.back,
                          });
                        }}
                        className="inline-flex items-center gap-1.5 rounded-full border border-[var(--border-pill)] bg-[var(--bg-pill)] px-2.5 py-0.5 text-[11px] text-[var(--text-pill)] hover:border-[var(--border-pill-hover)] hover:text-[var(--text-pill-hover)] transition-colors cursor-pointer"
                      >
                        <FileText className="h-3 w-3 opacity-75" />
                        <span>
                          Fetched from {activeCard.file_name} · p.{" "}
                          {activeCard.page_number}
                        </span>
                      </button>
                    </div>
                  </div>
                </div>
              </div>

              {/* Navigation & Study Progress Controls */}
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={currentIndex === 0}
                    onClick={() => {
                      setFlipped(false);
                      setCurrentIndex((prev) => Math.max(0, prev - 1));
                    }}
                    className="inline-flex items-center gap-1 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs text-[var(--text-primary)] hover:bg-[var(--bg-surface-hover)] disabled:opacity-35 cursor-pointer"
                  >
                    <ArrowLeft className="h-3.5 w-3.5" />
                    <span>Prev</span>
                  </button>
                  <button
                    type="button"
                    disabled={currentIndex >= cards.length - 1}
                    onClick={() => {
                      setFlipped(false);
                      setCurrentIndex((prev) =>
                        Math.min(cards.length - 1, prev + 1)
                      );
                    }}
                    className="inline-flex items-center gap-1 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs text-[var(--text-primary)] hover:bg-[var(--bg-surface-hover)] disabled:opacity-35 cursor-pointer"
                  >
                    <span>Next</span>
                    <ArrowRight className="h-3.5 w-3.5" />
                  </button>
                </div>

                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => markCard("review_again")}
                    className="inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs font-medium hover:opacity-90 cursor-pointer"
                    style={{
                      backgroundColor: "var(--badge-warn-bg)",
                      borderColor: "var(--badge-warn-border)",
                      color: "var(--badge-warn-text)",
                    }}
                  >
                    <RotateCcw className="h-3.5 w-3.5" />
                    <span>Review again</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => markCard("got_it")}
                    className="inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs font-medium hover:opacity-90 cursor-pointer"
                    style={{
                      backgroundColor: "var(--badge-success-bg)",
                      borderColor: "var(--badge-success-border)",
                      color: "var(--badge-success-text)",
                    }}
                  >
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    <span>Got it</span>
                  </button>
                </div>
              </div>
            </div>
          ) : !isGenerating ? (
            <div className="rounded-3xl border border-dashed border-[var(--border-subtle)] bg-[var(--bg-surface)]/40 p-10 text-center">
              <Layers className="mx-auto h-8 w-8 text-[#3B82F6]/70 mb-2" />
              <p className="text-sm font-medium text-[var(--text-primary)]">
                Ready to build a study deck
              </p>
              <p className="mt-1 text-xs text-[var(--text-muted)]">
                Choose a subject or topic above and click Generate, or click &ldquo;Make Flashcards&rdquo; below any chat reply.
              </p>
            </div>
          ) : null}

          {/* Topic Connections Graph List */}
          {topicLinks.length > 0 && (
            <section className="space-y-3 pt-2">
              <div className="flex items-center gap-2">
                <GitBranch className="h-4 w-4 text-[#60A5FA]" />
                <h2 className="font-serif-display text-lg font-normal text-[var(--text-primary)]">
                  Topic Connections
                </h2>
              </div>

              <div className="space-y-2.5">
                {topicLinks.map((link, idx) => (
                  <div
                    key={`${link.from_topic}-${link.to_topic}-${idx}`}
                    className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-surface)]/80 p-3.5 space-y-1.5"
                  >
                    <div className="flex flex-wrap items-center gap-2 text-xs">
                      <button
                        type="button"
                        onClick={() =>
                          onOpenPdfTarget({
                            doc_id: link.from_doc_id,
                            file_name: link.from_file,
                            page_number: link.from_page,
                            highlight_snippet: link.explanation,
                          })
                        }
                        title={`${link.from_file} · p. ${link.from_page}`}
                        className="inline-flex items-center gap-1 rounded-full border border-[var(--border-pill)] bg-[var(--bg-pill)] px-2.5 py-0.5 font-medium text-[var(--text-pill)] hover:border-[var(--border-pill-hover)] hover:text-[var(--text-pill-hover)] transition-colors cursor-pointer"
                      >
                        <span>{link.from_topic}</span>
                        <span className="opacity-75">
                          [p. {link.from_page}]
                        </span>
                      </button>

                      <span className="font-mono-code text-[11px] text-[var(--accent-blue)]">
                        --{link.relation}--&gt;
                      </span>

                      <button
                        type="button"
                        onClick={() =>
                          onOpenPdfTarget({
                            doc_id: link.to_doc_id,
                            file_name: link.to_file,
                            page_number: link.to_page,
                            highlight_snippet: link.explanation,
                          })
                        }
                        title={`${link.to_file} · p. ${link.to_page}`}
                        className="inline-flex items-center gap-1 rounded-full border border-[var(--border-pill)] bg-[var(--bg-pill)] px-2.5 py-0.5 font-medium text-[var(--text-pill)] hover:border-[var(--border-pill-hover)] hover:text-[var(--text-pill-hover)] transition-colors cursor-pointer"
                      >
                        <span>{link.to_topic}</span>
                        <span className="opacity-75">
                          [p. {link.to_page}]
                        </span>
                      </button>
                    </div>

                    {link.explanation && (
                      <p className="text-xs leading-relaxed text-[var(--text-muted)]">
                        {link.explanation}
                      </p>
                    )}
                  </div>
                ))}
              </div>
            </section>
          )}
        </div>
      </div>
    </main>
  );
}
