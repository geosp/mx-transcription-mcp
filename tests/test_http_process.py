"""The real HTTP server in a subprocess: loopback bind, curl uploads and downloads, access log off,
and a refused start-up exits non-zero.

Adapted from mx-tts-mcp `tests/test_http_process.py` (fa2fd6c).
"""

from __future__ import annotations

import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastmcp import Client

from mx_transcription_mcp.tasks import refs

from .conftest import LiveServer, assert_serves, call, clean_env, discovery_mode, free_port
from .fake_backend.app import FakeBackend, fake_audio
from .test_http import write_tokens

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(shutil.which("curl") is None, reason="needs curl")
Server = tuple[str, dict[str, str], subprocess.Popen[str]]


def non_loopback_address() -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))  # TEST-NET-1: nothing is sent
            address: str = probe.getsockname()[0]
    except OSError:
        return None
    return None if address.startswith("127.") else address


def wait_for_port(port: int, process: subprocess.Popen[str], timeout: float = 20) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise AssertionError(
                "the server exited:\n" + (process.stderr.read() if process.stderr else "")
            )
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            return
        except OSError:
            time.sleep(0.1)
    raise AssertionError("the server didn't start")


@pytest.fixture
def server(fake: FakeBackend, live_fake: LiveServer, tmp_path: Path) -> Iterator[Server]:
    port = free_port()
    tokens = write_tokens(tmp_path / "tokens.json")
    env = clean_env() | {
        "MX_TRANSCRIPTION_MCP_BACKEND_URL": live_fake.url,
        "MX_TRANSCRIPTION_MCP_BACKEND_API_KEY": fake.api_key,
        "MX_TRANSCRIPTION_MCP_TOKENS_FILE": str(tmp_path / "tokens.json"),
        "MX_TRANSCRIPTION_MCP_PUBLIC_BASE_URL": f"http://127.0.0.1:{port}",
        "MCP_TOOL_DISCOVERY": discovery_mode(),
    }
    process = subprocess.Popen(
        [sys.executable, "-m", "mx_transcription_mcp.server", "--mode", "http", "--port",
         str(port), "--log-level", "INFO"],
        cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )  # fmt: skip
    try:
        wait_for_port(port, process)
        yield f"http://127.0.0.1:{port}", tokens, process
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()


async def test_the_http_process_serves_the_option_mode(server: Server) -> None:
    url, tokens, _ = server
    async with Client(f"{url}/mcp", auth=tokens["owner"]) as mcp:
        assert_serves(discovery_mode(), {t.name for t in await mcp.list_tools()})


async def test_loopback_bind_and_curl_transfers(
    server: Server, fake: FakeBackend, tmp_path: Path
) -> None:
    url, tokens, process = server
    port = int(url.rsplit(":", 1)[1])
    other = non_loopback_address()
    if other is not None:
        with pytest.raises(OSError):
            socket.create_connection((other, port), timeout=1).close()
    media = tmp_path / "talk.mp3"
    media.write_bytes(fake_audio(3))
    async with Client(f"{url}/mcp", auth=tokens["owner"]) as mcp:
        link = await call(mcp, "transcribe_media", file_names=["talk.mp3"], language="en")
        upload = subprocess.run(["curl", "-sS", "-T", str(media), link["upload_url"] + "/"],
                                capture_output=True, text=True, timeout=30)  # fmt: skip
        assert '"status":"done"' in upload.stdout.replace(" ", ""), upload
        again = subprocess.run(["curl", "-sS", "-o", "/dev/null", "-w", "%{http_code}", "-T",
                                str(media), link["upload_url"] + "/"],
                               capture_output=True, text=True, timeout=30)  # fmt: skip
        assert again.stdout == "404"  # used up
        status = await call(mcp, "check_upload", upload_id=link["upload_id"])
        ref = status["results"]["talk.mp3"]["ref"]
        fake.complete(refs.parse(ref))
        download = await call(mcp, "get_artifact", ref=ref, format="vtt")
    saved = tmp_path / "saved.vtt"
    subprocess.run(
        ["curl", "-sS", "-o", str(saved), download["download_url"]], check=True, timeout=30
    )
    assert saved.read_bytes() == fake.jobs[refs.parse(ref)]["artifacts"]["vtt"][0]
    process.terminate()
    _, stderr = process.communicate(timeout=10)
    assert "MCP endpoint: http://127.0.0.1:" in stderr
    assert "/uploads/" not in stderr and "/files/" not in stderr  # access log off
    assert "talk.mp3" not in stderr
    for secret in [fake.api_key, *tokens.values()]:
        assert secret not in stderr


def test_a_refused_start_exits_non_zero(tmp_path: Path) -> None:
    env = clean_env() | {"MX_TRANSCRIPTION_MCP_BACKEND_URL": "http://127.0.0.1:9"}
    out = subprocess.run(
        [sys.executable, "-m", "mx_transcription_mcp.server", "--mode", "http",
         "--port", str(free_port())],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=30,
    )  # fmt: skip
    assert out.returncode != 0
    assert "TOKENS_FILE" in out.stderr
