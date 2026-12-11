"""What may be uploaded: allowed types, limits and a check that the bytes match the name.

Uploaded content is untrusted data. This module only decides whether a file is accepted; it
never reads a file as instructions and never runs anything.
"""

from __future__ import annotations

import re
from pathlib import PurePath

MB = 1024 * 1024
MAX_FILE_BYTES = 25 * MB
MAX_MESSAGE_BYTES = 50 * MB
MAX_FILES_PER_MESSAGE = 5
MAX_NAME_CHARS = 80

IMAGE_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
CODE_SUFFIXES = frozenset(
    ".py .js .ts .tsx .jsx .java .c .h .cpp .hpp .cs .go .rs .rb .php .swift .kt .sql .sh "
    ".ps1 .bat .cmd .html .css .json .yaml .yml .toml .xml .ini .cfg .r .lua .dart".split()
)
TEXT_SUFFIXES = frozenset({".txt", ".md", ".log"})

# kind -> what the Router sees ("image", "pdf", "document", "text", "spreadsheet", "code")
KINDS = ("image", "pdf", "document", "text", "spreadsheet", "code")


class UploadRefused(ValueError):
    """The upload is not accepted. The message is safe to show to the owner."""


def safe_name(name: str) -> str:
    """A file name that is plain text and cannot carry instructions or a path: only the last
    part, letters, digits and `._- ()`, at most MAX_NAME_CHARS. File names are untrusted data."""
    base = PurePath(name.replace("\\", "/")).name
    cleaned = re.sub(r"[^\w.\- ()]", "_", base, flags=re.UNICODE).strip(" .")
    cleaned = re.sub(r"_{2,}", "_", cleaned)
    if len(cleaned) > MAX_NAME_CHARS:
        stem, dot, suffix = cleaned.rpartition(".")
        cleaned = (
            (stem[: MAX_NAME_CHARS - len(suffix) - 1] + dot + suffix)
            if dot
            else cleaned[:MAX_NAME_CHARS]
        )
    return cleaned or "file"


def kind_of(name: str) -> str | None:
    suffix = PurePath(name).suffix.lower()
    if suffix in IMAGE_TYPES:
        return "image"
    if suffix == ".pdf":
        return "pdf"
    if suffix == ".docx":
        return "document"
    if suffix in TEXT_SUFFIXES:
        return "text"
    if suffix in (".csv", ".xlsx"):
        return "spreadsheet"
    if suffix in CODE_SUFFIXES:
        return "code"
    return None


def mime_of_image(name: str) -> str:
    return IMAGE_TYPES.get(PurePath(name).suffix.lower(), "application/octet-stream")


def _is_zip(data: bytes) -> bool:
    return data[:4] in (b"PK\x03\x04", b"PK\x05\x06")


def check_content(name: str, kind: str, data: bytes) -> None:
    """The bytes must look like what the name says (a renamed program is refused)."""
    suffix = PurePath(name).suffix.lower()
    if not data:
        raise UploadRefused(f"'{name}' is empty")
    ok = True
    if suffix == ".png":
        ok = data.startswith(b"\x89PNG\r\n\x1a\n")
    elif suffix in (".jpg", ".jpeg"):
        ok = data.startswith(b"\xff\xd8\xff")
    elif suffix == ".webp":
        ok = data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    elif kind == "pdf":
        ok = data.lstrip()[:5] == b"%PDF-"
    elif suffix in (".docx", ".xlsx"):
        ok = _is_zip(data)
    elif kind in ("text", "code") or suffix == ".csv":
        ok = b"\x00" not in data[:4096]  # plain text has no NUL bytes
        if ok and data[:2] == b"MZ":
            ok = False  # a Windows program
    if not ok:
        raise UploadRefused(f"'{name}' does not look like a {suffix} file")


def human_size(size: int) -> str:
    if size >= MB:
        return f"{size / MB:.1f} MB"
    if size >= 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size} B"


def check_limits(sizes: list[int]) -> None:
    if len(sizes) > MAX_FILES_PER_MESSAGE:
        raise UploadRefused(f"at most {MAX_FILES_PER_MESSAGE} files per message")
    if sum(sizes) > MAX_MESSAGE_BYTES:
        raise UploadRefused(f"the files together are larger than {MAX_MESSAGE_BYTES // MB} MB")
    if any(s > MAX_FILE_BYTES for s in sizes):
        raise UploadRefused(f"a file is larger than {MAX_FILE_BYTES // MB} MB")
