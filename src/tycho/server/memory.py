from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path


@dataclass(frozen=True, slots=True)
class MemoryRecord:
    role: str
    content: str
    source: str
    created_at: str


def _utc_iso() -> str:
    return datetime.now(UTC).isoformat()


def _sanitize_fts_query(query: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9_]+", query)
    return " ".join(f'"{tok}"' for tok in tokens)


class MemoryStore:
    def __init__(self, db_path: str | Path) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def available(self) -> bool:
        try:
            with self._connect() as conn:
                conn.execute("SELECT rowid FROM messages_fts LIMIT 1")
            return True
        except sqlite3.Error:
            return False

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    source TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
                    content,
                    user_id UNINDEXED,
                    tokenize='porter unicode61'
                );
                CREATE TABLE IF NOT EXISTS summaries (
                    user_id TEXT PRIMARY KEY,
                    summary TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )

    def add_message(self, user_id: str, source: str, role: str, content: str) -> None:
        now = _utc_iso()
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO messages (user_id, source, role, content, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (user_id, source, role, content, now),
            )
            conn.execute(
                "INSERT INTO messages_fts (rowid, content, user_id) VALUES (?, ?, ?)",
                (cursor.lastrowid, content, user_id),
            )

    def recent_messages(self, user_id: str, limit: int = 12) -> list[MemoryRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT role, content, source, created_at
                FROM messages
                WHERE user_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (user_id, limit),
            ).fetchall()
        return [
            MemoryRecord(
                role=str(r["role"]),
                content=str(r["content"]),
                source=str(r["source"]),
                created_at=str(r["created_at"]),
            )
            for r in reversed(rows)
        ]

    def search(self, user_id: str, query: str, limit: int = 5) -> list[MemoryRecord]:
        safe_query = _sanitize_fts_query(query)
        if not safe_query:
            return []
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT m.role, m.content, m.source, m.created_at
                FROM messages_fts f
                JOIN messages m ON m.id = f.rowid
                WHERE f.user_id = ? AND messages_fts MATCH ?
                ORDER BY bm25(messages_fts)
                LIMIT ?
                """,
                (user_id, safe_query, limit),
            ).fetchall()
        return [
            MemoryRecord(
                role=str(r["role"]),
                content=str(r["content"]),
                source=str(r["source"]),
                created_at=str(r["created_at"]),
            )
            for r in rows
        ]

    def get_summary(self, user_id: str) -> str:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT summary FROM summaries WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        return str(row["summary"]) if row is not None else ""

    def compact_if_needed(
        self,
        user_id: str,
        max_messages: int = 24,
        keep_recent: int = 12,
    ) -> int:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, role, content
                FROM messages
                WHERE user_id = ?
                ORDER BY id ASC
                """,
                (user_id,),
            ).fetchall()
            if len(rows) <= max_messages:
                return 0

            to_compact = rows[:-keep_recent]
            existing = self.get_summary(user_id)
            digest_lines = [f"{r['role']}: {str(r['content'])[:160]}" for r in to_compact]
            combined = "\n".join(filter(None, [existing, *digest_lines]))[-2000:]

            conn.execute(
                """
                INSERT INTO summaries (user_id, summary, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    summary = excluded.summary,
                    updated_at = excluded.updated_at
                """,
                (user_id, combined, _utc_iso()),
            )
            ids = [int(r["id"]) for r in to_compact]
            placeholders = ",".join("?" for _ in ids)
            conn.execute(f"DELETE FROM messages WHERE id IN ({placeholders})", ids)
            conn.execute(f"DELETE FROM messages_fts WHERE rowid IN ({placeholders})", ids)
            return len(ids)
