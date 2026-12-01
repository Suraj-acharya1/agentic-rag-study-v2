import type {
  ChatThread,
  SavedCitation,
  UserPreferences,
} from "@/types/rag";

const CHATS_KEY = "studyrag_chats_v1";
const SUBJECTS_KEY = "studyrag_custom_subjects_v1";
const PINNED_SUBJECTS_KEY = "studyrag_pinned_subjects_v1";
const CITATIONS_KEY = "studyrag_saved_citations_v1";
const PREFS_KEY = "studyrag_prefs_v1";

export const DEFAULT_PREFERENCES: UserPreferences = {
  theme: "dark",
  showReasoning: true,
  strictGrounding: true,
  offlineMode: false,
  provider: "auto",
  studyMode: "study",
};

function readJson<T>(key: string, fallback: T): T {
  if (typeof window === "undefined") return fallback;
  try {
    const raw = window.localStorage.getItem(key);
    if (!raw) return fallback;
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

function writeJson<T>(key: string, value: T): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // ignore storage quota errors
  }
}

export function loadChats(): ChatThread[] {
  return readJson<ChatThread[]>(CHATS_KEY, []);
}

export function saveChats(chats: ChatThread[]): void {
  writeJson(CHATS_KEY, chats);
}

export function loadCustomSubjects(): string[] {
  return readJson<string[]>(SUBJECTS_KEY, []);
}

export function saveCustomSubjects(subjects: string[]): void {
  writeJson(SUBJECTS_KEY, subjects);
}

export function loadPinnedSubjects(): string[] {
  return readJson<string[]>(PINNED_SUBJECTS_KEY, []);
}

export function savePinnedSubjects(subjects: string[]): void {
  writeJson(PINNED_SUBJECTS_KEY, subjects);
}

export function loadSavedCitations(): SavedCitation[] {
  return readJson<SavedCitation[]>(CITATIONS_KEY, []);
}

export function saveSavedCitations(citations: SavedCitation[]): void {
  writeJson(CITATIONS_KEY, citations);
}

export function loadPreferences(): UserPreferences {
  const stored = readJson<Partial<UserPreferences>>(PREFS_KEY, {});
  return { ...DEFAULT_PREFERENCES, ...stored };
}

export function savePreferences(prefs: UserPreferences): void {
  writeJson(PREFS_KEY, prefs);
}
