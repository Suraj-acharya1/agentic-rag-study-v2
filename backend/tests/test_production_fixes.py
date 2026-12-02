from __future__ import annotations

import asyncio
import base64
import io
import json
import time
from pathlib import Path
from typing import Any, Sequence

import httpx
from fastapi.testclient import TestClient
from PIL import Image
import pytest

from app.agent.llm_router import (
    LLMRouter,
    LLMRouterError,
    ProviderHTTPError,
    format_friendly_llm_error,
)
from app.auth import resolve_jwt_secret
from app.config import Settings
from app.ingestion import indexer as indexer_mod
from app.ingestion.parser import PDFParser
from app.main import create_app
from tests.test_agent_chat import DeterministicHashEmbedder, _parse_sse_events


class _FakeCloudQdrant:
    """In-memory mock of QdrantClient mimicking Qdrant Cloud persistence across SQLite wipes."""

    def __init__(self, **_kwargs: Any) -> None:
        self.collections: dict[str, dict[str, Any]] = {}
        self.payload_indexes: list[tuple[str, str]] = []

    def collection_exists(self, name: str) -> bool:
        return name in self.collections

    def create_collection(self, collection_name: str, vectors_config: Any, **_kwargs: Any) -> None:
        self.collections[collection_name] = {
            "vectors_config": vectors_config,
            "points": {},
        }

    def create_payload_index(self, collection_name: str, field_name: str, **_kwargs: Any) -> None:
        self.payload_indexes.append((collection_name, field_name))

    def get_collection(self, collection_name: str) -> Any:
        cfg = self.collections[collection_name]["vectors_config"]

        class _Info:
            class config:
                class params:
                    vectors = cfg

        return _Info()

    def upsert(self, collection_name: str, points: Sequence[Any], **_kwargs: Any) -> None:
        store = self.collections[collection_name]["points"]
        for pt in points:
            store[str(pt.id)] = pt

    def retrieve(self, collection_name: str, ids: Sequence[Any], **_kwargs: Any) -> list[Any]:
        store = self.collections.get(collection_name, {}).get("points", {})
        return [store[str(pid)] for pid in ids if str(pid) in store]

    def scroll(
        self,
        collection_name: str,
        scroll_filter: Any = None,
        limit: int = 10,
        **_kwargs: Any,
    ) -> tuple[list[Any], None]:
        store = self.collections.get(collection_name, {}).get("points", {})
        conds = getattr(scroll_filter, "must", None) or []
        matches = []
        for pt in store.values():
            payload = pt.payload or {}
            ok = True
            for cond in conds:
                key = cond.key
                expected = cond.match.value
                if payload.get(key) != expected:
                    ok = False
                    break
            if ok:
                matches.append(pt)
                if len(matches) >= limit:
                    break
        return matches, None

    def query_points(self, **_kwargs: Any) -> Any:
        class _Resp:
            points: list[Any] = []

        return _Resp()

    def close(self) -> None:
        return None


