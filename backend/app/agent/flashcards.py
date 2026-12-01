from __future__ import annotations

import json
import logging
import re
from typing import Any, Literal, Optional, Sequence

from app.agent.graph import format_sources_xml
from app.agent.llm_router import LLMMode, LLMRouter, ProviderPreference
from app.db.sqlite_store import DocumentRecord, SQLiteStore
from app.ingestion.indexer import HybridIndexer, HybridSearchResult
from app.retrieval.reranker import CrossEncoderReranker, RerankedPassage

logger = logging.getLogger(__name__)

DifficultyLevel = Literal["Easy", "Medium", "Hard"]


def _parse_json_payload(text: str) -> Optional[dict[str, Any]]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    match = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if not match:
        return None
    try:
        parsed = json.loads(match.group(0))
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def _normalize_difficulty(raw: Any) -> DifficultyLevel:
    val = str(raw or "").strip().lower()
    if val == "easy":
        return "Easy"
    if val == "hard":
        return "Hard"
    return "Medium"


def _resolve_source(
    source_id: Any,
    fallback_file: Any,
    fallback_page: Any,
    source_map: dict[int, RerankedPassage],
    default_passage: RerankedPassage,
) -> RerankedPassage:
    try:
        sid = int(source_id)
        if sid in source_map:
            return source_map[sid]
    except (TypeError, ValueError):
        pass

    if fallback_file:
        fname = str(fallback_file).strip().lower()
        try:
            fpage = int(fallback_page)
        except (TypeError, ValueError):
            fpage = None
        for p in source_map.values():
            if p.file_name.lower() == fname and (fpage is None or p.page_number == fpage):
                return p
    return default_passage


