from __future__ import annotations

import asyncio
import json
import logging
import sys
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, get_args, get_origin

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field


def _patch_pydantic_py390_literal() -> None:
    """
    Python 3.9.0 does not flatten nested typing.Literal[Literal[...], ...] forms,
    which breaks Pydantic's GenerateJsonSchema.build_schema_type_to_method().
    """
    if sys.version_info[:3] != (3, 9, 0):
        return
    import pydantic.json_schema as _pjs

    raw = getattr(_pjs, "CoreSchemaOrFieldType", None)
    if raw is None:
        return

    flat_args: list[Any] = []

    def _collect(tp: Any) -> None:
        if get_origin(tp) is Literal:
            for arg in get_args(tp):
                _collect(arg)
        else:
            flat_args.append(tp)

    _collect(raw)
    if flat_args:
        _pjs.CoreSchemaOrFieldType = Literal.__getitem__(tuple(flat_args))  # type: ignore[attr-defined]


_patch_pydantic_py390_literal()

from app.agent.flashcards import DifficultyLevel, generate_flashcards_and_links
from app.agent.graph import AgenticRAGGraph
from app.agent.llm_router import (
    LLMMode,
    LLMRouter,
    ProviderPreference,
    _is_configured_key,
    sanitize_error_message,
)
from app.config import Settings
from app.db.sqlite_store import SQLiteStore
from app.ingestion.chunker import PagePinnedChunker
from app.ingestion.indexer import (
    EmbeddingProvider,
    GeminiAPIEmbedder,
    HybridIndexer,
    create_embedding_provider,
)
from app.ingestion.parser import (
    MIME_BY_EXTENSION,
    SUPPORTED_EXTENSIONS,
    FileSizeLimitError,
    PDFPageLimitError,
    PDFParser,
    UnsupportedFileTypeError,
)
from app.retrieval.reranker import CrossEncoderReranker, RerankerScorer


class UploadResponse(BaseModel):
    doc_id: str
    file_name: str
    subject: str
    page_count: int
    parent_chunks_count: int
    child_chunks_count: int
    scanned_pages: List[int]
    ocr_pages: List[int]
    warnings: List[str]


class DocumentItem(BaseModel):
    doc_id: str
    file_name: str
    subject: str
    page_count: int
    scanned_pages: List[int]
    ocr_pages: List[int]
    warnings: List[str]
    created_at: str


class SearchTestRequest(BaseModel):
    query: str = Field(..., min_length=1)
    subject: Optional[str] = None
    doc_id: Optional[str] = None
    top_k: int = Field(default=5, ge=1, le=50)


class SearchResultItem(BaseModel):
    child_id: str
    parent_id: str
    doc_id: str
    subject: str
    file_name: str
    page_number: int
    page_numbers: List[int]
    heading: str
    rrf_score: float
    dense_score: Optional[float] = None
    bm25_score: Optional[float] = None
    dense_rank: Optional[int] = None
    bm25_rank: Optional[int] = None
    child_text: str
    parent_text: str


class SearchTestResponse(BaseModel):
    query: str
    total_results: int
    results: List[SearchResultItem]


class HistoryMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1)
    history: List[HistoryMessage] = Field(default_factory=list)
    subject: Optional[str] = None
    doc_id: Optional[str] = None
    attached_doc_ids: List[str] = Field(default_factory=list)
    mode: Optional[LLMMode] = None
    provider: Optional[ProviderPreference] = None
    study_mode: Literal["study", "exam", "eli5"] = "study"
    strict_grounding: bool = True


class UploadJobResponse(BaseModel):
    job_id: str
    doc_id: str
    file_name: str
    subject: str
    status: Literal["queued", "parsing", "chunking", "indexing", "completed", "failed"]
    stage: str
    progress: int
    result: Optional[UploadResponse] = None
    error: Optional[str] = None


class SubjectCountItem(BaseModel):
    subject: str
    document_count: int
    total_pages: int


class DocumentPageItem(BaseModel):
    page_number: int
    heading: str
    content: str


class DocumentPagesResponse(BaseModel):
    doc_id: str
    file_name: str
    subject: str
    page_count: int
    pages: List[DocumentPageItem]


class ShareCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    subject: Optional[str] = None
    messages: List[Dict[str, Any]] = Field(default_factory=list)


