"""Read an uploaded file without ever holding more than its limit in memory.

`await file.read()` loads the whole upload before a route can look at its
size, so a route that allows 15 MB still loaded a 100 MB file first.
`read_upload` reads in 1 MB pieces and stops one byte past the limit:

* routes that already check `len(data) > LIMIT` keep their own message,
  because they receive LIMIT + 1 bytes and their check still fires;
* routes with no check of their own pass ``refuse=True`` and get a 413.
"""
from __future__ import annotations

from typing import Any

from fastapi import HTTPException

MB = 1024 * 1024
# Limit for routes that had none: spreadsheets, PDFs and scans people import.
DEFAULT_UPLOAD_LIMIT = 50 * MB
_CHUNK = 1 * MB


def _too_large(upload: Any, limit: int) -> HTTPException:
    name = getattr(upload, "filename", None) or "The file"
    return HTTPException(status_code=413, detail=f"{name} is too large. The limit is {limit // MB} MB.")


async def read_upload(upload: Any, limit: int = DEFAULT_UPLOAD_LIMIT, *, refuse: bool = False) -> bytes:
    size = getattr(upload, "size", None)
    if refuse and isinstance(size, int) and size > limit:
        raise _too_large(upload, limit)
    parts = []
    total = 0
    while total <= limit:
        try:
            chunk = await upload.read(min(_CHUNK, limit + 1 - total))
        except TypeError:
            # An object whose read() takes no size (not a real upload): read it whole.
            data = (await upload.read()) if not parts else b""
            parts.append(data[: limit + 1 - total])
            total += len(parts[-1])
            break
        if not chunk:
            break
        parts.append(chunk)
        total += len(chunk)
    if refuse and total > limit:
        raise _too_large(upload, limit)
    return b"".join(parts)
