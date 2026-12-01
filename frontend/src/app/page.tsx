"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Sidebar, type WorkspaceModalKind } from "@/components/Sidebar";
import { ChatWorkspace } from "@/components/ChatWorkspace";
import { FlashcardsView } from "@/components/FlashcardsView";
import { PdfArtifactPanel } from "@/components/PdfArtifactPanel";
import { WorkspaceModals } from "@/components/WorkspaceModals";
import {
  deleteDocument,
  fetchDocuments,
  fetchHealth,
  generateFlashcards,
  renameSubject,
  streamChat,
  uploadPdf,
} from "@/lib/api";
import {
  DEFAULT_PREFERENCES,
  loadChats,
  loadCustomSubjects,
  loadPinnedSubjects,
  loadPreferences,
  loadSavedCitations,
  saveChats,
  saveCustomSubjects,
  savePinnedSubjects,
  savePreferences,
  saveSavedCitations,
} from "@/lib/storage";
import type {
  ActivePdfTarget,
  ChatMessage,
  ChatThread,
  CitationItem,
  DocumentItem,
  FlashcardItem,
  HealthResponse,
  SavedCitation,
  ToastNotification,
  TopicLinkItem,
  UserPreferences,
} from "@/types/rag";

function createId(): string {
  if (typeof crypto !== "undefined" && crypto.randomUUID) {
    return crypto.randomUUID();
  }
  return `${Date.now()}-${Math.random().toString(36).slice(2, 9)}`;
}

