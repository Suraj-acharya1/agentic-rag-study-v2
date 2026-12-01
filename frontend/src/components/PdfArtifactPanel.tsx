"use client";

import React, { useEffect, useMemo, useState } from "react";
import {
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  FileText,
  X,
} from "lucide-react";
import { API_BASE_URL } from "@/lib/api";
import type { ActivePdfTarget, DocumentItem } from "@/types/rag";

interface PdfArtifactPanelProps {
  target: ActivePdfTarget | null;
  documents: DocumentItem[];
  activeSubject?: string | null;
  onSelectDocument: (target: ActivePdfTarget) => void;
  onClose: () => void;
}

export function PdfArtifactPanel({
  target,
  documents,
  activeSubject,
  onSelectDocument,
  onClose,
}: PdfArtifactPanelProps) {
  const defaultDoc = useMemo(() => {
    if (documents.length === 0) return null;
    if (activeSubject) {
      const inSubject = documents.find((d) => d.subject === activeSubject);
      if (inSubject) return inSubject;
    }
    return documents[0];
  }, [documents, activeSubject]);

  const effectiveTarget: ActivePdfTarget | null = useMemo(() => {
    if (target) return target;
    if (!defaultDoc) return null;
    return {
      doc_id: defaultDoc.doc_id,
      file_name: defaultDoc.file_name,
      page_number: 1,
      subject: defaultDoc.subject,
    };
  }, [target, defaultDoc]);

  const activeDocRecord = useMemo(() => {
    if (!effectiveTarget) return null;
    return documents.find((d) => d.doc_id === effectiveTarget.doc_id) || null;
  }, [documents, effectiveTarget]);

  const [pageNumber, setPageNumber] = useState<number>(
    effectiveTarget?.page_number || 1
  );
  const [pageInput, setPageInput] = useState<string>(
    String(effectiveTarget?.page_number || 1)
  );

  // Sync parent state when auto-selecting a PDF on panel open or upload
  useEffect(() => {
    if (!target && defaultDoc) {
      onSelectDocument({
        doc_id: defaultDoc.doc_id,
        file_name: defaultDoc.file_name,
        page_number: 1,
        subject: defaultDoc.subject,
      });
    }
  }, [target, defaultDoc, onSelectDocument]);

  const targetDocId = effectiveTarget?.doc_id;
  const targetPage = effectiveTarget?.page_number;

  useEffect(() => {
    if (targetDocId && targetPage) {
      setPageNumber(targetPage);
      setPageInput(String(targetPage));
    }
  }, [targetDocId, targetPage]);

  const totalPages = activeDocRecord?.page_count || 0;

  const goToPage = (next: number) => {
    const clamped = Math.max(
      1,
      totalPages > 0 ? Math.min(totalPages, next) : next
    );
    setPageNumber(clamped);
    setPageInput(String(clamped));
  };

  const handlePageSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const parsed = Number(pageInput);
    if (Number.isFinite(parsed) && parsed >= 1) {
      goToPage(Math.floor(parsed));
    } else {
      setPageInput(String(pageNumber));
    }
  };

  const iframeSrc = effectiveTarget
    ? `${API_BASE_URL}/pdf/${encodeURIComponent(effectiveTarget.doc_id)}#page=${pageNumber}`
    : null;

  return (
    <aside className="flex h-full w-[44%] min-w-[360px] max-w-[680px] shrink-0 flex-col border-l border-[var(--border-subtle)] bg-[var(--bg-sidebar)]">
      {/* Header with PDF Switcher */}
      <div className="flex items-center justify-between gap-2 border-b border-[var(--border-subtle)] px-3.5 py-2.5">
        <div className="flex min-w-0 items-center gap-2">
          <FileText className="h-4 w-4 shrink-0 text-[#D97757]" />
          {documents.length > 0 ? (
            <select
              value={effectiveTarget?.doc_id || ""}
              onChange={(e) => {
                const chosen = documents.find((d) => d.doc_id === e.target.value);
                if (chosen) {
                  onSelectDocument({
                    doc_id: chosen.doc_id,
                    file_name: chosen.file_name,
                    page_number: 1,
                    subject: chosen.subject,
                  });
                }
              }}
              className="max-w-[260px] truncate rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-surface)] px-2 py-1 text-xs font-medium text-[var(--text-primary)] focus:border-[#3B82F6] focus:outline-none"
            >
              {documents.map((doc) => (
                <option key={doc.doc_id} value={doc.doc_id}>
                  {doc.file_name} ({doc.subject})
                </option>
              ))}
            </select>
          ) : (
            <span className="truncate text-xs font-medium text-[var(--text-primary)]">
              {effectiveTarget?.file_name || "PDF Viewer"}
            </span>
          )}
        </div>

        <div className="flex items-center gap-1">
          {iframeSrc && (
            <a
              href={iframeSrc}
              target="_blank"
              rel="noreferrer"
              title="Open PDF in new tab"
              className="rounded-lg p-1.5 text-[var(--text-muted)] hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)] transition-colors"
            >
              <ExternalLink className="h-3.5 w-3.5" />
            </a>
          )}
          <button
            type="button"
            onClick={onClose}
            aria-label="Close PDF viewer"
            className="rounded-lg p-1.5 text-[var(--text-muted)] hover:bg-[var(--bg-surface-hover)] hover:text-[var(--text-primary)] transition-colors cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      </div>

      {/* Page Navigation Bar */}
      {effectiveTarget && (
        <div className="flex items-center justify-between border-b border-[var(--border-subtle)] bg-[var(--bg-surface)]/50 px-3.5 py-2 text-xs">
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              disabled={pageNumber <= 1}
              onClick={() => goToPage(pageNumber - 1)}
              className="rounded-lg border border-[var(--border-subtle)] p-1 text-[var(--text-primary)] hover:bg-[var(--bg-surface-hover)] disabled:opacity-35 cursor-pointer"
            >
              <ChevronLeft className="h-3.5 w-3.5" />
            </button>
            <form onSubmit={handlePageSubmit} className="flex items-center gap-1">
              <input
                type="text"
                value={pageInput}
                onChange={(e) => setPageInput(e.target.value)}
                onBlur={handlePageSubmit}
                className="w-11 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-canvas)] px-1.5 py-0.5 text-center text-xs text-[var(--text-primary)] focus:border-[#3B82F6] focus:outline-none"
              />
              <span className="text-[var(--text-muted)]">
                / {totalPages || "—"}
              </span>
            </form>
            <button
              type="button"
              disabled={totalPages > 0 && pageNumber >= totalPages}
              onClick={() => goToPage(pageNumber + 1)}
              className="rounded-lg border border-[var(--border-subtle)] p-1 text-[var(--text-primary)] hover:bg-[var(--bg-surface-hover)] disabled:opacity-35 cursor-pointer"
            >
              <ChevronRight className="h-3.5 w-3.5" />
            </button>
          </div>

          {effectiveTarget.subject && (
            <span className="rounded-full bg-[#3B82F6]/15 px-2.5 py-0.5 text-[11px] font-medium text-[#3B82F6]">
              {effectiveTarget.subject}
            </span>
          )}
        </div>
      )}

      {/* Optional snippet banner */}
      {effectiveTarget?.highlight_snippet && (
        <div className="border-b border-[var(--border-subtle)] bg-[#D97757]/8 px-3.5 py-2 text-[11px] leading-relaxed text-[var(--text-muted)]">
          <span className="font-medium text-[#D97757]">Cited excerpt: </span>
          <span className="line-clamp-2">{effectiveTarget.highlight_snippet}</span>
        </div>
      )}

      {/* Native Browser PDF Iframe */}
      <div className="flex flex-1 flex-col overflow-hidden bg-[var(--bg-canvas)]">
        {!iframeSrc || !effectiveTarget ? (
          <div className="flex flex-1 flex-col items-center justify-center text-center px-6">
            <FileText className="h-10 w-10 text-[var(--text-muted)]/50 mb-3" />
            <p className="text-sm font-medium text-[var(--text-primary)]">
              No PDF uploaded yet
            </p>
            <p className="mt-1 text-xs text-[var(--text-muted)]">
              Upload a PDF via the + menu or PDF Library to view it here.
            </p>
          </div>
        ) : (
          <iframe
            key={`${effectiveTarget.doc_id}-${pageNumber}`}
            src={iframeSrc}
            title={effectiveTarget.file_name}
            className="h-full w-full flex-1 border-0 bg-white"
          />
        )}
      </div>
    </aside>
  );
}
