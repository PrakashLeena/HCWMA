"""Where uploaded copies live: `workspace/uploads/<conversation-id>/<id>__<safe name>`.

- The copy is HCWMA's own; the original on the PC is never read or changed (the browser sends
  the bytes, the page never gives a path).
- The folder is gitignored (`workspace/`).
- Attachment ids are random: an agent can only name a file whose id it was given in the message.
- Deleting a conversation moves its upload folder to the Recycle Bin (rule 9).
"""

from __future__ import annotations

import re
import uuid
from pathlib import Path

from pydantic import BaseModel
from send2trash import send2trash

from backend.uploads.kinds import (
    UploadRefused,
    check_content,
    check_limits,
    human_size,
    kind_of,
    safe_name,
)

UPLOADS_DIR = "uploads"
ID_RE = re.compile(r"^[0-9a-f]{12}$")
CONVERSATION_RE = re.compile(r"^[A-Za-z0-9-]{8,64}$")
SUPPORTED = "images (png, jpg, webp), PDF, Word (.docx), text, Markdown, CSV, Excel (.xlsx), code"


class Attachment(BaseModel):
    id: str
    name: str
    kind: str
    size: int

    @property
    def label(self) -> str:
        """What the Router sees: the type, name and size only, never the content."""
        return f"{self.name} ({self.kind}, {human_size(self.size)}, id {self.id})"


class UploadStore:
    def __init__(self, workspace: Path) -> None:
        self.root = workspace / UPLOADS_DIR

    def _folder(self, conversation_id: str) -> Path:
        if not CONVERSATION_RE.match(conversation_id):
            raise UploadRefused("no such conversation")
        return self.root / conversation_id

    def save(self, conversation_id: str, name: str, data: bytes) -> Attachment:
        clean = safe_name(name)
        kind = kind_of(clean)
        if kind is None:
            raise UploadRefused(f"'{clean}' is not a type HCWMA reads: {SUPPORTED}")
        check_limits([len(data)])
        check_content(clean, kind, data)
        folder = self._folder(conversation_id)
        folder.mkdir(parents=True, exist_ok=True)
        attachment_id = uuid.uuid4().hex[:12]
        (folder / f"{attachment_id}__{clean}").write_bytes(data)
        return Attachment(id=attachment_id, name=clean, kind=kind, size=len(data))

    def find(self, attachment_id: str) -> tuple[Path, Attachment] | None:
        """The stored copy for an id, in any conversation. Only an exact 12-hex id matches."""
        if not ID_RE.match(attachment_id) or not self.root.is_dir():
            return None
        for path in self.root.glob(f"*/{attachment_id}__*"):
            if path.is_file() and not path.is_symlink():
                name = path.name.split("__", 1)[1]
                kind = kind_of(name)
                if kind:
                    return path, Attachment(
                        id=attachment_id, name=name, kind=kind, size=path.stat().st_size
                    )
        return None

    def in_conversation(self, conversation_id: str, attachment_id: str) -> Attachment | None:
        found = self.find(attachment_id)
        if found is None or found[0].parent.name != conversation_id:
            return None
        return found[1]

    def delete_conversation(self, conversation_id: str) -> bool:
        """Move the conversation's uploaded copies to the Recycle Bin."""
        try:
            folder = self._folder(conversation_id)
        except UploadRefused:
            return False
        if not folder.is_dir():
            return False
        send2trash(str(folder))
        return True
