"""Configuration: the kit's server section (`MCP_*`) and this server's own
(`MX_TRANSCRIPTION_MCP_*`).

The kit's `BaseServerConfig` binds `0.0.0.0` by default; this server binds `127.0.0.1` unless
`MCP_HOST` says otherwise.

Adapted from mx-tts-mcp `src/mx_tts_mcp/config.py` (fa2fd6c).
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Annotated

from mcp_service_kit import BaseServerConfig
from pydantic import BaseModel, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

DEFAULT_OUTPUT_DIR = Path.home() / ".local" / "share" / "mx-transcription-mcp" / "output"


class ServerConfig(BaseServerConfig):
    """The kit's `MCP_*` settings, with a loopback default bind address."""

    host: str = Field(default="127.0.0.1", description="Bind address for HTTP transport")


class MxtMcpConfig(BaseSettings):
    """Settings read from `MX_TRANSCRIPTION_MCP_*` environment variables."""

    model_config = SettingsConfigDict(env_prefix="MX_TRANSCRIPTION_MCP_", extra="ignore")

    backend_url: str = Field(
        description="Base URL of mx-transcription, for example http://127.0.0.1:8020"
    )
    backend_api_key: SecretStr | None = Field(
        default=None, description="Service key sent to the backend as a Bearer token"
    )
    backend_admin_key: SecretStr | None = Field(
        default=None,
        description="Admin key, used only by configure_engines; keep it separate from the "
        "service key and leave it unset unless admin tools are enabled",
    )
    file_roots: Annotated[list[Path], NoDecode] = Field(
        default_factory=list,
        description="Folders a stdio server may read media from; empty means none",
    )
    output_dir: Path = Field(
        default=DEFAULT_OUTPUT_DIR, description="Where get_artifact saves files over stdio"
    )
    enable_admin_tools: bool = Field(default=False, description="Register configure_engines")
    enable_delete_tools: bool = Field(default=False, description="Register delete_transcription")
    tokens_file: Path | None = Field(
        default=None, description="JSON file of hashed HTTP tokens with names and scopes"
    )
    public_base_url: str | None = Field(
        default=None, description="The URL clients reach this server at, for file links"
    )
    upload_link_ttl_s: float = Field(default=900.0, gt=0, description="Time to start an upload")
    download_link_ttl_s: float = Field(default=900.0, gt=0, description="Download link lifetime")
    upload_result_ttl_s: float = Field(default=86400.0, gt=0, description="How long results stay")
    links_per_client: int = Field(default=5, ge=1, description="Open upload links per client")
    links_total: int = Field(default=20, ge=1, description="Open upload links in all")
    connect_timeout_s: float = Field(default=10.0, gt=0)
    request_timeout_s: float = Field(default=30.0, gt=0)
    transfer_idle_timeout_s: float = Field(
        default=120.0,
        gt=0,
        description="Longest pause in an upload, download or event stream, and the wait for the "
        "backend's answer once a whole upload is sent",
    )
    reuse_scan_limit: int = Field(
        default=200,
        ge=0,
        le=200,
        description="Recent jobs transcribe_media checks for an identical one before uploading; "
        "0 turns the check off (the Idempotency-Key still converges, after an upload)",
    )

    spool_uploads: bool = Field(
        default=False,
        description="Over HTTP, save each upload to a private temporary file and hash it before "
        "submitting, so the same file through any link converges on one job (and a known file "
        "isn't sent to the backend again). Needs free disk space for the uploads in flight",
    )
    spool_dir: Path | None = Field(
        default=None,
        description="An existing folder for spooled uploads; unset means the system's temporary "
        "folder. Files are created 0600 and deleted when each upload ends",
    )

    @field_validator("backend_url")
    @classmethod
    def _strip_slash(cls, value: str) -> str:
        value = value.strip()
        if not value.startswith(("http://", "https://")):
            raise ValueError("MX_TRANSCRIPTION_MCP_BACKEND_URL must start with http:// or https://")
        return value.rstrip("/")

    @field_validator("file_roots", mode="before")
    @classmethod
    def _split_roots(cls, value: object) -> object:
        if isinstance(value, str):
            parts = re.split(f"[,{re.escape(os.pathsep)}]", value)
            return [Path(part.strip()).expanduser() for part in parts if part.strip()]
        return value

    @field_validator("public_base_url")
    @classmethod
    def _base_url(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        value = value.strip().rstrip("/")
        if not value.startswith(("http://", "https://")):
            raise ValueError(
                "MX_TRANSCRIPTION_MCP_PUBLIC_BASE_URL must start with http:// or https://"
            )
        return value

    @field_validator("output_dir", mode="before")
    @classmethod
    def _expand_output(cls, value: object) -> object:
        return Path(value).expanduser() if isinstance(value, str) else value

    @field_validator("spool_dir", mode="before")
    @classmethod
    def _expand_spool(cls, value: object) -> object:
        if isinstance(value, str):
            return Path(value.strip()).expanduser() if value.strip() else None
        return value


def _server() -> ServerConfig:
    return ServerConfig()


def _mxt() -> MxtMcpConfig:
    return MxtMcpConfig()  # type: ignore[call-arg]  # backend_url comes from the environment


class AppConfig(BaseModel):
    """The whole configuration; the kit passes `server` to the server class."""

    server: ServerConfig = Field(default_factory=_server)
    mxt: MxtMcpConfig = Field(default_factory=_mxt)
