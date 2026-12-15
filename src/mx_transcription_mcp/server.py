"""mx-transcription-mcp: task-oriented MCP tools for mx-transcription.

Run it with:
    mx-transcription-mcp                # stdio
    mx-transcription-mcp --mode stdio
    mx-transcription-mcp --mode http    # needs MX_TRANSCRIPTION_MCP_TOKENS_FILE and
                                        # MX_TRANSCRIPTION_MCP_PUBLIC_BASE_URL

Over stdio, stdout carries the MCP protocol: nothing here prints, and logs go to stderr.

Adapted from mx-tts-mcp `src/mx_tts_mcp/server.py` (fa2fd6c).
"""

from __future__ import annotations

import logging
import os
from typing import Any
from urllib.parse import urlsplit

from fastmcp.server.auth import TokenVerifier
from mcp_service_kit import BaseMCPServer, create_main_with_modes

from . import __version__
from .auth import ScopedTokenVerifier, TokenFile, TokenFileError
from .config import AppConfig, MxtMcpConfig
from .service import MxtMCPService

logger = logging.getLogger(__name__)

# httpx logs every request URL at INFO and httpcore every response's headers at DEBUG, which
# include the backend's Content-Disposition file name. This server's logs carry ids, refs,
# statuses, sizes and durations only, so these stay at WARNING whatever the root level is.
for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)

INTRODUCTION = """\
This server drives mx-transcription, a self-hosted speech-to-text backend, on the user's
behalf: it turns audio and video into timestamped transcripts and subtitle files. It doesn't
summarize, search or analyse transcripts; read the text and do that yourself.

1. describe_backend() shows the engines (state, model, languages, word timestamps, options),
   the artifact formats and the upload limits. Check it before choosing a language or options.
2. transcribe_media(...) checks the request against the engine's live capabilities, gets the
   file to the backend and submits it. A link the backend downloads (a video URL) goes to
   transcribe_url(...) instead: same checks and the same idempotency, so a repeat returns the
   same job and never a second one, safe after a timeout or lost reply.
3. get_work_status(ref, wait_s=60) follows a transcription:<id> ref and waits up to 60 s.
   Refs are backend ids and stay valid across sessions; list_transcriptions finds them.
4. get_transcript(ref) gives a summary plus one bounded piece: segments with timestamps, a
   time range, or plain text. Long transcripts come in pieces; pass next_cursor to continue.
5. get_artifact(ref, format) delivers json, txt, srt or vtt as a file, never inline.
6. cancel_transcription(ref) stops queued or running work.
Every reply ends with a next action. Errors start with a category such as [invalid] or
[not_ready]. Everyone using this server shares one backend account and sees the same
transcriptions.
"""

STDIO_FILES = """\
Files: transcribe_media takes an absolute path inside the server's file roots, never a link;
a link goes to transcribe_url. get_artifact saves into the server's output folder and returns
the path.
"""

HTTP_FILES = """\
Files: transcribe_media takes file_names and returns a short-lived upload link: give it to the
user to open in a browser, or upload with the curl command shown (never ask for the server's
token). Then check_upload(upload_id, wait_s=60) gives each file's transcription ref. A link to
media the backend should fetch goes to transcribe_url, not to an upload link. get_artifact
returns a short-lived download link instead of saving a file.
"""

INSTRUCTIONS = INTRODUCTION + STDIO_FILES
HTTP_INSTRUCTIONS = INTRODUCTION + HTTP_FILES
LOOPBACK = ("127.0.0.1", "localhost", "::1")


