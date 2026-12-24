"""Download one pinned file: resume a broken transfer, then check the size and SHA-256.

Importing httpx takes 0.3 s, so `ModelsStore` imports this module only when a file is missing.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import time
from collections.abc import Callable
from pathlib import Path

import httpx

FAILURES = (httpx.HTTPError, OSError, ValueError)
_CHUNK = 1 << 20
_ATTEMPTS = 3


def download(
    url: str,
    size: int,
    sha256: str,
    path: Path,
    progress: Callable[[int], None],
    transport: httpx.BaseTransport | None = None,
) -> None:
    """Put the checked file at `path` or raise one of `FAILURES`.

    The bytes gather in a `.part` file next to it. That file survives a lost connection and even a
    restart of SubGlass, so the next attempt only asks for the rest.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f"{path.name}.part")
    with httpx.Client(follow_redirects=True, timeout=30, transport=transport) as client:
        for attempt in range(_ATTEMPTS):
            try:
                resumed = _fetch(client, url, size, part, progress)
            except httpx.TransportError:
                if attempt == _ATTEMPTS - 1:
                    raise
                time.sleep(0.5 * 2**attempt)
                continue
            if _is_whole(part, size, sha256):
                os.replace(part, path)
                return
            part.unlink(missing_ok=True)
            if not resumed:  # the server has another file, so asking again would not help
                break
    raise ValueError(f"Size or checksum mismatch for {path.name}")


def _fetch(
    client: httpx.Client, url: str, size: int, part: Path, progress: Callable[[int], None]
) -> bool:
    """Add the missing bytes to `part`. True if it began with bytes of an earlier attempt."""
    offset = part.stat().st_size if part.exists() else 0
    if offset > size:
        part.unlink()
        offset = 0
    progress(offset)
    if offset == size:
        return True
    headers = {"Accept-Encoding": "identity"}
    if offset:
        headers["Range"] = f"bytes={offset}-"
    with client.stream("GET", url, headers=headers) as response:
        if offset and response.status_code == 416:  # the server cannot go on from there
            part.unlink()
            return True
        response.raise_for_status()
        if response.status_code != 206:  # it ignored the range and sends the whole file
            offset = 0
        elif response.headers.get("Content-Range") != f"bytes {offset}-{size - 1}/{size}":
            raise ValueError("Unexpected download range")
        _check_space(part, size)
        _write(response, part, offset, size, progress)
    return offset > 0


def _check_space(part: Path, size: int) -> None:
    """Fail before the download, not in the middle of it."""
    old_size = part.stat().st_size if part.exists() else 0
    if shutil.disk_usage(part.parent).free + old_size < size:
        raise OSError(28, "Not enough disk space")  # the panel explains this number


def _write(
    response: httpx.Response, part: Path, offset: int, size: int, progress: Callable[[int], None]
) -> None:
    """Put the answer on the disk a megabyte at a time."""
    done = offset
    with part.open("ab" if offset else "wb") as target:
        for chunk in response.iter_bytes(_CHUNK):
            done += len(chunk)
            if done > size:  # do not let a wrong server fill the disk
                raise ValueError("Unexpected file size")
            target.write(chunk)
            progress(done)


def _is_whole(part: Path, size: int, sha256: str) -> bool:
    """Compare the size first: that is free, while hashing a big model takes seconds."""
    if not part.exists() or part.stat().st_size != size:
        return False
    with part.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest() == sha256
