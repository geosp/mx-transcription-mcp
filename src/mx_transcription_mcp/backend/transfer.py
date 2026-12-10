"""Streaming transfers: media into a multipart submission, artifacts into files.

`MultipartUpload` wraps any async byte stream (a local file over stdio, or the body of an
upload-link request over HTTP) as the `file` part of `POST /api/v1/transcriptions`, after every
form field, which the backend requires. It never holds more than one chunk, counts bytes
against the backend's limit and hashes them on the way.

Downloads land in a temp file beside the target, are checked against the size and SHA-256 the
backend lists, and are hard-linked into place, which fails if the name exists, so
`overwrite=False` can't be beaten by a race.

Adapted from mx-tts-mcp `src/mx_tts_mcp/backend/transfer.py` and the `multipart()` helper of
`src/mx_tts_mcp/files/transfer_routes.py` (fa2fd6c); hashing and integrity checks are new.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import secrets
import tempfile
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .client import BackendClient
from .errors import BackendError, Category

CHUNK = 256 * 1024


class TooLarge(Exception):
    """The upload passed the backend's limit while streaming."""


def _field(boundary: str, name: str, value: str) -> bytes:
    return (
        f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'
    ).encode()


@dataclass
class MultipartUpload:
    """One multipart body: `fields` first, then `body` as the file part named `filename`."""

    fields: dict[str, str]
    filename: str
    content_type: str
    body: AsyncIterator[bytes]
    limit: int
    declared_size: int | None = None
    sent: int = 0
    _hash: Any = field(default_factory=hashlib.sha256)
    boundary: str = field(default_factory=lambda: secrets.token_hex(16))

    def __post_init__(self) -> None:
        # Names, the file name and the content type go into part headers; values are part
        # bodies, where only the boundary itself could end them early.
        for header_value in (self.filename, self.content_type, *self.fields):
            if any(c in header_value for c in '\r\n"'):
                raise ValueError("multipart header values must not hold quotes or line breaks")
        if any(self.boundary in value for value in self.fields.values()):
            raise ValueError("a multipart field value holds the boundary")
        self._head = b"".join(_field(self.boundary, k, v) for k, v in self.fields.items())
        self._head += (
            f'--{self.boundary}\r\nContent-Disposition: form-data; name="file"; '
            f'filename="{self.filename}"\r\nContent-Type: {self.content_type}\r\n\r\n'
        ).encode()
        self._tail = f"\r\n--{self.boundary}--\r\n".encode()

    @property
    def headers(self) -> dict[str, str]:
        headers = {"Content-Type": f"multipart/form-data; boundary={self.boundary}"}
        if self.declared_size is not None:
            length = len(self._head) + self.declared_size + len(self._tail)
            headers["Content-Length"] = str(length)
        return headers

    @property
    def sha256(self) -> str:
        """The SHA-256 of the file bytes sent so far (all of them once the stream ends)."""
        return str(self._hash.hexdigest())

    async def stream(self) -> AsyncIterator[bytes]:
        yield self._head
        async for chunk in self.body:
            self.sent += len(chunk)
            if self.sent > self.limit:
                raise TooLarge()
            self._hash.update(chunk)
            yield chunk
        yield self._tail


async def file_chunks(
    path: Path, on_progress: Callable[[int, int], Any] | None = None
) -> AsyncIterator[bytes]:
    """A local file's bytes, read off the event loop one chunk at a time."""
    total = path.stat().st_size
    done = 0
    with path.open("rb") as handle:
        while True:
            chunk = await asyncio.to_thread(handle.read, CHUNK)
            if not chunk:
                return
            done += len(chunk)
            if on_progress is not None:
                on_progress(done, total)
            yield chunk


def _hash_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


async def sha256_file(path: Path) -> tuple[str, int]:
    """The SHA-256 and size of a local file, computed in a worker thread."""
    return await asyncio.to_thread(_hash_file, path)


def _place_exclusively(tmp: Path, target: Path) -> None:
    """Move `tmp` to `target` only if `target` doesn't exist, without a check-then-move race."""
    exists = BackendError(Category.INVALID, f"{target.name} already exists; pass overwrite=true")
    try:
        os.link(tmp, target)
    except FileExistsError:
        raise exists from None
    except OSError:
        # No hard links here (some network and FAT filesystems): claim the name exclusively,
        # then replace the empty claim with the finished file.
        try:
            os.close(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        except FileExistsError:
            raise exists from None
        os.replace(tmp, target)
        return
    tmp.unlink()


@dataclass
class Saved:
    path: Path
    size: int
    sha256: str
    content_type: str


async def download_to(
    client: BackendClient,
    name: str,
    path: dict[str, str],
    target: Path,
    *,
    expected_size: int | None = None,
    expected_sha256: str | None = None,
    overwrite: bool = False,
) -> Saved:
    """Stream a backend file to `target`, verify it, and leave nothing behind if it fails."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and not overwrite:
        raise BackendError(Category.INVALID, f"{target.name} already exists; pass overwrite=true")
    fd, tmp_name = tempfile.mkstemp(prefix=".part-", dir=target.parent)
    tmp = Path(tmp_name)
    size = 0
    digest = hashlib.sha256()
    try:
        with os.fdopen(fd, "wb") as out:
            async with client.stream(name, path) as response:
                content_type = response.headers.get("content-type", "application/octet-stream")
                async for chunk in response.aiter_bytes(CHUNK):
                    await asyncio.to_thread(out.write, chunk)
                    digest.update(chunk)
                    size += len(chunk)
        sha256 = digest.hexdigest()
        if (expected_size is not None and size != expected_size) or (
            expected_sha256 is not None and sha256 != expected_sha256
        ):
            raise BackendError(
                Category.BACKEND_UNAVAILABLE,
                "the download didn't match the backend's listing (size or SHA-256); "
                "nothing was saved",
            )
        if overwrite:
            os.replace(tmp, target)
        else:
            _place_exclusively(tmp, target)
        return Saved(target, size, sha256, content_type.split(";")[0].strip())
    finally:
        if tmp.exists():
            tmp.unlink()