export default function HomePage() {
  const [hydrated, setHydrated] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [chats, setChats] = useState<ChatThread[]>([]);
  const [activeChatId, setActiveChatId] = useState<string | null>(null);
  const [customSubjects, setCustomSubjects] = useState<string[]>([]);
  const [pinnedSubjects, setPinnedSubjects] = useState<string[]>([]);
  const [activeSubject, setActiveSubject] = useState<string | null>(null);
  const [savedCitations, setSavedCitations] = useState<SavedCitation[]>([]);
  const [preferences, setPreferences] =
    useState<UserPreferences>(DEFAULT_PREFERENCES);

  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [activeModal, setActiveModal] = useState<WorkspaceModalKind>(null);
  const [isPdfPanelOpen, setIsPdfPanelOpen] = useState(false);
  const [activePdfTarget, setActivePdfTarget] =
    useState<ActivePdfTarget | null>(null);

  const [input, setInput] = useState("");
  const [isStreaming, setIsStreaming] = useState(false);
  const [attachedDocs, setAttachedDocs] = useState<DocumentItem[]>([]);
  const [activeView, setActiveView] = useState<"chat" | "flashcards">("chat");
  const [flashcardCards, setFlashcardCards] = useState<FlashcardItem[]>([]);
  const [flashcardLinks, setFlashcardLinks] = useState<TopicLinkItem[]>([]);
  const [flashcardGenerating, setFlashcardGenerating] = useState(false);
  const [flashcardError, setFlashcardError] = useState<string | null>(null);
  const [flashcardSubject, setFlashcardSubject] = useState<string>("all");
  const [flashcardTopic, setFlashcardTopic] = useState<string>("");
  const [flashcardCount, setFlashcardCount] = useState<number>(8);
  const [flashcardDocIds, setFlashcardDocIds] = useState<string[]>([]);
  const [toast, setToast] = useState<ToastNotification | null>(null);
  const toastTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const showToast = useCallback(
    (message: string, variant: ToastNotification["variant"] = "success") => {
      if (toastTimerRef.current) {
        clearTimeout(toastTimerRef.current);
      }
      setToast({ id: createId(), message, variant });
      toastTimerRef.current = setTimeout(() => {
        setToast(null);
      }, 4000);
    },
    []
  );

  const refreshBackendData = useCallback(async () => {
    try {
      const [docs, healthData] = await Promise.all([
        fetchDocuments(),
        fetchHealth(),
      ]);
      setDocuments(docs);
      setHealth(healthData);
    } catch {
      try {
        const healthData = await fetchHealth();
        setHealth(healthData);
      } catch {
        setHealth(null);
      }
    }
  }, []);

  useEffect(() => {
    const storedChats = loadChats();
    setChats(storedChats);
    setCustomSubjects(loadCustomSubjects());
    setPinnedSubjects(loadPinnedSubjects());
    setSavedCitations(loadSavedCitations());
    setPreferences(loadPreferences());
    setHydrated(true);
    void refreshBackendData();
  }, [refreshBackendData]);

  useEffect(() => {
    if (!hydrated) return;
    document.documentElement.setAttribute("data-theme", preferences.theme);
    savePreferences(preferences);
  }, [preferences, hydrated]);

  useEffect(() => {
    if (!hydrated) return;
    saveChats(chats);
  }, [chats, hydrated]);

  useEffect(() => {
    if (!hydrated) return;
    saveCustomSubjects(customSubjects);
  }, [customSubjects, hydrated]);

  useEffect(() => {
    if (!hydrated) return;
    savePinnedSubjects(pinnedSubjects);
  }, [pinnedSubjects, hydrated]);

  useEffect(() => {
    if (!hydrated) return;
    saveSavedCitations(savedCitations);
  }, [savedCitations, hydrated]);

  const allSubjects = useMemo(() => {
    const set = new Set<string>(customSubjects);
    for (const d of documents) {
      set.add(d.subject);
    }
    return Array.from(set).sort((a, b) => a.localeCompare(b));
  }, [documents, customSubjects]);

  const activeChat = useMemo(
    () => chats.find((c) => c.id === activeChatId) || null,
    [chats, activeChatId]
  );

  const handleUpdatePreferences = (patch: Partial<UserPreferences>) => {
    setPreferences((prev) => ({ ...prev, ...patch }));
  };

  const handleNewChat = () => {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
      setIsStreaming(false);
    }
    setActiveChatId(null);
    setActiveView("chat");
    setActiveModal(null);
  };

  const handleSelectChat = (chatId: string) => {
    setActiveChatId(chatId);
    setActiveView("chat");
    setActiveModal(null);
    const chosen = chats.find((c) => c.id === chatId);
    if (chosen) {
      setActiveSubject(chosen.subject);
    }
  };

  const handleDeleteChat = (chatId: string) => {
    setChats((prev) => prev.filter((c) => c.id !== chatId));
    if (activeChatId === chatId) {
      setActiveChatId(null);
    }
  };

  const handleTogglePinChat = (chatId: string) => {
    setChats((prev) =>
      prev.map((c) => (c.id === chatId ? { ...c, pinned: !c.pinned } : c))
    );
  };

  const handleRenameChat = (chatId: string, nextTitle: string) => {
    setChats((prev) =>
      prev.map((c) => (c.id === chatId ? { ...c, title: nextTitle } : c))
    );
  };

  const handleShareChat = async (chatId: string) => {
    const chat = chats.find((c) => c.id === chatId);
    if (!chat) return;
    const lines: string[] = [
      `# ${chat.title}${chat.subject ? ` (${chat.subject})` : ""}`,
      "",
    ];
    for (const msg of chat.messages) {
      lines.push(
        msg.role === "user" ? `**User:** ${msg.content}` : `**Assistant:**\n${msg.content}`
      );
      if (msg.citations && msg.citations.length > 0) {
        lines.push(
          "Sources: " +
            msg.citations
              .map((c) => `[${c.source_id}] ${c.file_name} (p. ${c.page_number})`)
              .join(", ")
        );
      }
      lines.push("");
    }
    try {
      await navigator.clipboard.writeText(lines.join("\n"));
      showToast("Copied conversation to clipboard", "info");
    } catch {
      showToast("Could not access clipboard", "error");
    }
  };

  const handleAddSubject = (subject: string) => {
    setCustomSubjects((prev) =>
      prev.includes(subject) ? prev : [...prev, subject]
    );
    setActiveSubject(subject);
  };

  const handleTogglePinSubject = (subject: string) => {
    setPinnedSubjects((prev) =>
      prev.includes(subject)
        ? prev.filter((s) => s !== subject)
        : [...prev, subject]
    );
  };

  const handleRenameSubject = async (oldSubject: string, newSubject: string) => {
    try {
      await renameSubject(oldSubject, newSubject);
      setCustomSubjects((prev) => {
        const filtered = prev.filter((s) => s !== oldSubject);
        return filtered.includes(newSubject)
          ? filtered
          : [...filtered, newSubject];
      });
      setPinnedSubjects((prev) =>
        prev.map((s) => (s === oldSubject ? newSubject : s))
      );
      if (activeSubject === oldSubject) {
        setActiveSubject(newSubject);
      }
      setChats((prev) =>
        prev.map((c) =>
          c.subject === oldSubject ? { ...c, subject: newSubject } : c
        )
      );
      if (activePdfTarget?.subject === oldSubject) {
        setActivePdfTarget({ ...activePdfTarget, subject: newSubject });
      }
      await refreshBackendData();
      showToast(`Renamed subject to ${newSubject}`, "success");
    } catch (err) {
      showToast(
        err instanceof Error ? err.message : "Failed to rename subject",
        "error"
      );
    }
  };

  const handleShareSubject = async (subject: string) => {
    const matchingDocs = documents.filter((d) => d.subject === subject);
    const lines = [
      `Subject: ${subject}`,
      matchingDocs.length === 0
        ? "No PDFs indexed yet."
        : matchingDocs
            .map((d) => `- ${d.file_name} (${d.page_count} pages)`)
            .join("\n"),
    ];
    try {
      await navigator.clipboard.writeText(lines.join("\n"));
      showToast(`Copied ${subject} summary`, "info");
    } catch {
      showToast("Could not access clipboard", "error");
    }
  };

  const handleDeleteSubject = async (subject: string) => {
    const matchingDocs = documents.filter((d) => d.subject === subject);
    try {
      for (const doc of matchingDocs) {
        await deleteDocument(doc.doc_id);
        if (activePdfTarget?.doc_id === doc.doc_id) {
          setActivePdfTarget(null);
        }
      }
      const deletedSet = new Set(matchingDocs.map((d) => d.doc_id));
      setAttachedDocs((prev) => prev.filter((d) => !deletedSet.has(d.doc_id)));
      setCustomSubjects((prev) => prev.filter((s) => s !== subject));
      setPinnedSubjects((prev) => prev.filter((s) => s !== subject));
      if (activeSubject === subject) {
        setActiveSubject(null);
      }
      await refreshBackendData();
      showToast(
        matchingDocs.length > 0
          ? `Deleted ${subject} (${matchingDocs.length} PDF${matchingDocs.length > 1 ? "s" : ""})`
          : `Removed subject ${subject}`,
        "success"
      );
    } catch (err) {
      showToast(
        err instanceof Error ? err.message : "Failed to delete subject",
        "error"
      );
    }
  };

  const handleUploadFiles = async (files: FileList, subject: string) => {
    const fileArray = Array.from(files);
    if (fileArray.length === 0) return;

    showToast(
      fileArray.length === 1
        ? `Uploading ${fileArray[0].name}…`
        : `Uploading ${fileArray.length} PDFs…`,
      "info"
    );

    let uploadedDocs;
    try {
      uploadedDocs = await Promise.all(
        fileArray.map((file) => uploadPdf(file, subject))
      );
    } catch (err) {
      showToast(
        err instanceof Error ? err.message : "Failed to upload PDF",
        "error"
      );
      throw err;
    }
    if (!customSubjects.includes(subject)) {
      setCustomSubjects((prev) => [...prev, subject]);
    }
    await refreshBackendData();

    const nowIso = new Date().toISOString();
    const uploadedAsItems: DocumentItem[] = uploadedDocs.map((u) => ({
      doc_id: u.doc_id,
      file_name: u.file_name,
      subject: u.subject,
      page_count: u.page_count,
      scanned_pages: u.scanned_pages,
      ocr_pages: u.ocr_pages,
      warnings: u.warnings,
      created_at: nowIso,
    }));

    setAttachedDocs((prev) => {
      const existing = new Set(prev.map((d) => d.doc_id));
      return [
        ...prev,
        ...uploadedAsItems.filter((d) => !existing.has(d.doc_id)),
      ];
    });

    const lastUploaded = uploadedDocs[uploadedDocs.length - 1];
    if (lastUploaded) {
      const target: ActivePdfTarget = {
        doc_id: lastUploaded.doc_id,
        file_name: lastUploaded.file_name,
        page_number: 1,
        subject: lastUploaded.subject,
      };
      setActivePdfTarget(target);
      setIsPdfPanelOpen(true);

      const totalPages = uploadedDocs.reduce(
        (acc, item) => acc + item.page_count,
        0
      );
      showToast(
        uploadedDocs.length === 1
          ? `Uploaded ${lastUploaded.file_name} · ${lastUploaded.page_count} pages`
          : `Uploaded ${uploadedDocs.length} PDFs cleanly · ${totalPages} pages`,
        "success"
      );
    }
  };

  const handleDeleteDocument = async (docId: string) => {
    await deleteDocument(docId);
    setAttachedDocs((prev) => prev.filter((d) => d.doc_id !== docId));
    if (activePdfTarget?.doc_id === docId) {
      setActivePdfTarget(null);
    }
    await refreshBackendData();
  };

  const handleOpenCitation = (cit: CitationItem) => {
    setActivePdfTarget({
      doc_id: cit.doc_id,
      file_name: cit.file_name,
      page_number: cit.page_number,
      subject: cit.subject,
      highlight_snippet: cit.snippet,
    });
    setIsPdfPanelOpen(true);
  };

  const handleToggleBookmark = (cit: CitationItem, query?: string) => {
    const key = `${cit.doc_id}:${cit.page_number}:${cit.child_id}`;
    setSavedCitations((prev) => {
      const exists = prev.some(
        (item) => `${item.doc_id}:${item.page_number}:${item.child_id}` === key
      );
      if (exists) {
        return prev.filter(
          (item) => `${item.doc_id}:${item.page_number}:${item.child_id}` !== key
        );
      }
      const next: SavedCitation = {
        ...cit,
        id: createId(),
        saved_at: new Date().toISOString(),
        query,
      };
      return [next, ...prev];
    });
  };

  const handleSend = async () => {
    const prompt = input.trim();
    if (!prompt || isStreaming) return;

    const now = new Date().toISOString();
    const userMsg: ChatMessage = {
      id: createId(),
      role: "user",
      content: prompt,
      created_at: now,
    };
    const assistantMsgId = createId();
    const assistantPlaceholder: ChatMessage = {
      id: assistantMsgId,
      role: "assistant",
      content: "",
      created_at: now,
      traces: [],
      citations: [],
      isStreaming: true,
    };

    let targetChatId = activeChatId;
    if (!targetChatId) {
      targetChatId = createId();
      const title =
        prompt.length > 44 ? `${prompt.slice(0, 41)}…` : prompt;
      const newThread: ChatThread = {
        id: targetChatId,
        title,
        subject: activeSubject,
        created_at: now,
        updated_at: now,
        messages: [userMsg, assistantPlaceholder],
      };
      setChats((prev) => [newThread, ...prev]);
      setActiveChatId(targetChatId);
    } else {
      setChats((prev) =>
        prev.map((c) =>
          c.id === targetChatId
            ? {
                ...c,
                subject: activeSubject,
                updated_at: now,
                messages: [...c.messages, userMsg, assistantPlaceholder],
              }
            : c
        )
      );
    }

    setInput("");
    setIsStreaming(true);

    const controller = new AbortController();
    abortRef.current = controller;

    const updateAssistant = (
      updater: (msg: ChatMessage) => ChatMessage
    ) => {
      setChats((prev) =>
        prev.map((chat) =>
          chat.id === targetChatId
            ? {
                ...chat,
                updated_at: new Date().toISOString(),
                messages: chat.messages.map((m) =>
                  m.id === assistantMsgId ? updater(m) : m
                ),
              }
            : chat
        )
      );
    };

    try {
      await streamChat(
        {
          message: prompt,
          subject: activeSubject,
          attached_doc_ids: attachedDocs.map((d) => d.doc_id),
          mode: preferences.offlineMode ? "offline" : "auto",
          provider: preferences.offlineMode ? "ollama" : preferences.provider,
          study_mode: preferences.studyMode,
          strict_grounding: preferences.strictGrounding,
        },
        {
          onTrace: (trace) => {
            updateAssistant((m) => ({
              ...m,
              traces: [...(m.traces || []), trace],
            }));
          },
          onToken: (token) => {
            updateAssistant((m) => ({
              ...m,
              content: m.content + token,
            }));
          },
          onCitations: (citations) => {
            updateAssistant((m) => ({
              ...m,
              citations,
            }));
          },
          onDone: (payload) => {
            updateAssistant((m) => ({
              ...m,
              content: m.content || payload.answer || "",
              model: payload.model,
              retries: payload.retries,
              isStreaming: false,
            }));
          },
          onError: (detail) => {
            updateAssistant((m) => ({
              ...m,
              error: detail,
              isStreaming: false,
            }));
          },
        },
        controller.signal
      );
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        updateAssistant((m) => ({
          ...m,
          error:
            err instanceof Error
              ? err.message
              : "Failed to reach streaming backend.",
          isStreaming: false,
        }));
      } else {
        updateAssistant((m) => ({ ...m, isStreaming: false }));
      }
    } finally {
      abortRef.current = null;
      setIsStreaming(false);
    }
  };

  const handleStop = () => {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
    setIsStreaming(false);
  };

  const runGenerateFlashcards = async (override?: {
    subject?: string;
    topic?: string;
    docIds?: string[];
    count?: number;
  }) => {
    const subjRaw =
      override?.subject !== undefined ? override.subject : flashcardSubject;
    const topicVal =
      override?.topic !== undefined ? override.topic : flashcardTopic;
    const docIdsVal =
      override?.docIds !== undefined ? override.docIds : flashcardDocIds;
    const countVal =
      override?.count !== undefined ? override.count : flashcardCount;

    setFlashcardGenerating(true);
    setFlashcardError(null);
    try {
      const res = await generateFlashcards({
        subject: subjRaw && subjRaw !== "all" ? subjRaw : null,
        doc_ids: docIdsVal.length > 0 ? docIdsVal : undefined,
        topic: topicVal.trim() || null,
        count: countVal,
        mode: preferences.offlineMode ? "offline" : "auto",
        provider: preferences.offlineMode ? "ollama" : preferences.provider,
      });
      setFlashcardCards(res.cards);
      setFlashcardLinks(res.topic_links);
    } catch (err) {
      setFlashcardError(
        err instanceof Error ? err.message : "Failed to generate flashcards."
      );
    } finally {
      setFlashcardGenerating(false);
    }
  };

  const handleMakeFlashcards = (topic?: string, citations?: CitationItem[]) => {
    const cleanTopic = (topic || "").trim().slice(0, 140);
    const derivedSubject =
      activeSubject ||
      (citations && citations[0]
        ? documents.find((d) => d.doc_id === citations[0].doc_id)?.subject
        : undefined) ||
      "all";
    const derivedDocIds =
      citations && citations.length > 0
        ? Array.from(new Set(citations.map((c) => c.doc_id).filter(Boolean)))
        : attachedDocs.map((d) => d.doc_id);

    setFlashcardSubject(derivedSubject);
    setFlashcardTopic(cleanTopic);
    setFlashcardDocIds(derivedDocIds);
    setActiveView("flashcards");

    void runGenerateFlashcards({
      subject: derivedSubject,
      topic: cleanTopic,
      docIds: derivedDocIds,
      count: flashcardCount,
    });
  };

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-[var(--bg-canvas)] text-[var(--text-primary)]">
      <Sidebar
        collapsed={sidebarCollapsed}
        onCollapse={() => setSidebarCollapsed(true)}
        activeView={activeView}
        onSelectView={(view) => {
          setActiveView(view);
          if (view === "flashcards") {
            setFlashcardDocIds(attachedDocs.map((d) => d.doc_id));
            if (activeSubject) {
              setFlashcardSubject(activeSubject);
            }
          }
        }}
        chats={chats}
        activeChatId={activeChatId}
        onSelectChat={handleSelectChat}
        onNewChat={handleNewChat}
        onDeleteChat={handleDeleteChat}
        onTogglePinChat={handleTogglePinChat}
        onRenameChat={handleRenameChat}
        onShareChat={(id) => void handleShareChat(id)}
        documents={documents}
        customSubjects={customSubjects}
        pinnedSubjects={pinnedSubjects}
        activeSubject={activeSubject}
        onSelectSubject={setActiveSubject}
        onAddSubject={handleAddSubject}
        onTogglePinSubject={handleTogglePinSubject}
        onRenameSubject={handleRenameSubject}
        onShareSubject={(subj) => void handleShareSubject(subj)}
        onDeleteSubject={handleDeleteSubject}
        savedCitationsCount={savedCitations.length}
        activeModal={activeModal}
        onOpenModal={setActiveModal}
        preferences={preferences}
        health={health}
      />

      {activeView === "flashcards" ? (
        <FlashcardsView
          sidebarCollapsed={sidebarCollapsed}
          onExpandSidebar={() => setSidebarCollapsed(false)}
          subjects={allSubjects}
          documents={documents}
          activeSubject={activeSubject}
          cards={flashcardCards}
          topicLinks={flashcardLinks}
          isGenerating={flashcardGenerating}
          error={flashcardError}
          selectedSubject={flashcardSubject}
          topicInput={flashcardTopic}
          cardCount={flashcardCount}
          onSelectedSubjectChange={(subj) => {
            setFlashcardSubject(subj);
            setFlashcardDocIds([]);
          }}
          onTopicInputChange={setFlashcardTopic}
          onCardCountChange={setFlashcardCount}
          onGenerate={() => void runGenerateFlashcards()}
          onBackToChat={() => setActiveView("chat")}
          onOpenPdfTarget={(target) => {
            setActivePdfTarget(target);
            setIsPdfPanelOpen(true);
          }}
        />
      ) : (
        <ChatWorkspace
          sidebarCollapsed={sidebarCollapsed}
          onExpandSidebar={() => setSidebarCollapsed(false)}
          messages={activeChat?.messages || []}
          input={input}
          onInputChange={setInput}
          onSend={handleSend}
          onStop={handleStop}
          isStreaming={isStreaming}
          subjects={allSubjects}
          activeSubject={activeSubject}
          onSelectSubject={setActiveSubject}
          documents={documents}
          preferences={preferences}
          onUpdatePreferences={handleUpdatePreferences}
          isPdfPanelOpen={isPdfPanelOpen}
          onTogglePdfPanel={() => setIsPdfPanelOpen((prev) => !prev)}
          onQuickUploadFiles={handleUploadFiles}
          attachedDocs={attachedDocs}
          onOpenAttachedDoc={(doc) => {
            setActivePdfTarget({
              doc_id: doc.doc_id,
              file_name: doc.file_name,
              page_number: 1,
              subject: doc.subject,
            });
            setIsPdfPanelOpen(true);
          }}
          onRemoveAttachedDoc={(docId) =>
            setAttachedDocs((prev) => prev.filter((d) => d.doc_id !== docId))
          }
          onOpenLibrary={() => setActiveModal("library")}
          onOpenCitation={handleOpenCitation}
          savedCitations={savedCitations}
          onToggleBookmark={handleToggleBookmark}
          onMakeFlashcards={handleMakeFlashcards}
          toast={toast}
        />
      )}

      {isPdfPanelOpen && (
        <PdfArtifactPanel
          target={activePdfTarget}
          documents={documents}
          activeSubject={activeSubject}
          onSelectDocument={setActivePdfTarget}
          onClose={() => setIsPdfPanelOpen(false)}
        />
      )}

      <WorkspaceModals
        activeModal={activeModal}
        onClose={() => setActiveModal(null)}
        documents={documents}
        subjects={allSubjects}
        onUploadFiles={handleUploadFiles}
        onDeleteDocument={handleDeleteDocument}
        onOpenPdfTarget={(target) => {
          setActivePdfTarget(target);
          setIsPdfPanelOpen(true);
        }}
        savedCitations={savedCitations}
        onRemoveSavedCitation={(id) =>
          setSavedCitations((prev) => prev.filter((item) => item.id !== id))
        }
        preferences={preferences}
        onUpdatePreferences={handleUpdatePreferences}
        health={health}
        onRefreshHealth={refreshBackendData}
      />
    </div>
  );
}