class ShareResponse(BaseModel):
    share_id: str
    title: str
    subject: Optional[str] = None
    messages: List[Dict[str, Any]]
    created_at: str


class DeleteDocumentResponse(BaseModel):
    status: str
    doc_id: str
    file_name: str


class RenameSubjectRequest(BaseModel):
    old_subject: str = Field(..., min_length=1)
    new_subject: str = Field(..., min_length=1)


class RenameSubjectResponse(BaseModel):
    status: str
    old_subject: str
    new_subject: str
    updated_documents: int


class HealthResponse(BaseModel):
    status: str
    documents_count: int
    parent_chunks_count: int
    child_chunks_count: int
    qdrant_ready: bool
    embedding_model: str
    enable_reranker: bool
    reranker_model: str
    llm_mode: str
    providers: Dict[str, Any]


class FlashcardsRequest(BaseModel):
    subject: Optional[str] = "all"
    doc_ids: List[str] = Field(default_factory=list)
    topic: Optional[str] = None
    count: int = Field(default=10, ge=1, le=25)
    mode: Optional[LLMMode] = None
    provider: Optional[ProviderPreference] = None


class FlashcardItem(BaseModel):
    id: str
    front: str
    back: str
    doc_id: str
    file_name: str
    page_number: int
    difficulty: DifficultyLevel


class TopicLinkItem(BaseModel):
    from_topic: str
    from_file: str
    from_page: int
    from_doc_id: str
    relation: str
    to_topic: str
    to_file: str
    to_page: int
    to_doc_id: str
    explanation: str


class FlashcardsResponse(BaseModel):
    cards: List[FlashcardItem]
    topic_links: List[TopicLinkItem]