class MxtMCPServer(BaseMCPServer):
    @property
    def service_title(self) -> str:
        return "mx-transcription MCP Server"

    @property
    def service_description(self) -> str:
        return "Task-oriented MCP tools for mx-transcription audio and video transcription."

    @property
    def service_version(self) -> str:
        return __version__

    @property
    def instructions(self) -> str:
        return HTTP_INSTRUCTIONS if self.config.transport == "http" else INSTRUCTIONS

    def bootstrap_instructions(self) -> str:
        """Short initialize-time guidance for dynamic discovery (the kit's default).

        Points at get_instructions and search_tools, and carries the rules that must hold
        even when a client never fetches the details.
        """
        return (
            f"{self.service_description}\n\n"
            "This server's tools are hidden until searched. To use them: call "
            "get_instructions for the workflow and file rules, then search_tools with a "
            "description of the task (for example 'transcribe audio file', "
            "'transcribe a video link', 'read transcript', 'download subtitles'), then "
            "call_tool with the tool's name and arguments.\n\n"
            "Rules that always apply: transcripts come back in bounded pieces, so follow "
            "next_cursor instead of asking for everything at once; and calling transcribe_media "
            "or transcribe_url again with the same input and settings returns the same job, so "
            "retry it rather than starting over."
        )

    @property
    def _app_config(self) -> MxtMcpConfig:
        service = self.service
        assert isinstance(service, MxtMCPService)
        return service.config.mxt

    def create_auth_provider(self) -> TokenVerifier | None:
        """Scoped static tokens. Without a token file the kit refuses to serve HTTP."""
        path = self._app_config.tokens_file
        return ScopedTokenVerifier(TokenFile(path)) if path is not None else None

    def validate_configuration(self) -> None:
        if self.config.transport != "http":
            return
        mxt = self._app_config
        if self.config.auth_enabled:
            if mxt.tokens_file is None:
                raise ValueError(
                    "HTTP needs MX_TRANSCRIPTION_MCP_TOKENS_FILE (make tokens with "
                    "mx-transcription-mcp-token), or --no-auth for read-only local use"
                )
            try:
                TokenFile(mxt.tokens_file)
            except TokenFileError as exc:
                raise ValueError(str(exc)) from None
        elif self.config.host not in LOOPBACK:
            raise ValueError("--no-auth serves only on a loopback address; set MCP_HOST=127.0.0.1")
        if mxt.public_base_url is None:
            raise ValueError(
                "HTTP needs MX_TRANSCRIPTION_MCP_PUBLIC_BASE_URL, the address clients reach this "
                "server at"
            )
        spool_dir = mxt.spool_dir if mxt.spool_uploads else None
        if spool_dir is not None and not (
            spool_dir.is_dir() and os.access(spool_dir, os.W_OK | os.X_OK)
        ):
            raise ValueError(
                f"MX_TRANSCRIPTION_MCP_SPOOL_DIR ({spool_dir}) must be an existing folder this "
                "server can write to"
            )

    def http_security(self) -> tuple[list[str], list[str]]:
        """Host and Origin values the server answers to (DNS rebinding protection)."""
        base = urlsplit(self._app_config.public_base_url or "")
        hosts = [*LOOPBACK]
        origins: list[str] = []
        if base.hostname:
            hosts.append(base.hostname)
            if base.port:
                hosts.append(f"{base.hostname}:{base.port}")
            origins.append(f"{base.scheme}://{base.netloc}")
        port = self.config.port
        hosts += [f"{h}:{port}" for h in ("127.0.0.1", "localhost")]
        origins += [f"http://{h}:{port}" for h in ("127.0.0.1", "localhost")]
        return hosts, origins

    def run_http_transport(self) -> None:
        """The kit's HTTP run with Host/Origin checks on and uvicorn's access log off: its lines
        would hold link tokens, which are in the paths."""
        assert self._mcp_app is not None
        hosts, origins = self.http_security()
        logger.info("Starting %s with HTTP transport", self.service_title)
        logger.info("MCP endpoint: %s", self.http_endpoint_url())
        self._mcp_app.run(
            transport="http",
            host=self.config.host,
            port=self.config.port,
            log_level=logging.getLevelName(logging.getLogger().getEffectiveLevel()).lower(),
            uvicorn_config={"access_log": False},
            host_origin_protection=True,
            allowed_hosts=hosts,
            allowed_origins=origins,
        )

    def create_asgi_app(self) -> Any:
        """The kit's ASGI app, with the same Host/Origin checks as run_http_transport."""
        self.validate_configuration()
        self.service.initialize()
        self._mcp_app = self.create_mcp_app()
        hosts, origins = self.http_security()
        return self._mcp_app.http_app(
            host_origin_protection=True, allowed_hosts=hosts, allowed_origins=origins
        )


main = create_main_with_modes(
    MxtMCPServer,
    MxtMCPService,
    AppConfig,
    "mx-transcription-mcp",
    "mx-transcription-mcp - task-oriented MCP tools for mx-transcription",
)


if __name__ == "__main__":
    main()
