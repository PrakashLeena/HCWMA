"""Upload endpoints (Part D): POST /conversations/{id}/uploads (raw bytes, name in the query).

The page sends the bytes of a file the owner picked, dropped or pasted. HCWMA keeps its own copy
in `workspace/uploads/<conversation-id>/`; nothing is read from a path the page names.
"""

from __future__ import annotations

from collections.abc import Callable

from fastapi import Depends, FastAPI, HTTPException, Query, Request

from backend.history.store import HistoryStore
from backend.uploads.kinds import MAX_FILE_BYTES, UploadRefused
from backend.uploads.store import CONVERSATION_RE, Attachment, UploadStore
from security.audit.audit_logger import get_audit_logger

CLOUD_NOTICE = (
    "Cloud model is on: when this file is read by an agent that runs in the cloud, its text "
    "(or the picture) is sent to your cloud provider. Local-only agents keep it on this PC."
)


def add_upload_routes(
    app: FastAPI,
    require_token: Callable[..., None],
    uploads: Callable[[], UploadStore],
    history: Callable[[], HistoryStore],
    mode: Callable[[], str],
) -> None:
    @app.post("/conversations/{conversation_id}/uploads", dependencies=[Depends(require_token)])
    async def upload(
        conversation_id: str, request: Request, name: str = Query(min_length=1, max_length=200)
    ) -> dict[str, object]:
        if not CONVERSATION_RE.match(conversation_id) or history().get(conversation_id) is None:
            raise HTTPException(status_code=404, detail="no such conversation")
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > MAX_FILE_BYTES:
            _refuse(name, 0, f"a file is larger than {MAX_FILE_BYTES // 1024 // 1024} MB", 413)
        data = bytearray()
        async for chunk in request.stream():
            data += chunk
            if len(data) > MAX_FILE_BYTES:
                _refuse(
                    name, len(data), f"a file is larger than {MAX_FILE_BYTES // 1048576} MB", 413
                )
        try:
            att = uploads().save(conversation_id, name, bytes(data))
        except UploadRefused as exc:
            _refuse(name, len(data), str(exc), 422)
        get_audit_logger().upload(
            action="save", outcome="ok", name=att.name, kind=att.kind, size=att.size
        )
        return {
            "id": att.id,
            "name": att.name,
            "kind": att.kind,
            "size": att.size,
            "notice": CLOUD_NOTICE if mode() != "local" else "",
        }


def _refuse(name: str, size: int, reason: str, code: int) -> None:
    from backend.uploads.kinds import kind_of, safe_name

    clean = safe_name(name)
    get_audit_logger().upload(
        action="save",
        outcome="refused",
        name=clean,
        kind=kind_of(clean) or "",
        size=size,
        reason=reason,
    )
    raise HTTPException(status_code=code, detail=reason)


def attachment_lines(
    store: UploadStore, conversation_id: str, ids: list[str]
) -> tuple[str, list[Attachment]]:
    """The lines added to the owner's message, or HTTP 422 when an id is not theirs."""
    from agents.router.attachments import attachment_line
    from backend.uploads.kinds import human_size

    lines: list[str] = []
    found: list[Attachment] = []
    for attachment_id in dict.fromkeys(ids):
        hit = store.find(attachment_id)
        if hit is None or hit[0].parent.name != conversation_id:
            raise HTTPException(
                status_code=422, detail="an attached file is not in this conversation"
            )
        path, att = hit
        lines.append(attachment_line(att.name, att.kind, human_size(att.size), str(path)))
        found.append(att)
    return "\n".join(lines), found
