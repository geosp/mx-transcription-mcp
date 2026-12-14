"""The MCP service: the backend session factory, the start-up check and tool registration.

Each package in `features/` with a `tool.py` exposing `register_tool(mcp, context)` adds one
tool. Over HTTP the service also adds the upload and download routes.

Adapted from mx-tts-mcp `src/mx_tts_mcp/service.py` (fa2fd6c).
"""

from __future__ import annotations

import asyncio
import importlib
import logging
import pkgutil
import shlex
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, TypeVar

import httpx
from fastmcp import FastMCP
from fastmcp.server.dependencies import get_access_token
from mcp_service_kit import BaseService
from pydantic import BaseModel, Field

from .auth import TOOL_SCOPES, client_name, scope_check
from .backend.errors import BackendError, Category
from .backend.models import SubmitFields
from .backend.sse import MAX_WAIT_S
from .config import AppConfig
from .files.links import DownloadLinks, UploadLinks, url_safe_name
from .files.transfer_routes import Spool, register_routes
from .replies import output_schema
from .tasks.common import Backend, TaskError
from .tasks.times import at_offset

logger = logging.getLogger(__name__)

EXPECTED_API_VERSION = "v1"
EXPECTED_SCHEMA_MAJOR = "1"

F = TypeVar("F", bound=Callable[..., Any])

# The `wait_s` of every tool that waits on backend work.
WaitSeconds = Annotated[
    float,
    Field(ge=0, le=MAX_WAIT_S, description="Seconds to wait for the job to finish (0-60)"),
]


@dataclass
class ServiceContext:
    """What every tool needs: the configuration, backend sessions, links and its scope check."""

    config: AppConfig
    backend: Backend
    uploads: UploadLinks | None = None
    downloads: DownloadLinks | None = None

    @property
    def http(self) -> bool:
        return self.config.server.transport == "http"

    def client(self) -> str:
        """The calling client's name from its token; `local` over stdio or with --no-auth."""
        return client_name(get_access_token())

    def refuse_local_path(self, value: object) -> None:
        """Over HTTP the server never reads a client's path."""
        if self.http and value:
            raise TaskError(
                Category.INVALID,
                "this server is remote and can't read paths on your machine; pass file_names "
                "instead to get an upload link",
            )

    def upload_link(
        self, fields: SubmitFields, file_names: list[str], limit: int, resubmit: bool = False
    ) -> dict[str, Any]:
        assert self.uploads is not None and self.config.mxt.public_base_url
        token, grant = self.uploads.create(self.client(), fields, file_names, limit, resubmit)
        url = f"{self.config.mxt.public_base_url}/uploads/{token}"
        ttl = self.config.mxt.upload_link_ttl_s
        return {
            "upload_url": url,
            "upload_id": grant.upload_id,
            "file_names": list(file_names),
            "expires_in_s": int(ttl),
            "expires_at": at_offset(ttl),
            "max_bytes": limit,
            # Quoted for a POSIX shell, so a name can never become a command.
            "curl": [
                f"curl -T {shlex.quote(name)} {shlex.quote(url + '/')}" for name in file_names
            ],
            "request": fields.model_dump(),
        }

    def download_link(
        self, path: dict[str, str], filename: str, content_type: str
    ) -> dict[str, Any]:
        assert self.downloads is not None and self.config.mxt.public_base_url
        url_name = url_safe_name(filename)
        token = self.downloads.create(path, url_name, filename)
        ttl = self.config.mxt.download_link_ttl_s
        return {
            "download_url": f"{self.config.mxt.public_base_url}/files/{token}/{url_name}",
            "filename": filename,
            "content_type": content_type,
            "expires_in_s": int(ttl),
            "expires_at": at_offset(ttl),
        }

    def tool(self, mcp: FastMCP, *, output: type[BaseModel], **kwargs: Any) -> Callable[[F], Any]:
        """`mcp.tool(...)` with the scope check of the tool's category, advertising the schema of
        `output`, the model its replies are built with (handlers return `ToolResult`, from which
        FastMCP derives no schema)."""

        def decorator(fn: F) -> Any:
            scope = TOOL_SCOPES[fn.__name__]  # every tool has a scope, or this fails loudly
            if self.http:  # stdio trusts the local user
                no_auth = not self.config.server.auth_enabled
                kwargs.setdefault("auth", scope_check(scope, no_auth=no_auth))
            return mcp.tool(output_schema=output_schema(output), **kwargs)(fn)

        return decorator


class MxtMCPService(BaseService):
    def __init__(
        self,
        config: AppConfig,
        transport_factory: Callable[[], httpx.AsyncBaseTransport] | None = None,
    ) -> None:
        self.config = config
        self.context = ServiceContext(config, Backend(config.mxt, transport_factory))
        if config.server.transport == "http":
            mxt = config.mxt
            self.context.uploads = UploadLinks(
                mxt.upload_link_ttl_s, mxt.upload_result_ttl_s, mxt.links_per_client,
                mxt.links_total,
            )  # fmt: skip
            self.context.downloads = DownloadLinks(mxt.download_link_ttl_s)

    def initialize(self) -> None:
        """Check the backend once before serving; a problem is logged, never fatal."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            asyncio.run(self.startup_check())
        else:  # pragma: no cover - only when embedded in a running loop
            logger.info("skipping the start-up backend check inside a running event loop")

    async def startup_check(self) -> list[str]:
        """Warn when the backend is unreachable or speaks another API or schema version."""
        warnings: list[str] = []
        try:
            async with self.context.backend.session() as api:
                version = await api.version()
        except BackendError as exc:
            warnings.append(
                f"backend not usable at start-up ({exc.category}); tools will report it until it is"
            )
        else:
            if version.api_version != EXPECTED_API_VERSION:
                warnings.append(
                    f"backend api_version is {version.api_version!r}, expected "
                    f"{EXPECTED_API_VERSION!r}; some tools may fail"
                )
            if version.transcript_schema_version.split(".")[0] != EXPECTED_SCHEMA_MAJOR:
                warnings.append(
                    f"backend transcript schema is {version.transcript_schema_version!r}, "
                    f"expected {EXPECTED_SCHEMA_MAJOR}.x; transcripts may not read correctly"
                )
        for warning in warnings:
            logger.warning(warning)
        return warnings

    def get_service_name(self) -> str:
        return "mx-transcription"

    def register_mcp_tools(self, mcp: FastMCP) -> None:
        features_path = Path(__file__).parent / "features"
        for _, name, is_pkg in sorted(pkgutil.iter_modules([str(features_path)])):
            if not is_pkg:
                continue
            module = importlib.import_module(f"{__package__}.features.{name}.tool")
            module.register_tool(mcp, self.context)
            logger.debug("registered tool from feature %s", name)
        if self.context.uploads is not None and self.context.downloads is not None:
            mxt = self.config.mxt
            register_routes(
                mcp,
                self.context.backend,
                self.context.uploads,
                self.context.downloads,
                spool=Spool(mxt.spool_dir, mxt.reuse_scan_limit) if mxt.spool_uploads else None,
            )
