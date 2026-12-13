"""The contract client drives the server from its advertised contract alone (plan R12).

`docs/demos/2026-12-12-typed-contract-client/contract_client.py` runs as its own process against
the fake backend, over a stdio subprocess it starts and over HTTP under uvicorn, in both
discovery modes. It must pass every check of its lifecycle. Its output must hold no token, no
key, no link token and no temp path, because the owner commits its record of the live run.
"""

from __future__ import annotations

import importlib.util
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from .broken_tool_server import RUNS, WRONG_BRANCH, WRONG_BRANCH_TOOL, BrokenToolService
from .conftest import Discovery, LiveServer, asgi_service_for, clean_env, mcp_client_for
from .fake_backend.app import PREFIX, FakeBackend, fake_audio, fake_video
from .test_http import serve_http

ROOT = Path(__file__).resolve().parent.parent
CLIENT = ROOT / "docs" / "demos" / "2026-12-12-typed-contract-client" / "contract_client.py"
MODES: list[Discovery] = ["eager", "dynamic"]
LINK_TOKEN = re.compile(r"/(uploads|files)/[A-Za-z0-9_-]{20,}")


def load_client() -> ModuleType:
    """The client as a module (its folder name isn't importable)."""
    spec = importlib.util.spec_from_file_location("contract_client", CLIENT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def media(tmp_path: Path) -> Path:
    """A file that transcribes and one whose job fails, in a folder of their own."""
    folder = tmp_path / "media"
    folder.mkdir()
    (folder / "talk.mp3").write_bytes(fake_audio(2))
    (folder / "broken.mp4").write_bytes(fake_video())  # an MP4 head the backend can't decode
    return folder


def run_client(
    transport: str, mode: Discovery, media: Path, env: dict[str, str], *extra: str
) -> subprocess.CompletedProcess[str]:
    args = [
        "--transport", transport, "--mode", mode, "--media", str(media / "talk.mp3"),
        "--broken-media", str(media / "broken.mp4"), "--wait-limit-s", "30", *extra,
    ]  # fmt: skip
    return subprocess.run(
        [sys.executable, str(CLIENT), *args],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=180,
    )  # fmt: skip


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("transport", ["stdio", "http"])
def test_the_client_runs_its_lifecycle(
    fake: FakeBackend, live_fake: LiveServer, admin_key: str, tmp_path: Path, media: Path,
    transport: str, mode: Discovery,
) -> None:  # fmt: skip
    fake.auto_run_s = 0.3
    fake.failing_files = {"broken.mp4": ("media_invalid", "moov atom not found")}
    env = clean_env() | {
        "MX_TRANSCRIPTION_MCP_BACKEND_URL": live_fake.url,
        "MX_TRANSCRIPTION_MCP_BACKEND_API_KEY": fake.api_key,
        "MX_TRANSCRIPTION_MCP_BACKEND_ADMIN_KEY": admin_key,  # read and redacted, never sent
    }
    secrets = [fake.api_key, admin_key]
    if transport == "http":
        with serve_http(live_fake.url, fake.api_key, tmp_path, discovery=mode) as server:
            token = server.tokens["owner"]
            secrets.append(token)
            done = run_client("http", mode, media, env | {"MXT_MCP_TOKEN": token},
                              "--url", f"{server.url}/mcp")  # fmt: skip
    else:
        done = run_client("stdio", mode, media, env)
    record = done.stdout
    assert done.returncode == 0, record + done.stderr
    assert record.rstrip().endswith("; 0 failed check(s).") and "FAIL" not in record, record
    how = "through call_tool" if mode == "dynamic" else "directly"
    assert f"the server is in {mode} mode; tools are called {how}" in record

    # The lifecycle reached the backend: two jobs, every transcript piece, the SRT file.
    statuses = sorted((job["filename"], job["status"]) for job in fake.jobs.values())
    assert statuses == [("broken.mp4", "failed"), ("talk.mp3", "complete")]
    assert ("GET", PREFIX + "/{job_id}/artifacts/{fmt}") in fake.requests
    assert "the job's error.code media_invalid" in record
    assert "error.code not_ready" in record

    for output in (record, done.stderr):
        assert not any(secret in output for secret in secrets)
        assert not LINK_TOKEN.search(output), output
    assert str(tmp_path) not in record and str(Path.home()) not in record
    assert tempfile.gettempdir() + "/" not in record  # the client's own output folder too
    if transport == "stdio":
        assert "saved at <output>/" in record  # the artifact's path, redacted


@pytest.mark.parametrize("mode", MODES)
async def test_a_refused_reply_is_kept_and_not_retried(
    fake: FakeBackend, tmp_path: Path, roots: Path, mode: Discovery,
    capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    """`output_validation_failed`: the client keeps the rejected reply from `error.details`
    and doesn't call the tool again (it already ran)."""
    module: Any = load_client()
    service = asgi_service_for(fake, tmp_path, BrokenToolService, tool_discovery=mode)
    async with mcp_client_for(service) as mcp:
        client = module.ContractClient(mcp, module.Record(lambda text: text))
        await client.discover((WRONG_BRANCH_TOOL,))
        runs = len(RUNS)
        with pytest.raises(module.ToolFailed) as failed:
            await client.call(WRONG_BRANCH_TOOL)
    assert RUNS[runs:] == [WRONG_BRANCH_TOOL]
    assert failed.value.code == "output_validation_failed"
    assert failed.value.rejected == WRONG_BRANCH
    assert "the server refused its own reply, kept here, not retried" in capsys.readouterr().out
