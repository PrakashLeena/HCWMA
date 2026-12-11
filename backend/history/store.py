"""Conversation store: SQLite in the HCWMA data folder (never in the repository).

History is data, never instructions (docs/memory-policy.md): what is read back is shown to the
owner, and a bounded, quoted slice of it is given to the Router and the active agent as context
(`recent_context`). Nothing here can change a permission, a tier or an approval.

- Titles are the first message, shortened by code (no model call).
- Deleting a conversation removes its rows and its search-index rows (a real delete: history is
  HCWMA's own data, not a user file).
- Retention: keep forever by default; the owner can choose 30 / 90 / 365 days.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from memory.config import resolve_data_dir

DB_NAME = "history.sqlite3"
TITLE_CHARS = 60
NEW_TITLE = "New chat"
RETENTION_CHOICES: tuple[int | None, ...] = (None, 30, 90, 365)
# Context given to the model (the CPU model needs short prompts): the last few turns, each cut,
# within a total character budget (about 4 characters per token).
CONTEXT_TURNS = 6
CONTEXT_TURN_CHARS = 400
CONTEXT_TOTAL_CHARS = 1600
MAX_MESSAGE_CHARS = 20_000
MAX_SEARCH_RESULTS = 50

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    meta TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS messages_conversation ON messages(conversation_id, id);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
FTS = (
    "CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5("
    "content, conversation_id UNINDEXED, tokenize='unicode61')"
)


class ConversationInfo(BaseModel):
    id: str
    title: str
    created_at: str
    updated_at: str
    messages: int = 0


class StoredMessage(BaseModel):
    id: int
    role: str
    content: str
    created_at: str
    meta: dict[str, Any] = Field(default_factory=dict)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def make_title(text: str) -> str:
    """The first message, whitespace collapsed, cut at a word boundary (no model call)."""
    flat = re.sub(r"\s+", " ", text).strip()
    if not flat:
        return NEW_TITLE
    if len(flat) <= TITLE_CHARS:
        return flat
    cut = flat[:TITLE_CHARS].rsplit(" ", 1)[0] or flat[:TITLE_CHARS]
    return cut.rstrip(".,;:!? ") + "…"


def _fts_query(text: str) -> str:
    """Every word as a quoted prefix term: owner text can never be FTS syntax."""
    words = re.findall(r"\w+", text, flags=re.UNICODE)
    return " ".join(f'"{w}"*' for w in words[:10])


class HistoryStore:
    def __init__(self, data_dir: Path | None = None) -> None:
        self._data_dir = data_dir
        self._lock = threading.RLock()
        self._ready = False
        self._last_purge = 0.0

    @property
    def path(self) -> Path:
        return (self._data_dir or resolve_data_dir()) / DB_NAME

    def _connect(self) -> sqlite3.Connection:
        path = self.path
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        if not self._ready:
            conn.executescript(SCHEMA)
            conn.execute(FTS)
            conn.commit()
            self._ready = True
        return conn

    # ---------- conversations ----------

    def create(self, title: str = NEW_TITLE) -> ConversationInfo:
        now, cid = _now(), str(uuid.uuid4())
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO conversations(id, title, created_at, updated_at) VALUES (?,?,?,?)",
                (cid, make_title(title) if title != NEW_TITLE else NEW_TITLE, now, now),
            )
        return self.get(cid)  # type: ignore[return-value]

    def get(self, conversation_id: str) -> ConversationInfo | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT c.*, (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id)"
                " AS messages FROM conversations c WHERE c.id = ?",
                (conversation_id,),
            ).fetchone()
        return ConversationInfo(**dict(row)) if row else None

    def list(self, query: str = "") -> list[ConversationInfo]:
        """Newest first. With `query`: conversations whose title or messages match."""
        sql = (
            "SELECT c.*, (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id)"
            " AS messages FROM conversations c"
        )
        args: list[Any] = []
        match = _fts_query(query)
        if query.strip():
            if not match:
                return []
            sql += (
                " WHERE c.id IN (SELECT conversation_id FROM messages_fts"
                " WHERE messages_fts MATCH ?)"
                " OR c.title LIKE ? ESCAPE '\\'"
            )
            like = query.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            args += [match, f"%{like}%"]
        sql += " ORDER BY c.updated_at DESC, c.rowid DESC LIMIT ?"
        args.append(MAX_SEARCH_RESULTS if query.strip() else 500)
        with self._lock, self._connect() as conn:
            rows = conn.execute(sql, args).fetchall()
        return [ConversationInfo(**dict(r)) for r in rows]

    def rename(self, conversation_id: str, title: str) -> ConversationInfo | None:
        title = re.sub(r"\s+", " ", title).strip()[: TITLE_CHARS * 2]
        if not title:
            return self.get(conversation_id)
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE conversations SET title = ? WHERE id = ?", (title, conversation_id)
            )
        return self.get(conversation_id)

    def delete(self, conversation_id: str) -> bool:
        """Remove the conversation, its messages and its search-index rows."""
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM messages_fts WHERE conversation_id = ?", (conversation_id,))
            cur = conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
            return cur.rowcount > 0

    # ---------- messages ----------

    def add_turn(
        self,
        conversation_id: str,
        user_text: str,
        reply_text: str,
        reply_meta: dict[str, Any] | None = None,
        user_meta: dict[str, Any] | None = None,
    ) -> ConversationInfo:
        """Store the owner's message and HCWMA's reply together, after the reply exists (a
        refused request leaves no trace, so Retry does not duplicate it)."""
        now = _now()
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT title, (SELECT COUNT(*) FROM messages WHERE conversation_id = ?) AS n"
                " FROM conversations WHERE id = ?",
                (conversation_id, conversation_id),
            ).fetchone()
            if row is None:
                raise KeyError(conversation_id)
            for role, text, meta in (
                ("user", user_text, user_meta or {}),
                ("assistant", reply_text, reply_meta or {}),
            ):
                text = text[:MAX_MESSAGE_CHARS]
                cur = conn.execute(
                    "INSERT INTO messages(conversation_id, role, content, created_at, meta)"
                    " VALUES (?,?,?,?,?)",
                    (conversation_id, role, text, now, json.dumps(meta)),
                )
                conn.execute(
                    "INSERT INTO messages_fts(rowid, content, conversation_id) VALUES (?,?,?)",
                    (cur.lastrowid, text, conversation_id),
                )
            title = make_title(user_text) if row["n"] == 0 and row["title"] == NEW_TITLE else None
            conn.execute(
                "UPDATE conversations SET updated_at = ?, title = COALESCE(?, title) WHERE id = ?",
                (now, title, conversation_id),
            )
        return self.get(conversation_id)  # type: ignore[return-value]

    def messages(self, conversation_id: str) -> list[StoredMessage]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id, role, content, created_at, meta FROM messages"
                " WHERE conversation_id = ? ORDER BY id",
                (conversation_id,),
            ).fetchall()
        out = []
        for r in rows:
            try:
                meta = json.loads(r["meta"])
            except ValueError:
                meta = {}
            out.append(StoredMessage(**{**dict(r), "meta": meta if isinstance(meta, dict) else {}}))
        return out

    def recent_turns(self, conversation_id: str, turns: int = CONTEXT_TURNS) -> list[StoredMessage]:
        """The last few turns, each cut to a short length, within a total character budget.
        Newest turns win; the result is in conversation order."""
        picked: list[StoredMessage] = []
        total = 0
        for message in reversed(self.messages(conversation_id)[-turns:]):
            text = message.content.strip()
            if len(text) > CONTEXT_TURN_CHARS:
                text = text[:CONTEXT_TURN_CHARS].rstrip() + "…"
            if total + len(text) > CONTEXT_TOTAL_CHARS and picked:
                break
            total += len(text)
            picked.append(message.model_copy(update={"content": text}))
        return list(reversed(picked))

    # ---------- export ----------

    def export_markdown(self, conversation_id: str) -> str | None:
        info = self.get(conversation_id)
        if info is None:
            return None
        lines = [f"# {info.title}", "", f"Started {info.created_at} · HCWMA", ""]
        for m in self.messages(conversation_id):
            who = "You" if m.role == "user" else "HCWMA"
            lines += [f"**{who}** ({m.created_at})", "", m.content, ""]
        return "\n".join(lines)

    # ---------- retention ----------

    def retention_days(self) -> int | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = 'retention_days'").fetchone()
        if row is None or row["value"] == "forever":
            return None
        try:
            days = int(row["value"])
        except ValueError:
            return None
        return days if days in RETENTION_CHOICES else None

    def set_retention_days(self, days: int | None) -> None:
        if days not in RETENTION_CHOICES:
            raise ValueError("retention must be forever, 30, 90 or 365 days")
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO settings(key, value) VALUES ('retention_days', ?)"
                " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                ("forever" if days is None else str(days),),
            )
        self.purge_expired()

    def purge_expired(self, now: datetime | None = None) -> list[str]:
        """Delete conversations not touched for the retention period. Returns their ids."""
        days = self.retention_days()
        if days is None:
            return []
        cutoff = ((now or datetime.now(timezone.utc)) - timedelta(days=days)).isoformat(
            timespec="seconds"
        )
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT id FROM conversations WHERE updated_at < ?", (cutoff,))
            ids = [r["id"] for r in rows]
        for cid in ids:
            self.delete(cid)
        return ids
