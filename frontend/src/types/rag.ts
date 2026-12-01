export type LLMMode = "auto" | "cloud" | "offline";
export type ProviderPreference = "auto" | "groq" | "gemini" | "ollama";
export type StudyMode = "study" | "exam" | "eli5";
export type ThemeMode = "dark" | "light";

export interface AuthUser {
  user_id: string;
  email: string;
  display_name: string;
  created_at?: string;
}

export interface AuthSessionResponse {
  access_token: string;
  token_type: string;
  user: AuthUser;
}

export interface DocumentItem {
  doc_id: string;
  file_name: string;
  subject: string;
  page_count: number;
  scanned_pages: number[];
  ocr_pages: number[];
  warnings: string[];
  created_at: string;
}

export interface UploadResponse {
  doc_id: string;
  file_name: string;
  subject: string;
  page_count: number;
  parent_chunks_count: number;
  child_chunks_count: number;
  scanned_pages: number[];
  ocr_pages: number[];
  warnings: string[];
}

export interface UploadJobStatus {
  job_id: string;
  doc_id: string;
  file_name: string;
  subject: string;
  status:
    | "queued"
    | "parsing"
    | "chunking"
    | "indexing"
    | "completed"
    | "failed";
  stage: string;
  progress: number;
  result?: UploadResponse | null;
  error?: string | null;
}

export interface SubjectCountItem {
  subject: string;
  document_count: number;
  total_pages: number;
  chat_count: number;
  pinned: boolean;
}

export interface WeakAreaItem {
  subject: string;
  topic: string;
  review_again_count: number;
  mastered_count: number;
  low_quiz_count: number;
  priority: number;
}

export interface EvaluationMetrics {
  avg_citation_confidence: number;
  groundedness_rate: number;
  total_answers: number;
  thumbs_up: number;
  thumbs_down: number;
  feedback_total: number;
}

export interface DashboardSummary {
  user: AuthUser;
  subjects: SubjectCountItem[];
  streak_days: number;
  total_active_days: number;
  cards_mastered: number;
  cards_review_again: number;
  quizzes_scored: number;
  avg_quiz_score: number | null;
  weak_areas: WeakAreaItem[];
  evaluation: EvaluationMetrics;
}

export interface DocumentPageItem {
  page_number: number;
  heading: string;
  content: string;
}

export interface DocumentPagesResponse {
  doc_id: string;
  file_name: string;
  subject: string;
  page_count: number;
  pages: DocumentPageItem[];
}

export interface SearchHit {
  child_id: string;
  parent_id: string;
  doc_id: string;
  subject: string;
  file_name: string;
  page_number: number;
  page_numbers: number[];
  heading: string;
  rrf_score: number;
  dense_score: number | null;
  bm25_score: number | null;
  dense_rank: number | null;
  bm25_rank: number | null;
  child_text: string;
  parent_text: string;
}

export interface SearchTestResponse {
  query: string;
  total_results: number;
  results: SearchHit[];
}

export interface HealthResponse {
  status: string;
  documents_count: number;
  parent_chunks_count: number;
  child_chunks_count: number;
  qdrant_ready: boolean;
  embedding_model: string;
  enable_reranker: boolean;
  reranker_model: string;
  llm_mode: string;
  providers: {
    groq_configured: boolean;
    gemini_configured: boolean;
    ollama_host: string;
  };
}

export interface CitationItem {
  source_id: number;
  doc_id: string;
  file_name: string;
  subject: string;
  page_number: number;
  page_numbers: number[];
  section_heading: string;
  parent_id: string;
  child_id: string;
  rerank_score: number;
  snippet: string;
}

export interface SavedCitation extends CitationItem {
  id: string;
  saved_at: string;
  query?: string;
}

export interface TraceStep {
  node: string;
  contextualized?: boolean;
  allow_external?: boolean;
  rewritten_query?: string;
  target_subject?: string;
  sub_queries?: string[];
  candidates_count?: number;
  passages_count?: number;
  fast_full_doc?: boolean;
  concepts?: string[];
  is_relevant?: boolean;
  reason?: string;
  retry_count?: number;
  rewritten_queries?: string[];
  model?: string | null;
  citations_count?: number;
}

export interface ChatHistoryItem {
  role: "user" | "assistant";
  content: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  created_at: string;
  traces?: TraceStep[];
  citations?: CitationItem[];
  model?: string | null;
  retries?: number;
  rating?: 1 | -1 | null;
  isStreaming?: boolean;
  error?: string;
}

export interface ChatThread {
  id: string;
  title: string;
  subject: string | null;
  pinned?: boolean;
  created_at: string;
  updated_at: string;
  messages: ChatMessage[];
}

export interface SharePayload {
  share_id: string;
  title: string;
  subject: string | null;
  messages: ChatMessage[];
  created_at: string;
}

export interface UploadedAttachment {
  doc_id: string;
  file_name: string;
  subject: string;
  page_count: number;
}

export interface ToastNotification {
  id: string;
  message: string;
  variant: "success" | "error" | "info";
}

export type FlashcardDifficulty = "Easy" | "Medium" | "Hard";

export interface FlashcardItem {
  id: string;
  front: string;
  back: string;
  doc_id: string;
  file_name: string;
  page_number: number;
  difficulty: FlashcardDifficulty;
}

export interface TopicLinkItem {
  from_topic: string;
  from_file: string;
  from_page: number;
  from_doc_id: string;
  relation: string;
  to_topic: string;
  to_file: string;
  to_page: number;
  to_doc_id: string;
  explanation: string;
}

export interface FlashcardsResponse {
  cards: FlashcardItem[];
  topic_links: TopicLinkItem[];
}

export interface ActivePdfTarget {
  doc_id: string;
  file_name: string;
  page_number: number;
  subject?: string;
  highlight_snippet?: string;
}

export interface UserPreferences {
  theme: ThemeMode;
  showReasoning: boolean;
  strictGrounding: boolean;
  offlineMode: boolean;
  provider: ProviderPreference;
  studyMode: StudyMode;
}
