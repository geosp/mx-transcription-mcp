"""HTTP tokens and scopes.

The token file lists SHA-256 hashes of tokens, each with a client name and scopes, and is re-read
when its modification time changes, so a token is revoked without a restart. Tokens are compared
in constant time. Every tool needs its scope over HTTP; over stdio FastMCP skips these checks
(the local user is trusted), and with `--no-auth` only `read` tools run.

Adapted from mx-tts-mcp `src/mx_tts_mcp/auth.py` (fa2fd6c): the scopes are `read`, `write`,
`admin` and `delete` (no `approve`), and the table names this server's tools.
"""

from __future__ import annotations

import hmac
import json
import logging
import os
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from fastmcp.server.auth import AccessToken, AuthContext, TokenVerifier
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from .files.links import hash_token

logger = logging.getLogger(__name__)

Scope = Literal["read", "write", "admin", "delete"]
SCOPES: tuple[Scope, ...] = ("read", "write", "admin", "delete")

TOOL_SCOPES: dict[str, Scope] = {
    "describe_backend": "read",
    "get_work_status": "read",
    "list_transcriptions": "read",
    "get_transcript": "read",
    "get_artifact": "read",
    "check_upload": "read",
    "transcribe_media": "write",
    "transcribe_url": "write",
    "cancel_transcription": "write",
    "delete_transcription": "delete",
    "configure_engines": "admin",
}

__all__ = ["SCOPES", "TOOL_SCOPES", "Scope", "TokenFile", "hash_token", "scope_check"]


class TokenEntry(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    scopes: list[Scope] = Field(min_length=1)


class TokenFileError(ValueError):
    """The token file is missing or malformed. The message names no token."""


class TokenFile:
    """The token file, re-read whenever it changes on disk."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._mtime: int | None = None
        self._entries: list[TokenEntry] = []
        self.load()

    def load(self) -> None:
        try:
            mtime = os.stat(self.path).st_mtime_ns
            raw = json.loads(self.path.read_text())
            entries = TypeAdapter(list[TokenEntry]).validate_python(raw)
        except FileNotFoundError:
            raise TokenFileError(f"token file {self.path} doesn't exist") from None
        except (ValueError, ValidationError) as exc:
            raise TokenFileError(
                f"token file {self.path} is malformed ({type(exc).__name__})"
            ) from None
        if not entries:
            raise TokenFileError(f"token file {self.path} lists no tokens")
        self._entries, self._mtime = entries, mtime

    def _refresh(self) -> None:
        try:
            changed = os.stat(self.path).st_mtime_ns != self._mtime
        except FileNotFoundError:
            self._entries = []  # a deleted file revokes every token
            return
        if changed:
            try:
                self.load()
                logger.info("token file reloaded: %d token(s)", len(self._entries))
            except TokenFileError as exc:
                logger.warning("token file not reloaded: %s; no token is accepted", exc)
                self._entries = []

    def lookup(self, token: str) -> TokenEntry | None:
        self._refresh()
        digest = hash_token(token)
        found = None
        for entry in self._entries:  # every entry is compared, in constant time each
            if hmac.compare_digest(digest, entry.sha256):
                found = entry
        return found


class ScopedTokenVerifier(TokenVerifier):
    """Accepts tokens from the token file and gives them their scopes."""

    def __init__(self, tokens: TokenFile) -> None:
        super().__init__()
        self._tokens = tokens

    async def verify_token(self, token: str) -> AccessToken | None:
        entry = self._tokens.lookup(token)
        if entry is None:
            return None
        return AccessToken(token=token, client_id=entry.name, scopes=list(entry.scopes))


def scope_check(scope: Scope, *, no_auth: bool) -> Callable[[AuthContext], bool]:
    """The per-tool check: the token must carry `scope`; with --no-auth, only read tools run."""

    def check(ctx: AuthContext) -> bool:
        if ctx.token is None:
            return no_auth and scope == "read"
        return scope in ctx.token.scopes

    return check


def client_name(token: AccessToken | None) -> str:
    return token.client_id if token is not None else "local"