async def generate_flashcards_and_links(
    sqlite_store: SQLiteStore,
    indexer: HybridIndexer,
    reranker: CrossEncoderReranker,
    llm_router: LLMRouter,
    subject: Optional[str] = "all",
    doc_ids: Sequence[str] = (),
    topic: Optional[str] = None,
    count: int = 10,
    mode: Optional[LLMMode] = None,
    provider: Optional[ProviderPreference] = None,
    fast_full_doc_max_pages: int = 20,
    fast_full_doc_max_chars: int = 48000,
    user_id: Optional[str] = None,
) -> dict[str, list[dict[str, Any]]]:
    """
    Generate grounded study flashcards and cross-page/cross-PDF topic links
    using the 20-page Fast Full-Doc path or Hybrid+Rerank retrieval, strictly scoped by user_id.
    """
    clean_subject = (subject or "").strip()
    scoped_subject = (
        None if not clean_subject or clean_subject.lower() == "all" else clean_subject
    )

    all_docs = sqlite_store.list_documents(subject=scoped_subject, user_id=user_id)
    doc_id_set = {d for d in doc_ids if d}
    if doc_id_set:
        # When explicit doc_ids are given, match across user's docs only
        scoped_docs: list[DocumentRecord] = [
            d for d in sqlite_store.list_documents(user_id=user_id) if d.doc_id in doc_id_set
        ]
    else:
        scoped_docs = all_docs

    if not scoped_docs:
        return {"cards": [], "topic_links": []}

    total_pages = sum(d.page_count for d in scoped_docs)
    passages: list[RerankedPassage] = []

    if total_pages <= fast_full_doc_max_pages:
        parents = []
        if doc_id_set:
            for did in doc_ids:
                if did in doc_id_set:
                    parents.extend(
                        sqlite_store.list_parent_chunks(doc_id=did, user_id=user_id)
                    )
        else:
            parents = sqlite_store.list_parent_chunks(
                subject=scoped_subject, user_id=user_id
            )

        total_chars = 0
        for p in parents:
            if total_chars >= fast_full_doc_max_chars:
                break
            remaining = fast_full_doc_max_chars - total_chars
            text = p.content[:remaining]
            total_chars += len(text)
            passages.append(
                RerankedPassage(
                    child_id=p.parent_id,
                    parent_id=p.parent_id,
                    doc_id=p.doc_id,
                    subject=p.subject,
                    file_name=p.file_name,
                    page_number=p.page_number,
                    page_numbers=p.page_numbers,
                    section_heading=p.heading,
                    rerank_score=1.0,
                    rrf_score=1.0,
                    child_text=text,
                    parent_text=text,
                )
            )
    else:
        search_query = (
            (topic or "").strip()
            or scoped_subject
            or "key concepts definitions theorems formulas exam topics"
        )
        merged: dict[str, HybridSearchResult] = {}
        if doc_id_set:
            for did in doc_ids:
                for hit in indexer.search(
                    query=search_query,
                    subject=None,
                    doc_id=did,
                    top_k=15,
                    user_id=user_id,
                ):
                    existing = merged.get(hit.child_id)
                    if existing is None or hit.rrf_score > existing.rrf_score:
                        merged[hit.child_id] = hit
        else:
            for hit in indexer.search(
                query=search_query,
                subject=scoped_subject,
                doc_id=None,
                top_k=15,
                user_id=user_id,
            ):
                merged[hit.child_id] = hit

        candidates = sorted(
            merged.values(), key=lambda h: h.rrf_score, reverse=True
        )[:15]
        passages = reranker.rerank(
            query=search_query,
            candidates=candidates,
            top_k=10,
            max_candidates=15,
            user_id=user_id,
        )

    if not passages:
        return {"cards": [], "topic_links": []}

    xml_sources, _ = format_sources_xml(passages)
    source_map = {idx: p for idx, p in enumerate(passages, start=1)}
    default_passage = passages[0]

    topic_clause = (
        f'Focus specifically on the topic: "{topic.strip()}".\n'
        if topic and topic.strip()
        else ""
    )
    system_prompt = (
        "You are an expert study-deck generator. Create active-recall flashcards and "
        "cross-topic conceptual links strictly grounded in the provided <source> PDF excerpts.\n"
        "Respond ONLY with valid JSON (no markdown fences, no commentary) matching this exact schema:\n"
        "{\n"
        '  "cards": [\n'
        '    {"front": "Concise question or prompt", "back": "Clear grounded answer", "source_id": 1, "difficulty": "Easy|Medium|Hard"}\n'
        "  ],\n"
        '  "topic_links": [\n'
        '    {"from_topic": "Concept A", "from_source_id": 1, "relation": "prerequisite for|contrasts with|used inside|supports", "to_topic": "Concept B", "to_source_id": 2, "explanation": "One crisp sentence explaining the connection."}\n'
        "  ]\n"
        "}"
    )
    user_prompt = (
        f"Sources:\n{xml_sources}\n\n"
        f"{topic_clause}"
        f"Generate exactly {count} high-yield flashcards and 3 to 6 topic_links across different pages/PDFs when available."
    )

    res = await llm_router.acomplete(
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        tier="smart",
        mode=mode,
        temperature=0.2,
        max_tokens=4096,
        preferred_provider=provider,
    )

    parsed = _parse_json_payload(res.content) or {}
    raw_cards = parsed.get("cards") if isinstance(parsed.get("cards"), list) else []
    raw_links = (
        parsed.get("topic_links") if isinstance(parsed.get("topic_links"), list) else []
    )

    cards: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_cards[:count], start=1):
        if not isinstance(item, dict):
            continue
        front = str(item.get("front") or "").strip()
        back = str(item.get("back") or "").strip()
        if not front or not back:
            continue
        src = _resolve_source(
            item.get("source_id"),
            item.get("file_name"),
            item.get("page_number"),
            source_map,
            default_passage,
        )
        cards.append(
            {
                "id": str(item.get("id") or f"card-{idx}"),
                "front": front,
                "back": back,
                "doc_id": src.doc_id,
                "file_name": src.file_name,
                "page_number": src.page_number,
                "difficulty": _normalize_difficulty(item.get("difficulty")),
            }
        )

    topic_links: list[dict[str, Any]] = []
    for item in raw_links[:8]:
        if not isinstance(item, dict):
            continue
        from_topic = str(item.get("from_topic") or "").strip()
        to_topic = str(item.get("to_topic") or "").strip()
        relation = str(item.get("relation") or "relates to").strip()
        explanation = str(item.get("explanation") or "").strip()
        if not from_topic or not to_topic:
            continue
        from_src = _resolve_source(
            item.get("from_source_id"),
            item.get("from_file"),
            item.get("from_page"),
            source_map,
            default_passage,
        )
        to_src = _resolve_source(
            item.get("to_source_id"),
            item.get("to_file"),
            item.get("to_page"),
            source_map,
            passages[min(1, len(passages) - 1)],
        )
        topic_links.append(
            {
                "from_topic": from_topic,
                "from_file": from_src.file_name,
                "from_page": from_src.page_number,
                "from_doc_id": from_src.doc_id,
                "relation": relation,
                "to_topic": to_topic,
                "to_file": to_src.file_name,
                "to_page": to_src.page_number,
                "to_doc_id": to_src.doc_id,
                "explanation": explanation,
            }
        )

    if user_id and (cards or topic_links):
        sqlite_store.save_flashcard_deck(
            user_id=user_id,
            subject=scoped_subject,
            topic=topic,
            cards=cards,
            topic_links=topic_links,
        )

    return {"cards": cards, "topic_links": topic_links}
