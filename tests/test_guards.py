"""Guards: no heavy or backend-internal imports, no secrets or user content in replies and logs,
and a clean stdout over stdio.

Adapted from mx-tts-mcp `tests/test_guards.py` (fa2fd6c).
"""

from __future__ import annotations

import json
import logging
import os
import queue
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from typing import IO, Any

import mcp_types
import pytest
from fastmcp import Client

from mx_transcription_mcp.tasks import refs

from .conftest import LiveServer, assert_serves, clean_env, discovery_mode
from .fake_backend.app import FakeBackend, fake_audio

ROOT = Path(__file__).resolve().parent.parent
# ML, workflow, database and media libraries, and the backend's own package: this server talks
# to mx-transcription over HTTP only.
FORBIDDEN_MODULES = (
    "torch", "whisper", "faster_whisper", "ctranslate2", "transformers", "onnxruntime",
    "temporalio", "sqlalchemy", "asyncpg", "psycopg", "alembic", "numpy", "av", "librosa",
    "soundfile", "ffmpeg", "mx_transcription",
)  # fmt: skip
MARKER = "MARKER-5c2e-spoken-words"


def test_no_heavy_imports() -> None:
    """Import every module, and build the app (which imports every tool), in a fresh process."""
    code = (
        "import importlib, pkgutil, sys, mx_transcription_mcp\n"
        "for m in pkgutil.walk_packages(mx_transcription_mcp.__path__, 'mx_transcription_mcp.'):\n"
        "    importlib.import_module(m.name)\n"
        "from mx_transcription_mcp.config import AppConfig\n"
        "from mx_transcription_mcp.server import MxtMCPServer\n"
        "from mx_transcription_mcp.service import MxtMCPService\n"
        "config = AppConfig()\n"
        "MxtMCPServer(config.server, MxtMCPService(config)).create_mcp_app()\n"
        "assert 'mx_transcription_mcp.features.transcribe_media.tool' in sys.modules\n"
        f"bad = [m for m in {FORBIDDEN_MODULES!r} if m in sys.modules]\n"
        "print(','.join(bad))\n"
    )
    env = {**os.environ, "MX_TRANSCRIPTION_MCP_BACKEND_URL": "http://127.0.0.1:9"}
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, env=env, check=True
    )
    assert out.stdout.strip() == ""