def test_qdrant_user_persistence_across_db_reset_and_clear_auth_errors(
    tmp_path: Path, monkeypatch: Any
) -> None:
    shared_cloud_qdrant = _FakeCloudQdrant()
    monkeypatch.setattr(indexer_mod, "QdrantClient", lambda **_kw: shared_cloud_qdrant)

    def _cloud_settings(run_dir: Path) -> Settings:
        return Settings(
            _env_file=None,
            data_dir=run_dir,
            sqlite_path=run_dir / "metadata.db",
            pdf_storage_dir=run_dir / "pdfs",
            qdrant_mode="cloud",
            qdrant_url="https://example.cloud.qdrant.io",
            qdrant_api_key="test-qdrant-cloud-key",
            embedding_model="test-deterministic",
            auth_required=True,
            jwt_secret=None,
        )

    # Verify resolve_jwt_secret stays deterministic across ephemeral directories when env vars match
    s1 = resolve_jwt_secret(None, tmp_path / "run1" / "data", fallback_seed="https://example.cloud.qdrant.io|test-qdrant-cloud-key")
    s2 = resolve_jwt_secret(None, tmp_path / "run2" / "data", fallback_seed="https://example.cloud.qdrant.io|test-qdrant-cloud-key")
    assert s1 == s2 and len(s1) >= 32

    # Boot 1: Sign up with mixed-case email & accidental spaces
    app1 = create_app(
        settings=_cloud_settings(tmp_path / "render_boot_1"),
        embedder=DeterministicHashEmbedder(),
    )
    with TestClient(app1) as client1:
        signup = client1.post(
            "/auth/signup",
            json={"email": "  Suraj.Dev@Gmail.com  ", "password": "secretpassword"},
        )
        assert signup.status_code == 200, signup.text
        token_before_restart = signup.json()["access_token"]
        assert signup.json()["user"]["email"] == "suraj.dev@gmail.com"
        assert "studyrag_users" in shared_cloud_qdrant.collections
        pts = list(shared_cloud_qdrant.collections["studyrag_users"]["points"].values())
        assert len(pts) == 1
        assert pts[0].vector == [1.0]

    # Boot 2: Completely fresh SQLite DB (simulates Render ephemeral /tmp wipe)
    app2 = create_app(
        settings=_cloud_settings(tmp_path / "render_boot_2"),
        embedder=DeterministicHashEmbedder(),
    )
    with TestClient(app2) as client2:
        # Local SQLite DB is empty initially
        assert app2.state.store.get_user_by_email("suraj.dev@gmail.com") is None

        # Existing JWT still works via automatic Qdrant Cloud hydration on /auth/me!
        me_resp = client2.get(
            "/auth/me",
            headers={"Authorization": f"Bearer {token_before_restart}"},
        )
        assert me_resp.status_code == 200, me_resp.text
        assert me_resp.json()["email"] == "suraj.dev@gmail.com"

        # Wipe SQLite again to also verify /auth/login hydrates from Qdrant Cloud directly
        with app2.state.store._connect() as conn:
            conn.execute("DELETE FROM users;")
        assert app2.state.store.get_user_by_email("suraj.dev@gmail.com") is None

        # Distinct HTTP 401 for unknown email
        no_acct = client2.post(
            "/auth/login",
            json={"email": "missing@gmail.com", "password": "secretpassword"},
        )
        assert no_acct.status_code == 401
        assert no_acct.json()["detail"] == "No account found for this email — please click Create Account"

        # Distinct HTTP 401 for wrong password
        wrong_pw = client2.post(
            "/auth/login",
            json={"email": "suraj.dev@gmail.com", "password": "wrongpassword"},
        )
        assert wrong_pw.status_code == 401
        assert wrong_pw.json()["detail"] == "Incorrect password. Please try again."

        # Valid login with mixed whitespace/caps succeeds via Qdrant Cloud hydration!
        ok_login = client2.post(
            "/auth/login",
            json={"email": "  SURAJ.DEV@gmail.com ", "password": "secretpassword"},
        )
        assert ok_login.status_code == 200, ok_login.text
        assert ok_login.json()["user"]["email"] == "suraj.dev@gmail.com"


def test_fast_image_resize_vision_timeout_and_ready_bm25_upload(
    tmp_path: Path, monkeypatch: Any
) -> None:
    # Create oversized 2400x1600 PNG image
    big_img_path = tmp_path / "whiteboard_notes.png"
    Image.new("RGB", (2400, 1600), color=(245, 248, 255)).save(big_img_path)

    captured_vision: dict[str, Any] = {}

    class DummyHttpxClient:
        def __init__(self, timeout: float = 10.0, **_kw: Any) -> None:
            captured_vision["timeout"] = timeout

        def __enter__(self):
            return self

        def __exit__(self, *_a: Any) -> None:
            return None

        def post(self, url: str, headers: dict, json: dict):
            captured_vision["url"] = url
            b64 = json["contents"][0]["parts"][1]["inline_data"]["data"]
            raw = base64.b64decode(b64)
            with Image.open(io.BytesIO(raw)) as sent_img:
                captured_vision["sent_width"] = sent_img.width
            raise httpx.ReadTimeout("Simulated 10s Vision timeout")

    import app.ingestion.parser as parser_mod

    monkeypatch.setattr(parser_mod.httpx, "Client", DummyHttpxClient)

    parser = PDFParser(
        gemini_api_key="AIzaTestVisionKey1234567890",
        vision_models=("gemini-3.8-flash",),
        vision_timeout_s=10.0,
    )
    parsed = parser.parse(big_img_path, subject="CN", file_name="whiteboard_notes.png")
    assert captured_vision["timeout"] == 10.0
    assert "gemini-3.8-flash" in captured_vision["url"]
    assert captured_vision["sent_width"] == 1280
    assert parsed.page_count == 1
    assert "whiteboard notes" in parsed.pages[0].markdown_text.lower()

    # Background upload: Stage 2 vector indexing raises -> finally STILL emits terminal completed!
    class FailingEmbedder(DeterministicHashEmbedder):
        def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
            raise RuntimeError("Simulated transient vector outage")

    app = create_app(
        settings=Settings(
            _env_file=None,
            data_dir=tmp_path / "data",
            qdrant_path=tmp_path / "data" / "qdrant",
            sqlite_path=tmp_path / "data" / "metadata.db",
            pdf_storage_dir=tmp_path / "data" / "pdfs",
            embedding_model="test-deterministic",
            auth_required=False,
        ),
        embedder=FailingEmbedder(),
        parser=parser,
    )
    with TestClient(app) as client:
        with big_img_path.open("rb") as fh:
            resp = client.post(
                "/upload",
                data={"subject": "CN", "background": "true"},
                files={"file": ("whiteboard_notes.png", fh, "image/png")},
            )
        assert resp.status_code == 202
        job_id = resp.json()["job_id"]

        final_status = None
        for _ in range(30):
            st = client.get(f"/upload/status/{job_id}").json()
            if st["status"] in ("completed", "failed"):
                final_status = st
                break
            time.sleep(0.05)

        assert final_status is not None
        assert final_status["status"] == "completed"
        assert final_status["ready_for_chat"] is True
        assert final_status["indexed_vectors"] is False
        docs = client.get("/documents").json()
        assert len(docs) == 1
        assert docs[0]["status"] == "ready_bm25"