def create_app(
    settings: Optional[Settings] = None,
    embedder: Optional[EmbeddingProvider] = None,
    parser: Optional[PDFParser] = None,
    reranker_scorer: Optional[RerankerScorer] = None,
    llm_router: Optional[LLMRouter] = None,
) -> FastAPI:
    cfg = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        cfg.ensure_directories()
        sqlite_store = SQLiteStore(cfg.resolved_sqlite_path)
        pdf_parser = parser or PDFParser(
            max_pages=cfg.max_pdf_pages,
            fast_extract_threshold=cfg.fast_pdf_extract_threshold,
            gemini_api_key=cfg.gemini_api_key,
        )
        chunker = PagePinnedChunker(
            parent_chunk_tokens=cfg.parent_chunk_tokens,
            child_chunk_tokens=cfg.child_chunk_tokens,
            child_chunk_overlap=cfg.child_chunk_overlap,
        )
        embedding_provider = embedder or create_embedding_provider(
            embedding_model=cfg.embedding_model,
            ollama_host=cfg.ollama_host,
            embedding_provider=cfg.embedding_provider,
            gemini_api_key=cfg.gemini_api_key,
            max_retries=cfg.gemini_embed_max_retries,
            batch_delay_seconds=cfg.gemini_embed_batch_delay_s,
        )
        indexer = HybridIndexer(
            qdrant_path=(
                cfg.resolved_qdrant_path
                if cfg.qdrant_mode.strip().lower() != "cloud"
                else None
            ),
            sqlite_store=sqlite_store,
            embedder=embedding_provider,
            collection_name=cfg.qdrant_collection,
            rrf_k=cfg.rrf_k,
            qdrant_mode=cfg.qdrant_mode,
            qdrant_url=cfg.qdrant_url,
            qdrant_api_key=cfg.qdrant_api_key,
        )
        reranker = CrossEncoderReranker(
            sqlite_store=sqlite_store,
            enable_reranker=cfg.enable_reranker,
            model_name=cfg.reranker_model,
            scorer=reranker_scorer,
        )
        def _split_models(raw: str) -> tuple[str, ...]:
            return tuple(m.strip() for m in raw.split(",") if m.strip())

        tier_models = {
            "fast": {
                "groq": _split_models(cfg.fast_groq_models),
                "gemini": _split_models(cfg.fast_gemini_models),
                "ollama": _split_models(cfg.ollama_model),
            },
            "smart": {
                "groq": _split_models(cfg.smart_groq_models),
                "gemini": _split_models(cfg.smart_gemini_models),
                "ollama": _split_models(cfg.ollama_model),
            },
        }
        router = llm_router or LLMRouter(
            default_mode=cfg.llm_mode,  # type: ignore[arg-type]
            groq_api_key=cfg.groq_api_key,
            gemini_api_key=cfg.gemini_api_key,
            ollama_host=cfg.ollama_host,
            tier_models=tier_models,
        )
        agent_graph = AgenticRAGGraph(
            sqlite_store=sqlite_store,
            indexer=indexer,
            reranker=reranker,
            llm_router=router,
            candidate_k=cfg.reranker_candidate_k,
            rerank_top_k=cfg.reranker_top_k,
            max_retries=cfg.max_crag_retries,
            fast_full_doc_max_pages=cfg.fast_full_doc_max_pages,
            fast_full_doc_max_chars=cfg.fast_full_doc_max_chars,
        )

        app.state.settings = cfg
        app.state.store = sqlite_store
        app.state.parser = pdf_parser
        app.state.chunker = chunker
        app.state.indexer = indexer
        app.state.reranker = reranker
        app.state.llm_router = router
        app.state.agent_graph = agent_graph
        app.state.upload_jobs: Dict[str, Dict[str, Any]] = {}
        app.state.upload_subscribers: Dict[str, List[asyncio.Queue[Optional[Dict[str, Any]]]]] = {}
        app.state.upload_semaphore = asyncio.Semaphore(2)
        app.state.upload_tasks: set[asyncio.Task[Any]] = set()

        warmup_task: Optional[asyncio.Task[Any]] = None
        should_warmup_embedder = (
            embedder is None and not isinstance(embedding_provider, GeminiAPIEmbedder)
        )
        should_warmup_reranker = reranker_scorer is None and cfg.enable_reranker
        if cfg.enable_startup_warmup and (
            should_warmup_embedder or should_warmup_reranker
        ):
            def _warmup_models() -> None:
                if should_warmup_embedder:
                    try:
                        embedding_provider.embed_query("warmup")
                    except Exception as exc:
                        logging.getLogger(__name__).warning("Embedder warmup skipped: %s", exc)
                if should_warmup_reranker:
                    try:
                        reranker.warmup()
                    except Exception as exc:
                        logging.getLogger(__name__).warning("Reranker warmup skipped: %s", exc)

            warmup_task = asyncio.create_task(asyncio.to_thread(_warmup_models))

        try:
            yield
        finally:
            for bg_task in list(app.state.upload_tasks):
                if not bg_task.done():
                    bg_task.cancel()
            if warmup_task is not None and not warmup_task.done():
                warmup_task.cancel()
                try:
                    await warmup_task
                except BaseException:
                    pass
            indexer.close()

    app = FastAPI(
        title="Agentic RAG Study Backend",
        version="0.2.0",
        description="Phase 1 & 2: PDF Ingestion, Hybrid Search, Reranking, Agentic CRAG & SSE Streaming",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.parsed_allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def _secrets_tuple() -> tuple[Optional[str], ...]:
        cfg_state: Settings = app.state.settings
        return (cfg_state.gemini_api_key, cfg_state.groq_api_key, cfg_state.qdrant_api_key)

    def _publish_job_update(job_id: str, patch: Dict[str, Any]) -> None:
        job = app.state.upload_jobs.get(job_id)
        if not job:
            return
        job.update(patch)
        snapshot = dict(job)
        queues = app.state.upload_subscribers.get(job_id) or []
        for q in queues:
            q.put_nowait(snapshot)
            if snapshot.get("status") in ("completed", "failed"):
                q.put_nowait(None)

    def _ingest_sync(
        *,
        doc_id: str,
        file_path: Path,
        original_name: str,
        clean_subject: str,
        on_stage: Optional[Any] = None,
    ) -> UploadResponse:
        store: SQLiteStore = app.state.store
        pdf_parser: PDFParser = app.state.parser
        chunker: PagePinnedChunker = app.state.chunker
        indexer: HybridIndexer = app.state.indexer

        if on_stage:
            on_stage("parsing", "Extracting pages & text…", 20)
        parsed = pdf_parser.parse(
            pdf_path=file_path,
            subject=clean_subject,
            file_name=original_name,
        )
        if on_stage:
            on_stage("chunking", f"Chunking {parsed.page_count} page(s)…", 50)
        chunked = chunker.chunk_pages(doc_id=doc_id, pages=parsed.pages)

        store.save_document(
            doc_id=doc_id,
            file_name=original_name,
            subject=clean_subject,
            file_path=str(file_path),
            page_count=parsed.page_count,
            scanned_pages=parsed.scanned_pages,
            ocr_pages=parsed.ocr_pages,
            warnings=parsed.warnings,
        )
        store.save_parent_chunks(chunked.parents)
        store.save_child_chunks(chunked.children)

        if on_stage:
            on_stage("indexing", f"Indexing {len(chunked.children)} chunks…", 75)
        indexer.index_children(chunked.children)

        return UploadResponse(
            doc_id=doc_id,
            file_name=original_name,
            subject=clean_subject,
            page_count=parsed.page_count,
            parent_chunks_count=len(chunked.parents),
            child_chunks_count=len(chunked.children),
            scanned_pages=parsed.scanned_pages,
            ocr_pages=parsed.ocr_pages,
            warnings=parsed.warnings,
        )

    async def _run_background_upload(
        *,
        job_id: str,
        doc_id: str,
        file_path: Path,
        original_name: str,
        clean_subject: str,
    ) -> None:
        loop = asyncio.get_running_loop()
        store: SQLiteStore = app.state.store

        def _on_stage(status: str, stage: str, progress: int) -> None:
            loop.call_soon_threadsafe(
                _publish_job_update,
                job_id,
                {"status": status, "stage": stage, "progress": progress},
            )

        async with app.state.upload_semaphore:
            try:
                result = await asyncio.to_thread(
                    _ingest_sync,
                    doc_id=doc_id,
                    file_path=file_path,
                    original_name=original_name,
                    clean_subject=clean_subject,
                    on_stage=_on_stage,
                )
                _publish_job_update(
                    job_id,
                    {
                        "status": "completed",
                        "stage": "Indexed cleanly",
                        "progress": 100,
                        "result": result.model_dump(),
                        "error": None,
                    },
                )
            except (PDFPageLimitError, UnsupportedFileTypeError, FileSizeLimitError) as exc:
                store.delete_document(doc_id)
                if file_path.exists():
                    file_path.unlink(missing_ok=True)
                _publish_job_update(
                    job_id,
                    {
                        "status": "failed",
                        "stage": "Validation error",
                        "progress": 100,
                        "error": sanitize_error_message(exc, secrets=_secrets_tuple()),
                    },
                )
            except Exception as exc:
                store.delete_document(doc_id)
                if file_path.exists():
                    file_path.unlink(missing_ok=True)
                safe_err = sanitize_error_message(
                    f"Ingestion failed: {exc}", secrets=_secrets_tuple()
                )
                _publish_job_update(
                    job_id,
                    {
                        "status": "failed",
                        "stage": "Failed",
                        "progress": 100,
                        "error": safe_err,
                    },
                )

    @app.post("/upload")
    async def upload_pdf(
        file: UploadFile = File(...),
        subject: str = Form(...),
        background: bool = Form(default=False),
        async_query: Optional[bool] = Query(default=None, alias="async"),
    ):
        clean_subject = subject.strip()
        if not clean_subject:
            raise HTTPException(status_code=400, detail="Subject must not be empty.")

        original_name = Path(file.filename or "document.pdf").name
        ext = Path(original_name).suffix.lower()
        if ext not in SUPPORTED_EXTENSIONS:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Unsupported file type '{ext or 'unknown'}'. "
                    "Supported formats: PDF, PPTX, DOCX, TXT, MD, PNG, JPG, JPEG, WEBP."
                ),
            )

        raw_bytes = await file.read()
        if not raw_bytes:
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")

        max_bytes = max(1, int(app.state.settings.max_upload_mb)) * 1024 * 1024
        if len(raw_bytes) > max_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"File exceeds maximum upload size of {app.state.settings.max_upload_mb} MB.",
            )

        if ext == ".pdf" and not raw_bytes.lstrip().startswith(b"%PDF-"):
            raise HTTPException(status_code=400, detail="Uploaded file is not a valid PDF.")

        doc_id = str(uuid.uuid4())
        stored_path = app.state.settings.resolved_pdf_storage_dir / f"{doc_id}{ext}"
        stored_path.write_bytes(raw_bytes)

        use_background = background or bool(async_query)
        if use_background:
            job_id = str(uuid.uuid4())
            job_payload: Dict[str, Any] = {
                "job_id": job_id,
                "doc_id": doc_id,
                "file_name": original_name,
                "subject": clean_subject,
                "status": "queued",
                "stage": "Queued for processing…",
                "progress": 5,
                "result": None,
                "error": None,
            }
            app.state.upload_jobs[job_id] = job_payload
            task = asyncio.create_task(
                _run_background_upload(
                    job_id=job_id,
                    doc_id=doc_id,
                    file_path=stored_path,
                    original_name=original_name,
                    clean_subject=clean_subject,
                )
            )
            app.state.upload_tasks.add(task)
            task.add_done_callback(app.state.upload_tasks.discard)
            return JSONResponse(status_code=202, content=job_payload)

        store: SQLiteStore = app.state.store
        try:
            result = await asyncio.to_thread(
                _ingest_sync,
                doc_id=doc_id,
                file_path=stored_path,
                original_name=original_name,
                clean_subject=clean_subject,
            )
            return result
        except (PDFPageLimitError, UnsupportedFileTypeError, FileSizeLimitError) as exc:
            if stored_path.exists():
                stored_path.unlink(missing_ok=True)
            raise HTTPException(
                status_code=400,
                detail=sanitize_error_message(exc, secrets=_secrets_tuple()),
            ) from exc
        except Exception as exc:
            store.delete_document(doc_id)
            if stored_path.exists():
                stored_path.unlink(missing_ok=True)
            raise HTTPException(
                status_code=500,
                detail=sanitize_error_message(
                    f"Ingestion failed: {exc}", secrets=_secrets_tuple()
                ),
            ) from exc

    @app.get("/upload/status/{job_id}", response_model=UploadJobResponse)
    async def get_upload_status(job_id: str) -> UploadJobResponse:
        job = app.state.upload_jobs.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Upload job not found.")
        return UploadJobResponse(**job)

    @app.get("/upload/jobs", response_model=List[UploadJobResponse])
    async def list_upload_jobs() -> List[UploadJobResponse]:
        return [UploadJobResponse(**job) for job in app.state.upload_jobs.values()]

    @app.get("/upload/events/{job_id}")
    async def stream_upload_events(job_id: str) -> StreamingResponse:
        job = app.state.upload_jobs.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Upload job not found.")

        queue: asyncio.Queue[Optional[Dict[str, Any]]] = asyncio.Queue()
        app.state.upload_subscribers.setdefault(job_id, []).append(queue)
        snapshot = dict(job)

        async def event_gen():
            try:
                event_name = (
                    "completed"
                    if snapshot["status"] == "completed"
                    else "error"
                    if snapshot["status"] == "failed"
                    else "progress"
                )
                yield f"event: {event_name}\ndata: {json.dumps(snapshot)}\n\n"
                if snapshot["status"] in ("completed", "failed"):
                    return
                while True:
                    item = await queue.get()
                    if item is None:
                        break
                    ev = (
                        "completed"
                        if item["status"] == "completed"
                        else "error"
                        if item["status"] == "failed"
                        else "progress"
                    )
                    yield f"event: {ev}\ndata: {json.dumps(item)}\n\n"
                    if item["status"] in ("completed", "failed"):
                        break
            finally:
                subs = app.state.upload_subscribers.get(job_id)
                if subs and queue in subs:
                    subs.remove(queue)

        return StreamingResponse(
            event_gen(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/subjects", response_model=List[SubjectCountItem])
    async def list_subjects() -> List[SubjectCountItem]:
        store: SQLiteStore = app.state.store
        return [SubjectCountItem(**row) for row in store.get_subject_counts()]

    @app.get("/documents", response_model=List[DocumentItem])
    async def list_documents(
        subject: Optional[str] = Query(default=None),
    ) -> List[DocumentItem]:
        store: SQLiteStore = app.state.store
        docs = store.list_documents(subject=subject)
        return [
            DocumentItem(
                doc_id=d.doc_id,
                file_name=d.file_name,
                subject=d.subject,
                page_count=d.page_count,
                scanned_pages=d.scanned_pages,
                ocr_pages=d.ocr_pages,
                warnings=d.warnings,
                created_at=d.created_at,
            )
            for d in docs
        ]

    @app.post("/search-test", response_model=SearchTestResponse)
    async def search_test(payload: SearchTestRequest) -> SearchTestResponse:
        indexer: HybridIndexer = app.state.indexer
        hits = indexer.search(
            query=payload.query,
            subject=payload.subject,
            doc_id=payload.doc_id,
            top_k=payload.top_k,
        )
        return SearchTestResponse(
            query=payload.query,
            total_results=len(hits),
            results=[
                SearchResultItem(
                    child_id=h.child_id,
                    parent_id=h.parent_id,
                    doc_id=h.doc_id,
                    subject=h.subject,
                    file_name=h.file_name,
                    page_number=h.page_number,
                    page_numbers=h.page_numbers,
                    heading=h.heading,
                    rrf_score=h.rrf_score,
                    dense_score=h.dense_score,
                    bm25_score=h.bm25_score,
                    dense_rank=h.dense_rank,
                    bm25_rank=h.bm25_rank,
                    child_text=h.child_text,
                    parent_text=h.parent_text,
                )
                for h in hits
            ],
        )

    @app.get("/pdf/{doc_id}")
    async def get_pdf(doc_id: str) -> FileResponse:
        store: SQLiteStore = app.state.store
        doc = store.get_document(doc_id)
        if doc is None:
            raise HTTPException(status_code=404, detail="Document not found.")

        file_path = Path(doc.file_path)
        if not file_path.exists():
            raise HTTPException(status_code=404, detail="Stored document file not found.")

        ext = Path(doc.file_name).suffix.lower() or file_path.suffix.lower()
        media_type = MIME_BY_EXTENSION.get(ext, "application/octet-stream")

        return FileResponse(
            path=str(file_path),
            media_type=media_type,
            filename=doc.file_name,
            content_disposition_type="inline",
            headers={
                "X-Frame-Options": "ALLOWALL",
                "Content-Security-Policy": "frame-ancestors 'self' http://localhost:3000 http://127.0.0.1:3000 *",
            },
        )

    @app.get("/documents/{doc_id}/pages", response_model=DocumentPagesResponse)
    async def get_document_pages(doc_id: str) -> DocumentPagesResponse:
        store: SQLiteStore = app.state.store
        doc = store.get_document(doc_id)
        if doc is None:
            raise HTTPException(status_code=404, detail="Document not found.")

        parents = store.list_parent_chunks(doc_id=doc_id)
        by_page: Dict[int, Dict[str, Any]] = {}
        for p in parents:
            entry = by_page.setdefault(
                p.page_number,
                {"page_number": p.page_number, "heading": p.heading, "parts": []},
            )
            entry["parts"].append(p.content)

        pages = [
            DocumentPageItem(
                page_number=page_num,
                heading=data["heading"],
                content="\n\n".join(data["parts"]),
            )
            for page_num, data in sorted(by_page.items())
        ]
        return DocumentPagesResponse(
            doc_id=doc.doc_id,
            file_name=doc.file_name,
            subject=doc.subject,
            page_count=doc.page_count,
            pages=pages,
        )

    @app.delete("/documents/{doc_id}", response_model=DeleteDocumentResponse)
    async def delete_document(doc_id: str) -> DeleteDocumentResponse:
        store: SQLiteStore = app.state.store
        indexer: HybridIndexer = app.state.indexer

        doc = store.get_document(doc_id)
        if doc is None:
            raise HTTPException(status_code=404, detail="Document not found.")

        indexer.delete_document(doc_id)
        store.delete_document(doc_id)

        pdf_path = Path(doc.file_path)
        if pdf_path.exists():
            pdf_path.unlink(missing_ok=True)

        return DeleteDocumentResponse(
            status="deleted",
            doc_id=doc_id,
            file_name=doc.file_name,
        )

    @app.patch("/subjects/rename", response_model=RenameSubjectResponse)
    async def rename_subject(payload: RenameSubjectRequest) -> RenameSubjectResponse:
        old_clean = payload.old_subject.strip()
        new_clean = payload.new_subject.strip()
        if not old_clean or not new_clean:
            raise HTTPException(
                status_code=400, detail="Both old_subject and new_subject are required."
            )

        store: SQLiteStore = app.state.store
        indexer: HybridIndexer = app.state.indexer

        if old_clean == new_clean:
            docs_count = len(store.list_documents(subject=old_clean))
            return RenameSubjectResponse(
                status="unchanged",
                old_subject=old_clean,
                new_subject=new_clean,
                updated_documents=docs_count,
            )

        updated_docs = store.rename_subject(old_clean, new_clean)
        indexer.rename_subject(old_clean, new_clean)

        return RenameSubjectResponse(
            status="renamed",
            old_subject=old_clean,
            new_subject=new_clean,
            updated_documents=updated_docs,
        )

    @app.post("/chat")
    async def chat_stream(payload: ChatRequest) -> StreamingResponse:
        agent_graph: AgenticRAGGraph = app.state.agent_graph

        async def event_generator():
            async for event_type, data in agent_graph.stream_chat(
                query=payload.message,
                history=[{"role": m.role, "content": m.content} for m in payload.history],
                subject=payload.subject,
                doc_id=payload.doc_id,
                attached_doc_ids=payload.attached_doc_ids,
                mode=payload.mode,
                provider=payload.provider,
                study_mode=payload.study_mode,
                strict_grounding=payload.strict_grounding,
            ):
                yield f"event: {event_type}\ndata: {json.dumps(data)}\n\n"

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.post("/shares", response_model=ShareResponse)
    async def create_share(payload: ShareCreateRequest) -> ShareResponse:
        store: SQLiteStore = app.state.store
        share_id = uuid.uuid4().hex[:12]
        saved = store.save_share(
            share_id=share_id,
            title=payload.title.strip(),
            subject=payload.subject,
            messages=payload.messages,
        )
        return ShareResponse(**saved)

    @app.get("/shares/{share_id}", response_model=ShareResponse)
    async def get_share(share_id: str) -> ShareResponse:
        store: SQLiteStore = app.state.store
        saved = store.get_share(share_id)
        if saved is None:
            raise HTTPException(status_code=404, detail="Shared conversation not found.")
        return ShareResponse(**saved)

    @app.post("/flashcards", response_model=FlashcardsResponse)
    async def create_flashcards(payload: FlashcardsRequest) -> FlashcardsResponse:
        store: SQLiteStore = app.state.store
        indexer: HybridIndexer = app.state.indexer
        reranker: CrossEncoderReranker = app.state.reranker
        router: LLMRouter = app.state.llm_router
        cfg_state: Settings = app.state.settings

        result = await generate_flashcards_and_links(
            sqlite_store=store,
            indexer=indexer,
            reranker=reranker,
            llm_router=router,
            subject=payload.subject,
            doc_ids=payload.doc_ids,
            topic=payload.topic,
            count=payload.count,
            mode=payload.mode,
            provider=payload.provider,
            fast_full_doc_max_pages=cfg_state.fast_full_doc_max_pages,
            fast_full_doc_max_chars=cfg_state.fast_full_doc_max_chars,
        )
        return FlashcardsResponse(**result)

    @app.get("/health", response_model=HealthResponse)
    async def health_check() -> HealthResponse:
        store: SQLiteStore = app.state.store
        indexer: HybridIndexer = app.state.indexer
        cfg_state: Settings = app.state.settings

        stats = store.get_stats()
        qdrant_ready = indexer.client.collection_exists(indexer.collection_name)

        return HealthResponse(
            status="ok",
            documents_count=stats["documents_count"],
            parent_chunks_count=stats["parent_chunks_count"],
            child_chunks_count=stats["child_chunks_count"],
            qdrant_ready=qdrant_ready,
            embedding_model=cfg_state.embedding_model,
            enable_reranker=cfg_state.enable_reranker,
            reranker_model=cfg_state.reranker_model,
            llm_mode=cfg_state.llm_mode,
            providers={
                "groq_configured": _is_configured_key(cfg_state.groq_api_key),
                "gemini_configured": _is_configured_key(cfg_state.gemini_api_key),
                "ollama_host": cfg_state.ollama_host,
            },
        )

    return app


app = create_app()