def test_the_import_guard_catches_a_heavy_import(tmp_path: Path) -> None:
    """The guard's check fails when a module pulls in a forbidden package (here, a stand-in)."""
    stand_in = tmp_path / "faster_whisper"
    stand_in.mkdir()
    (stand_in / "__init__.py").write_text("")
    code = (
        f"import sys; sys.path.insert(0, {str(tmp_path)!r}); import faster_whisper;"
        "print('faster_whisper' in sys.modules)"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "True"


def test_the_package_declares_no_heavy_dependency() -> None:
    import tomllib

    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    names = " ".join(project["dependencies"]).lower().replace("-", "_")
    for module in FORBIDDEN_MODULES:
        assert module not in names.split("[")[0].split() or module == "av", module
    assert "mx_transcription " not in names and "mx_transcription>" not in names


async def test_secrets_and_user_content_stay_out(
    live_client: Client[Any],
    fake: FakeBackend,
    write_file: Callable[[str, bytes], Path],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    fake.unavailable.add("english-only")
    fake.segment_text = MARKER + " {i}"
    texts: list[str] = []

    async def run(tool: str, **args: Any) -> None:
        result = await live_client.call_tool(tool, args, raise_on_error=False)
        texts.append(json.dumps(result.structured_content or {}))
        texts.extend(getattr(c, "text", "") for c in result.content)

    media = write_file(f"{MARKER}.mp3", fake_audio(2))
    await run("describe_backend")
    await run("transcribe_media", path=str(media), options={"initial_prompt": MARKER})
    await run("transcribe_media", path=str(media), engine="english-only", language="en")
    job_id = next(iter(fake.jobs))
    fake.complete(job_id)
    await run("get_work_status", ref=refs.make(job_id), wait_s=1)
    await run("get_transcript", ref=refs.make(job_id), mode="text")
    await run("get_artifact", ref=refs.make(job_id), format="txt", save_as=f"{MARKER}.txt")
    await run("list_transcriptions")
    replies = "\n".join(texts)
    server_logs = "\n".join(
        r.getMessage() for r in caplog.records if not r.name.startswith("mcp.client")
    )
    assert fake.api_key not in replies and fake.api_key not in server_logs
    assert "english-only.internal" not in replies  # the unavailable engine's endpoint
    assert MARKER not in server_logs
    assert MARKER in replies  # the transcript did come back


class StdioSession:
    """Speaks raw JSON-RPC to a server module over stdio and keeps every stdout line."""

    def __init__(self, env: dict[str, str], module: str = "mx_transcription_mcp.server") -> None:
        self.process = subprocess.Popen(
            [sys.executable, "-m", module, "--mode", "stdio"],
            cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True,
        )  # fmt: skip
        self.lines: list[str] = []
        self.stderr: list[str] = []
        self._queue: queue.Queue[str | None] = queue.Queue()
        self._next_id = 0
        assert self.process.stdout is not None and self.process.stderr is not None
        self._readers = [
            threading.Thread(target=self._read, args=(self.process.stdout,), daemon=True),
            threading.Thread(target=self._drain, args=(self.process.stderr,), daemon=True),
        ]
        for reader in self._readers:
            reader.start()

    def _read(self, stream: IO[str]) -> None:
        for line in stream:
            self.lines.append(line)
            self._queue.put(line)
        self._queue.put(None)

    def _drain(self, stream: IO[str]) -> None:
        self.stderr.extend(stream)

    def send(self, message: dict[str, Any]) -> None:
        assert self.process.stdin is not None
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self._next_id += 1
        self.send({"jsonrpc": "2.0", "id": self._next_id, "method": method, "params": params})
        while True:
            line = self._queue.get(timeout=30)
            if line is None:
                raise AssertionError("the server closed stdout:\n" + "".join(self.stderr))
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(message, dict) and message.get("id") == self._next_id:
                assert "error" not in message, message
                result: dict[str, Any] = message["result"]
                return result

    def close(self) -> None:
        assert self.process.stdin is not None
        self.process.stdin.close()
        try:
            self.process.wait(timeout=15)
        finally:
            if self.process.poll() is None:
                self.process.kill()
        for reader in self._readers:
            reader.join(timeout=15)


def non_mcp_lines(lines: list[str]) -> list[str]:
    bad = []
    for line in lines:
        try:
            mcp_types.jsonrpc_message_adapter.validate_json(line)
        except ValueError:
            bad.append(line)
    return bad


def test_stdout_carries_only_mcp(fake: FakeBackend, live_fake: LiveServer, tmp_path: Path) -> None:
    roots = tmp_path / "inputs"
    roots.mkdir()
    media = roots / "talk.mp3"
    media.write_bytes(fake_audio(2))
    # MCP_TOOL_DISCOVERY stays unset: this checks the shipped default, whatever the option.
    env = clean_env() | {
        "MX_TRANSCRIPTION_MCP_BACKEND_URL": live_fake.url,
        "MX_TRANSCRIPTION_MCP_BACKEND_API_KEY": fake.api_key,
        "MX_TRANSCRIPTION_MCP_FILE_ROOTS": str(roots),
        "MX_TRANSCRIPTION_MCP_OUTPUT_DIR": str(tmp_path / "out"),
    }
    session = StdioSession(env)
    try:
        init = session.request(
            "initialize",
            {
                "protocolVersion": mcp_types.LATEST_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "stdio-test", "version": "0"},
            },
        )
        session.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        tools = session.request("tools/list", {})
        described = session.request(
            "tools/call", {"name": "call_tool",
                           "arguments": {"name": "describe_backend", "arguments": {}}}
        )  # fmt: skip
        submitted = session.request(
            "tools/call", {"name": "call_tool", "arguments": {
                "name": "transcribe_media", "arguments": {"path": str(media)}}}
        )  # fmt: skip
    finally:
        session.close()
    # The shipped default is the kit's dynamic discovery: only the search interface is listed.
    assert {t["name"] for t in tools["tools"]} == {"search_tools", "call_tool", "get_instructions"}
    assert "search_tools" in init["instructions"]
    assert described["structuredContent"]["default_engine"] == "faster-whisper"
    assert submitted["structuredContent"]["ref"].startswith("transcription:")
    assert session.lines and non_mcp_lines(session.lines) == []
    assert fake.api_key not in "".join(session.stderr)


def test_the_stdio_process_serves_the_option_mode(fake: FakeBackend, live_fake: LiveServer) -> None:
    session = StdioSession(clean_env() | {
        "MX_TRANSCRIPTION_MCP_BACKEND_URL": live_fake.url,
        "MX_TRANSCRIPTION_MCP_BACKEND_API_KEY": fake.api_key,
        "MCP_TOOL_DISCOVERY": discovery_mode(),
    })  # fmt: skip
    try:
        session.request("initialize", {
            "protocolVersion": mcp_types.LATEST_PROTOCOL_VERSION, "capabilities": {},
            "clientInfo": {"name": "stdio-test", "version": "0"},
        })  # fmt: skip
        session.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        tools = session.request("tools/list", {})
    finally:
        session.close()
    assert_serves(discovery_mode(), {t["name"] for t in tools["tools"]})


@pytest.mark.parametrize("line", ["not json\n", "{}\n", "[1, 2]\n"])
def test_non_mcp_lines_are_found(line: str) -> None:
    assert non_mcp_lines([line]) == [line]