def test_token_budget_20k_cap_and_http_413_recovery(tmp_path: Path) -> None:
    # 1. Verify HTTP 413 trims context <= 14,000 chars and recovers via Llama-4-Scout before Gemini
    calls: list[tuple[str, int]] = []

    async def fake_413_acompletion(**kwargs: Any):
        model = kwargs["model"]
        prompt_chars = sum(len(m["content"]) for m in kwargs["messages"])
        calls.append((model, prompt_chars))
        if model == "groq/openai/gpt-oss-120b":
            raise ProviderHTTPError(
                413,
                '{"error":{"message":"Request too large for model on tokens per minute (TPM)"}}',
            )
        return {"choices": [{"message": {"content": "Recovered answer [1]."}}]}

    router = LLMRouter(
        default_mode="cloud",
        groq_api_key="gsk-test",
        gemini_api_key="gem-test",
        acompletion_fn=fake_413_acompletion,
    )
    oversized_context = "Context block detail sentence. " * 900  # ~27,900 chars
    res = asyncio.run(
        router.acomplete(
            [
                {"role": "system", "content": "Answer concisely."},
                {"role": "user", "content": f"Sources:\n{oversized_context}\n\nQuestion: Define BFT."},
            ],
            tier="smart",
            mode="cloud",
        )
    )
    assert res.model == "groq/meta-llama/llama-4-scout-17b-16e-instruct"
    assert res.content == "Recovered answer [1]."
    assert calls[0][0] == "groq/openai/gpt-oss-120b"
    assert calls[0][1] > 20000
    assert calls[1][0] == "groq/meta-llama/llama-4-scout-17b-16e-instruct"
    assert calls[1][1] <= 14500

    # Verify friendly 1-line error formatting strips raw JSON & tracebacks
    friendly = format_friendly_llm_error(
        'HTTP 413: {"error": {"message": "Request too large"}} Traceback... ?key=secret123',
        secrets=("secret123",),
    )
    assert "\n" not in friendly
    assert "secret123" not in friendly
    assert "{" not in friendly

    # 2. Verify >20,000 char document bypasses Full-Doc Fast Path -> uses BM25/Qdrant top-8 <= 20k chars
    large_txt = tmp_path / "large_syllabus.txt"
    chunk_para = "Paging and virtual memory page tables map virtual addresses to physical frames. "
    large_txt.write_text((chunk_para * 380), encoding="utf-8")  # ~29,640 chars (> 20,000)

    captured_prompts: list[str] = []

    async def fake_chat_llm(**kwargs: Any):
        sys_msg = kwargs["messages"][0]["content"].lower()
        if "grade retrieval relevance" in sys_msg:
            return {"choices": [{"message": {"content": '{"sufficient": true, "reason": "ok"}'}}]}
        captured_prompts.append(kwargs["messages"][-1]["content"])

        async def _stream():
            yield {"choices": [{"delta": {"content": "Page tables map virtual addresses [1]."}}]}

        return _stream()

    chat_router = LLMRouter(
        default_mode="offline",
        acompletion_fn=fake_chat_llm,
    )
    app = create_app(
        settings=Settings(
            _env_file=None,
            data_dir=tmp_path / "chat_data",
            qdrant_path=tmp_path / "chat_data" / "qdrant",
            sqlite_path=tmp_path / "chat_data" / "metadata.db",
            pdf_storage_dir=tmp_path / "chat_data" / "pdfs",
            embedding_model="test-deterministic",
            llm_mode="offline",
            enable_reranker=False,
            auth_required=False,
        ),
        embedder=DeterministicHashEmbedder(),
        llm_router=chat_router,
    )
    with TestClient(app) as client:
        with large_txt.open("rb") as fh:
            up = client.post(
                "/upload",
                data={"subject": "OS"},
                files={"file": ("large_syllabus.txt", fh, "text/plain")},
            )
        assert up.status_code == 200

        with client.stream(
            "POST",
            "/chat",
            json={"message": "How do page tables map virtual addresses?", "subject": "OS"},
        ) as resp:
            assert resp.status_code == 200
            events = _parse_sse_events(resp.read().decode("utf-8"))

        trace_nodes = [d["node"] for kind, d in events if kind == "trace"]
        assert "full_doc_loader" not in trace_nodes
        assert "hybrid_retriever" in trace_nodes
        assert captured_prompts
        assert len(captured_prompts[0]) <= 21000
