"""Upload and download links for HTTP clients.

A link token is `secrets.token_urlsafe(32)` and is kept only as a SHA-256 hash, in memory. An
upload link is bound to its checked submission (engine, language, formats, options) and its
file names; it takes uploads for its lifetime, one request at a time, and each file name once.
An attempt that reached the backend uses up its name whatever the outcome. Results are kept by
`upload_id` beyond the link's lifetime. A download link streams one backend artifact for its
lifetime. A restart forgets everything here; the backend keeps the transcriptions.

Adapted from mx-tts-mcp `src/mx_tts_mcp/files/links.py` (fa2fd6c): one operation (a
transcription), and each grant carries the request it will submit.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from ..backend.errors import Category
from ..backend.models import SubmitFields
from ..tasks.common import TaskError

UploadStatus = Literal[
    "waiting", "receiving", "partial", "done", "failed", "partly_failed", "expired",
    "partly_expired",
]  # fmt: skip
MAX_DOWNLOAD_LINKS = 500
MAX_FILES_PER_LINK = 10
_URL_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def check_upload_name(name: str) -> None:
    """A plain file name: no folders, dots-only names, control characters or quotes."""
    if (
        not name
        or len(name) > 200
        or name in (".", "..")
        or any(c in name for c in "/\\\"'")
        or any(ord(c) < 32 or ord(c) == 127 for c in name)
    ):
        raise TaskError(Category.INVALID, f"{name[:80]!r} isn't a plain file name")


def url_safe_name(name: str) -> str:
    """The file name as it appears in a URL: ASCII letters, digits, `.`, `_`, `-`."""
    cleaned = _URL_SAFE.sub("_", name).strip("._") or "download"
    return cleaned[:150]


@dataclass
class UploadGrant:
    upload_id: str
    client: str
    fields: SubmitFields
    file_names: list[str]
    limit_bytes: int
    expires_at: float
    resubmit: bool = False  # used only when uploads are spooled and hashed
    remaining: set[str] = field(default_factory=set)
    busy: bool = False
    results: dict[str, dict[str, Any]] = field(default_factory=dict)  # file name -> outcome

    def status(self, now: float) -> UploadStatus:
        if self.busy:
            return "receiving"
        if self.remaining and now >= self.expires_at:
            return "expired" if not self.results else "partly_expired"
        if not self.results:
            return "waiting"
        if self.remaining:
            return "partial"
        outcomes = {r.get("status") for r in self.results.values()}
        if outcomes == {"failed"}:
            return "failed"
        return "done" if outcomes == {"done"} else "partly_failed"


@dataclass
class DownloadGrant:
    path: dict[str, str]  # the artifact route's path parameters: job_id and fmt
    url_name: str  # the name in the URL, URL- and header-safe
    filename: str  # the name offered to the browser
    expires_at: float


class UploadLinks:
    def __init__(
        self,
        ttl_s: float,
        result_ttl_s: float,
        per_client: int,
        total: int,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.ttl_s, self.result_ttl_s = ttl_s, result_ttl_s
        self.per_client, self.total = per_client, total
        self.clock = clock
        self._by_hash: dict[str, UploadGrant] = {}
        self._by_id: dict[str, UploadGrant] = {}

    def _purge(self) -> None:
        now = self.clock()
        for token_hash, grant in list(self._by_hash.items()):
            if now >= grant.expires_at and not grant.busy:
                del self._by_hash[token_hash]
        for upload_id, grant in list(self._by_id.items()):
            if now >= grant.expires_at + self.result_ttl_s and not grant.busy:
                del self._by_id[upload_id]

    def _open(self, grant: UploadGrant) -> bool:
        return bool(grant.remaining) and self.clock() < grant.expires_at

    def create(
        self,
        client: str,
        fields: SubmitFields,
        file_names: list[str],
        limit_bytes: int,
        resubmit: bool = False,
    ) -> tuple[str, UploadGrant]:
        if not file_names or len(file_names) > MAX_FILES_PER_LINK:
            raise TaskError(
                Category.INVALID, f"give 1 to {MAX_FILES_PER_LINK} file names per upload link"
            )
        for name in file_names:
            check_upload_name(name)
        if len(set(file_names)) != len(file_names):
            raise TaskError(Category.INVALID, "file names must be distinct")
        self._purge()
        open_links = [g for g in self._by_hash.values() if self._open(g)]
        if len(open_links) >= self.total:
            raise TaskError(Category.CONFLICT, "too many upload links are open; try again shortly")
        if sum(1 for g in open_links if g.client == client) >= self.per_client:
            raise TaskError(
                Category.CONFLICT,
                f"this client has {self.per_client} upload links open; use or let one expire first",
            )
        token = secrets.token_urlsafe(32)
        grant = UploadGrant(
            upload_id=secrets.token_hex(8),
            client=client,
            fields=fields,
            file_names=list(file_names),
            limit_bytes=limit_bytes,
            expires_at=self.clock() + self.ttl_s,
            resubmit=resubmit,
            remaining=set(file_names),
        )
        self._by_hash[hash_token(token)] = grant
        self._by_id[grant.upload_id] = grant
        return token, grant

    def for_token(self, token: str) -> UploadGrant | None:
        """The grant behind a link that still takes uploads, else None."""
        self._purge()
        grant = self._by_hash.get(hash_token(token))
        return grant if grant is not None and self._open(grant) else None

    def by_id(self, upload_id: str, client: str) -> UploadGrant | None:
        """A grant by its non-secret id, for the client that made it, while results are kept."""
        self._purge()
        grant = self._by_id.get(upload_id)
        return grant if grant is not None and grant.client == client else None


class DownloadLinks:
    def __init__(self, ttl_s: float, clock: Callable[[], float] = time.monotonic) -> None:
        self.ttl_s = ttl_s
        self.clock = clock
        self._by_hash: dict[str, DownloadGrant] = {}

    def _purge(self) -> None:
        now = self.clock()
        for token_hash, grant in list(self._by_hash.items()):
            if now >= grant.expires_at:
                del self._by_hash[token_hash]
        while len(self._by_hash) >= MAX_DOWNLOAD_LINKS:  # drop the oldest
            del self._by_hash[next(iter(self._by_hash))]

    def create(self, path: dict[str, str], url_name: str, filename: str) -> str:
        self._purge()
        token = secrets.token_urlsafe(32)
        grant = DownloadGrant(dict(path), url_name, filename, self.clock() + self.ttl_s)
        self._by_hash[hash_token(token)] = grant
        return token

    def for_token(self, token: str) -> DownloadGrant | None:
        grant = self._by_hash.get(hash_token(token))
        if grant is None or self.clock() >= grant.expires_at:
            return None
        return grant
