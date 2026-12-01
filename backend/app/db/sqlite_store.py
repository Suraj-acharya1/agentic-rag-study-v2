from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional, Sequence


@dataclass
class DocumentRecord:
    doc_id: str
    file_name: str
    subject: str
    file_path: str
    page_count: int
    scanned_pages: list[int]
    ocr_pages: list[int]
    warnings: list[str]
    created_at: str


@dataclass
class ParentChunkRecord:
    parent_id: str
    doc_id: str
    subject: str
    file_name: str
    page_number: int
    page_numbers: list[int]
    heading: str
    content: str
    token_count: int


@dataclass
class ChildChunkRecord:
    child_id: str
    parent_id: str
    doc_id: str
    subject: str
    file_name: str
    page_number: int
    page_numbers: list[int]
    heading: str
    content: str
    token_count: int


class SQLiteStore:
    """SQLite persistence layer for documents, parent chunks, and child chunks."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys = ON;")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_db(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS documents (
                    doc_id TEXT PRIMARY KEY,
                    file_name TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    page_count INTEGER NOT NULL,
                    scanned_pages TEXT NOT NULL DEFAULT '[]',
                    ocr_pages TEXT NOT NULL DEFAULT '[]',
                    warnings TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_documents_subject
                    ON documents(subject);

                CREATE TABLE IF NOT EXISTS parent_chunks (
                    parent_id TEXT PRIMARY KEY,
                    doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
                    subject TEXT NOT NULL,
                    file_name TEXT NOT NULL,
                    page_number INTEGER NOT NULL,
                    page_numbers TEXT NOT NULL,
                    heading TEXT NOT NULL,
                    content TEXT NOT NULL,
                    token_count INTEGER NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_parent_chunks_doc_page
                    ON parent_chunks(doc_id, page_number);

                CREATE TABLE IF NOT EXISTS child_chunks (
                    child_id TEXT PRIMARY KEY,
                    parent_id TEXT NOT NULL REFERENCES parent_chunks(parent_id) ON DELETE CASCADE,
                    doc_id TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
                    subject TEXT NOT NULL,
                    file_name TEXT NOT NULL,
                    page_number INTEGER NOT NULL,
                    page_numbers TEXT NOT NULL,
                    heading TEXT NOT NULL,
                    content TEXT NOT NULL,
                    token_count INTEGER NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_child_chunks_subject_doc
                    ON child_chunks(subject, doc_id);

                CREATE TABLE IF NOT EXISTS shares (
                    share_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    subject TEXT,
                    messages_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    def save_document(
        self,
        doc_id: str,
        file_name: str,
        subject: str,
        file_path: str,
        page_count: int,
        scanned_pages: Sequence[int] = (),
        ocr_pages: Sequence[int] = (),
        warnings: Sequence[str] = (),
    ) -> DocumentRecord:
        created_at = datetime.now(timezone.utc).isoformat()
        scanned_list = list(scanned_pages)
        ocr_list = list(ocr_pages)
        warnings_list = list(warnings)

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO documents (
                    doc_id, file_name, subject, file_path, page_count,
                    scanned_pages, ocr_pages, warnings, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    doc_id,
                    file_name,
                    subject,
                    file_path,
                    page_count,
                    json.dumps(scanned_list),
                    json.dumps(ocr_list),
                    json.dumps(warnings_list),
                    created_at,
                ),
            )

        return DocumentRecord(
            doc_id=doc_id,
            file_name=file_name,
            subject=subject,
            file_path=file_path,
            page_count=page_count,
            scanned_pages=scanned_list,
            ocr_pages=ocr_list,
            warnings=warnings_list,
            created_at=created_at,
        )

    def save_parent_chunks(self, parents: Sequence[ParentChunkRecord]) -> None:
        if not parents:
            return
        with self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO parent_chunks (
                    parent_id, doc_id, subject, file_name,
                    page_number, page_numbers, heading, content, token_count
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        p.parent_id,
                        p.doc_id,
                        p.subject,
                        p.file_name,
                        p.page_number,
                        json.dumps(p.page_numbers),
                        p.heading,
                        p.content,
                        p.token_count,
                    )
                    for p in parents
                ],
            )

    def save_child_chunks(self, children: Sequence[ChildChunkRecord]) -> None:
        if not children:
            return
        with self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO child_chunks (
                    child_id, parent_id, doc_id, subject, file_name,
                    page_number, page_numbers, heading, content, token_count
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        c.child_id,
                        c.parent_id,
                        c.doc_id,
                        c.subject,
                        c.file_name,
                        c.page_number,
                        json.dumps(c.page_numbers),
                        c.heading,
                        c.content,
                        c.token_count,
                    )
                    for c in children
                ],
            )

    def get_document(self, doc_id: str) -> Optional[DocumentRecord]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM documents WHERE doc_id = ?",
                (doc_id,),
            ).fetchone()
        if row is None:
            return None
        return self._row_to_document(row)

    def list_documents(self, subject: Optional[str] = None) -> list[DocumentRecord]:
        with self._connect() as conn:
            if subject:
                rows = conn.execute(
                    "SELECT * FROM documents WHERE subject = ? ORDER BY created_at DESC",
                    (subject,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM documents ORDER BY created_at DESC"
                ).fetchall()
        return [self._row_to_document(row) for row in rows]

    def get_parent_chunks_by_ids(
        self, parent_ids: Sequence[str]
    ) -> dict[str, ParentChunkRecord]:
        if not parent_ids:
            return {}
        unique_ids = list(dict.fromkeys(parent_ids))
        placeholders = ",".join("?" for _ in unique_ids)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM parent_chunks WHERE parent_id IN ({placeholders})",
                unique_ids,
            ).fetchall()
        return {
            row["parent_id"]: ParentChunkRecord(
                parent_id=row["parent_id"],
                doc_id=row["doc_id"],
                subject=row["subject"],
                file_name=row["file_name"],
                page_number=row["page_number"],
                page_numbers=json.loads(row["page_numbers"]),
                heading=row["heading"],
                content=row["content"],
                token_count=row["token_count"],
            )
            for row in rows
        }

    def list_parent_chunks(
        self,
        subject: Optional[str] = None,
        doc_id: Optional[str] = None,
    ) -> list[ParentChunkRecord]:
        clauses: list[str] = []
        params: list[Any] = []
        if subject:
            clauses.append("subject = ?")
            params.append(subject)
        if doc_id:
            clauses.append("doc_id = ?")
            params.append(doc_id)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM parent_chunks {where_sql} ORDER BY doc_id ASC, page_number ASC, rowid ASC",
                params,
            ).fetchall()

        return [
            ParentChunkRecord(
                parent_id=row["parent_id"],
                doc_id=row["doc_id"],
                subject=row["subject"],
                file_name=row["file_name"],
                page_number=row["page_number"],
                page_numbers=json.loads(row["page_numbers"]),
                heading=row["heading"],
                content=row["content"],
                token_count=row["token_count"],
            )
            for row in rows
        ]

    def list_child_chunks(
        self,
        subject: Optional[str] = None,
        doc_id: Optional[str] = None,
    ) -> list[ChildChunkRecord]:
        clauses: list[str] = []
        params: list[Any] = []
        if subject:
            clauses.append("subject = ?")
            params.append(subject)
        if doc_id:
            clauses.append("doc_id = ?")
            params.append(doc_id)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM child_chunks {where_sql} ORDER BY rowid ASC",
                params,
            ).fetchall()

        return [
            ChildChunkRecord(
                child_id=row["child_id"],
                parent_id=row["parent_id"],
                doc_id=row["doc_id"],
                subject=row["subject"],
                file_name=row["file_name"],
                page_number=row["page_number"],
                page_numbers=json.loads(row["page_numbers"]),
                heading=row["heading"],
                content=row["content"],
                token_count=row["token_count"],
            )
            for row in rows
        ]

    def delete_document(self, doc_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM documents WHERE doc_id = ?", (doc_id,))

    def rename_subject(self, old_subject: str, new_subject: str) -> int:
        old_prefix = f"[{old_subject} | "
        new_prefix = f"[{new_subject} | "
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE documents SET subject = ? WHERE subject = ?",
                (new_subject, old_subject),
            )
            for table in ("parent_chunks", "child_chunks"):
                conn.execute(
                    f"""
                    UPDATE {table}
                    SET subject = ?,
                        content = CASE
                            WHEN substr(content, 1, ?) = ?
                            THEN ? || substr(content, ? + 1)
                            ELSE content
                        END
                    WHERE subject = ?
                    """,
                    (
                        new_subject,
                        len(old_prefix),
                        old_prefix,
                        new_prefix,
                        len(old_prefix),
                        old_subject,
                    ),
                )
            return int(cur.rowcount)

    def get_subject_counts(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT subject, COUNT(*) AS document_count, COALESCE(SUM(page_count), 0) AS total_pages
                FROM documents
                GROUP BY subject
                ORDER BY subject COLLATE NOCASE ASC
                """
            ).fetchall()
        return [
            {
                "subject": str(row["subject"]),
                "document_count": int(row["document_count"]),
                "total_pages": int(row["total_pages"]),
            }
            for row in rows
        ]

    def save_share(
        self,
        share_id: str,
        title: str,
        subject: Optional[str],
        messages: Sequence[dict[str, Any]],
    ) -> dict[str, Any]:
        created_at = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO shares (share_id, title, subject, messages_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (share_id, title, subject, json.dumps(list(messages)), created_at),
            )
        return {
            "share_id": share_id,
            "title": title,
            "subject": subject,
            "messages": list(messages),
            "created_at": created_at,
        }

    def get_share(self, share_id: str) -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM shares WHERE share_id = ?",
                (share_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "share_id": str(row["share_id"]),
            "title": str(row["title"]),
            "subject": row["subject"],
            "messages": json.loads(row["messages_json"]),
            "created_at": str(row["created_at"]),
        }

    def get_stats(self) -> dict[str, int]:
        with self._connect() as conn:
            docs_count = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
            parents_count = conn.execute("SELECT COUNT(*) FROM parent_chunks").fetchone()[0]
            children_count = conn.execute("SELECT COUNT(*) FROM child_chunks").fetchone()[0]
        return {
            "documents_count": int(docs_count),
            "parent_chunks_count": int(parents_count),
            "child_chunks_count": int(children_count),
        }

    @staticmethod
    def _row_to_document(row: sqlite3.Row) -> DocumentRecord:
        return DocumentRecord(
            doc_id=row["doc_id"],
            file_name=row["file_name"],
            subject=row["subject"],
            file_path=row["file_path"],
            page_count=row["page_count"],
            scanned_pages=json.loads(row["scanned_pages"]),
            ocr_pages=json.loads(row["ocr_pages"]),
            warnings=json.loads(row["warnings"]),
            created_at=row["created_at"],
        )
