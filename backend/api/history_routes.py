"""Routes for chat history (Part B). All need the per-install token, like /chat.

History is the owner's own data: list, open, rename, delete, search, export as Markdown, and
the retention setting. Deleting removes the rows and the search index (history is not a user
file). Nothing here is reachable by an agent tool.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from backend.history.store import RETENTION_CHOICES, ConversationInfo, HistoryStore

CONVERSATION_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")


class Rename(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)


class Retention(BaseModel):
    model_config = ConfigDict(extra="forbid")

    retention_days: int | None = None  # None = keep forever


def add_history_routes(
    app: FastAPI,
    require_token: Callable[..., None],
    store: Callable[[], HistoryStore],
    on_delete: Callable[[str], None] | None = None,
) -> None:
    def known(conversation_id: str) -> ConversationInfo:
        if not CONVERSATION_ID.match(conversation_id):
            raise HTTPException(status_code=404, detail="no such conversation")
        info = store().get(conversation_id)
        if info is None:
            raise HTTPException(status_code=404, detail="no such conversation")
        return info

    @app.get("/conversations", dependencies=[Depends(require_token)])
    def list_conversations(q: str = "") -> dict[str, Any]:
        s = store()
        s.purge_expired()
        return {"conversations": [c.model_dump() for c in s.list(q[:200])]}

    @app.post("/conversations", dependencies=[Depends(require_token)])
    def new_conversation() -> dict[str, Any]:
        return store().create().model_dump()

    @app.get("/conversations/{conversation_id}", dependencies=[Depends(require_token)])
    def open_conversation(conversation_id: str) -> dict[str, Any]:
        info = known(conversation_id)
        return {
            "conversation": info.model_dump(),
            "messages": [m.model_dump() for m in store().messages(conversation_id)],
        }

    @app.post("/conversations/{conversation_id}/rename", dependencies=[Depends(require_token)])
    def rename_conversation(conversation_id: str, body: Rename) -> dict[str, Any]:
        known(conversation_id)
        renamed = store().rename(conversation_id, body.title)
        return renamed.model_dump() if renamed else {}

    @app.delete("/conversations/{conversation_id}", dependencies=[Depends(require_token)])
    def delete_conversation(conversation_id: str) -> dict[str, bool]:
        known(conversation_id)
        store().delete(conversation_id)
        if on_delete is not None:
            on_delete(conversation_id)
        return {"deleted": True}

    @app.get("/conversations/{conversation_id}/export", dependencies=[Depends(require_token)])
    def export_conversation(conversation_id: str) -> Response:
        known(conversation_id)
        text = store().export_markdown(conversation_id) or ""
        return Response(
            content=text,
            media_type="text/markdown; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="hcwma-{conversation_id[:8]}.md"'
            },
        )

    @app.get("/history/settings", dependencies=[Depends(require_token)])
    def get_history_settings() -> dict[str, Any]:
        return {
            "retention_days": store().retention_days(),
            "choices": [c for c in RETENTION_CHOICES],
        }

    @app.post("/history/settings", dependencies=[Depends(require_token)])
    def set_history_settings(body: Retention) -> dict[str, Any]:
        if body.retention_days not in RETENTION_CHOICES:
            raise HTTPException(
                status_code=422,
                detail="keep forever, or 30, 90 or 365 days",
            )
        store().set_retention_days(body.retention_days)
        return {"retention_days": store().retention_days()}
