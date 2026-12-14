"""The contract client drives the server from its advertised contract alone (plan R12).

`docs/demos/2026-12-12-typed-contract-client/contract_client.py` runs as its own process against
the fake backend, over a stdio subprocess it starts and over HTTP under uvicorn, in both
discovery modes, with every optional tool on. It must pass every check of its lifecycle. Its
output must hold no token, no key, no link token and no temp path, because the owner commits its
record of the live run. Its own checks (the first search hit, schema validation, redaction and
its loop bounds) are tested here in process.
"""

from __future__ import annotations

import asyncio
import importlib.util
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import jsonschema
import pytest
from fastmcp import FastMCP

from .broken_tool_server import RUNS, WRONG_BRANCH, WRONG_BRANCH_TOOL, BrokenToolService
from .conftest import (
    Discovery,
    LiveServer,
    all_tools_env,
    asgi_service_for,
    clean_env,
    free_port,
    mcp_client_for,
    server_env,
)
from .fake_backend.app import PREFIX, FakeBackend, fake_audio, fake_video
from .test_http import all_tools, serve_http

ROOT = Path(__file__).resolve().parent.parent
CLIENT = ROOT / "docs" / "demos" / "2026-12-12-typed-contract-client" / "contract_client.py"
MODES: list[Discovery] = ["eager", "dynamic"]
LINK_TOKEN = re.compile(r"/(uploads|files)/[A-Za-z0-9_-]{20,}")
MEDIA = "talk #1.mp3"  # a name a URL must escape
LINK = "https://example.org/contract-link.mp3"  # public media: the record may show the link
OBJECT = {"type": "object"}


def load_client() -> ModuleType:
    """The client as a module (its folder name isn't importable)."""
    spec = importlib.util.spec_from_file_location("contract_client", CLIENT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def media(roots: Path) -> Path:
    """A file that transcribes and one whose job fails, in the server's file root."""
    (roots / MEDIA).write_bytes(fake_audio(2))
    # The bytes are a valid MP4 head: `failing_files` fails the job, as the real backend's
    # media probe fails a cut MP4 (the README's live run).
    (roots / "broken.mp4").write_bytes(fake_video())
    return roots


def client_env(fake: FakeBackend, live_fake: LiveServer, admin_key: str) -> dict[str, str]:
    """The environment of a client run: the backend and every optional tool turned on. (The
    client sets the discovery mode of a server it starts itself.)"""
    return server_env(live_fake.url, fake.api_key) | all_tools_env(admin_key)


def run_client(
    transport: str, mode: Discovery, media: Path, env: dict[str, str], *extra: str
) -> subprocess.CompletedProcess[str]:
    args = [
        "--transport", transport, "--mode", mode, "--media", str(media / MEDIA),
        "--broken-media", str(media / "broken.mp4"), "--wait-limit-s", "30", *extra,
    ]  # fmt: skip
    return subprocess.run(
        [sys.executable, str(CLIENT), *args],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=180,
    )  # fmt: skip


def passed(done: subprocess.CompletedProcess[str]) -> str:
    """The record of a run that passed every check."""
    record = done.stdout
    assert done.returncode == 0, record + done.stderr
    assert record.rstrip().endswith("; 0 failed check(s).") and "FAIL" not in record, record
    return record


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("transport", ["stdio", "http"])
def test_the_client_runs_its_lifecycle(
    fake: FakeBackend, live_fake: LiveServer, admin_key: str, tmp_path: Path, media: Path,
    transport: str, mode: Discovery,
) -> None:  # fmt: skip
    fake.auto_run_s = 0.3
    fake.failing_files = {"broken.mp4": ("media_invalid", "moov atom not found")}
    env = client_env(fake, live_fake, admin_key)
    secrets = [fake.api_key, admin_key]
    if transport == "http":
        with serve_http(
            live_fake.url, fake.api_key, tmp_path, discovery=mode, **all_tools(admin_key)
        ) as server:
            token = server.tokens["owner"]
            secrets.append(token)
            done = run_client("http", mode, media, env | {"MXT_MCP_TOKEN": token},
                              "--url", f"{server.url}/mcp")  # fmt: skip
    else:
        done = run_client("stdio", mode, media, env)
    record = passed(done)
    how = "through call_tool" if mode == "dynamic" else "directly"
    assert f"the server is in {mode} mode; tools are called {how}" in record

    # The lifecycle reached the backend: two jobs, every transcript piece, the SRT file.
    statuses = sorted((job["filename"], job["status"]) for job in fake.jobs.values())
    assert statuses == [("broken.mp4", "failed"), (MEDIA, "complete")]  # the third is deleted
    assert ("GET", PREFIX + "/{job_id}/artifacts/{fmt}") in fake.requests
    assert "the job's error.code media_invalid" in record
    assert "error.code not_ready" in record
    assert "segments: all 12, in order, read in 6 pieces of at most 2" in record

    # Every service tool: a third job cancelled, then deleted, and an unchanged engine setting.
    assert ("POST", PREFIX + "/{job_id}/cancel") in fake.requests
    assert ("DELETE", PREFIX + "/{job_id}") in fake.requests
    assert ("PATCH", "/api/v1/engines") in fake.requests
    stopped = r"cancel_transcription\(transcription:\S+\): (cancelled|complete|error.code conflict)"
    assert re.search(stopped, record), record  # the fake may finish it first
    assert "get_work_status of the deleted job: status not_found" in record
    assert "configure_engines: the default engine stays faster-whisper" in record

    for output in (record, done.stderr):
        assert not any(secret in output for secret in secrets)
        assert not LINK_TOKEN.search(output), output
    assert str(tmp_path) not in record and str(Path.home()) not in record
    assert tempfile.gettempdir() + "/" not in record  # the client's own output folder too
    if transport == "stdio":
        assert "saved at <output>/" in record  # the artifact's path, redacted
    else:
        assert f"PUT {MEDIA}: 200" in record


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("transport", ["stdio", "http"])
def test_the_client_submits_a_link_and_a_repeat_returns_the_same_job(
    fake: FakeBackend, live_fake: LiveServer, admin_key: str, tmp_path: Path, media: Path,
    transport: str, mode: Discovery,
) -> None:  # fmt: skip
    """`--link` (this plan's R2): submit, wait, read it, and a repeat returns the same ref."""
    fake.auto_run_s = 0.3
    fake.failing_files = {"broken.mp4": ("media_invalid", "moov atom not found")}
    env = client_env(fake, live_fake, admin_key)
    secrets = [fake.api_key, admin_key]
    if transport == "http":
        with serve_http(
            live_fake.url, fake.api_key, tmp_path, discovery=mode, **all_tools(admin_key)
        ) as server:
            token = server.tokens["owner"]
            secrets.append(token)
            done = run_client("http", mode, media, env | {"MXT_MCP_TOKEN": token},
                              "--url", f"{server.url}/mcp", "--link", LINK)  # fmt: skip
    else:
        done = run_client("stdio", mode, media, env, "--link", LINK)
    record = passed(done)
    assert "## Link" in record and LINK in record  # public media: the record shows the link
    assert "(from a link) is complete" in record
    assert "transcribe_url with the same link again: the same ref" in record
    assert ("POST", "/api/v1/transcriptions/from-url") in fake.requests
    links = [job for job in fake.jobs.values() if job.get("url") == LINK]
    assert len(links) == 1 and links[0]["status"] == "complete", links
    for output in (record, done.stderr):
        assert not any(secret in output for secret in secrets)
        assert not LINK_TOKEN.search(output), output


def test_the_link_step_is_skipped_without_the_argument(
    fake: FakeBackend, live_fake: LiveServer, admin_key: str, media: Path
) -> None:
    """No `--link`: the record says the step was skipped and no `from-url` request is made."""
    fake.auto_run_s = 0.3
    fake.failing_files = {"broken.mp4": ("media_invalid", "moov atom not found")}
    record = passed(run_client("stdio", "eager", media, client_env(fake, live_fake, admin_key)))
    assert "--link" in record and "from-url" not in str(fake.requests)


def test_a_four_segment_transcript_still_reads_by_cursor(
    fake: FakeBackend, live_fake: LiveServer, admin_key: str, media: Path
) -> None:
    """The live run's media makes 4 segments (I51). The fake's text is short enough for one
    text piece, which the check allows; the live text, about 300 characters, takes two."""
    fake.auto_run_s = 0.3
    fake.segment_count = 4
    fake.failing_files = {"broken.mp4": ("media_invalid", "moov atom not found")}
    record = passed(run_client("stdio", "eager", media, client_env(fake, live_fake, admin_key)))
    assert "segments: all 4, in order, read in 2 pieces of at most 2" in record
    assert "summary.character_count says, read in 1 piece of at most 200" in record


def test_a_rerun_replaces_a_job_an_earlier_run_left_failed(
    fake: FakeBackend, live_fake: LiveServer, admin_key: str, media: Path
) -> None:
    """A failure from an earlier run is submitted again, not reported again, so a re-run of the
    live record can pass (I80). A complete job is still reused."""
    fake.auto_run_s = 0.3
    env = client_env(fake, live_fake, admin_key)
    broken = {"broken.mp4": ("media_invalid", "moov atom not found")}
    fake.failing_files = broken | {MEDIA: ("engine_timeout", "the engine timed out")}
    first = run_client("stdio", "eager", media, env)
    assert first.returncode == 1 and " is failed" in first.stdout, first.stdout
    fake.failing_files = broken
    passed(run_client("stdio", "eager", media, env))
    talks = sorted(job["status"] for job in fake.jobs.values() if job["filename"] == MEDIA)
    assert talks == ["complete", "failed"]  # the third job of the second run is deleted
    third = passed(run_client("stdio", "eager", media, env))
    assert f"transcribe_media({MEDIA}): transcription:" in third and "reused True" in third


def test_a_failure_outside_a_tool_still_ends_in_a_result(media: Path) -> None:
    """No server at the URL: one FAIL line and the Result line, not a traceback (I56)."""
    url = f"http://127.0.0.1:{free_port()}/mcp"
    done = run_client("http", "eager", media, clean_env(), "--url", url)
    assert done.returncode == 1, done.stdout + done.stderr
    assert done.stdout.rstrip().endswith("; 1 failed check(s)."), done.stdout
    assert "- FAIL: " in done.stdout and "Traceback" not in done.stderr, done.stderr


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


# -- The client's own checks, against a stand-in for the MCP client ----------------------------


class StubClient:
    """An MCP client stand-in: `tools` answers `tools/list`, `answer` every call's
    `structuredContent` (always a success)."""

    def __init__(self, tools: dict[str, Any], answer: Any) -> None:
        self.tools, self.answer = tools, answer

    async def list_tools(self) -> list[SimpleNamespace]:
        return [SimpleNamespace(name=n, output_schema=s) for n, s in self.tools.items()]

    async def call_tool_mcp(self, tool: str, arguments: dict[str, Any]) -> SimpleNamespace:
        return SimpleNamespace(is_error=False, structured_content=self.answer(tool, arguments))


async def test_a_search_that_ranks_another_tool_first_is_refused() -> None:
    """Dynamic mode: the named tool must be the first hit, not merely among the hits (I53)."""
    module: Any = load_client()
    hits = [{"name": "get_transcript", "outputSchema": OBJECT},
            {"name": "get_artifact", "outputSchema": OBJECT}]  # fmt: skip
    stub = StubClient(dict.fromkeys(module.DISCOVERY_TOOLS), lambda tool, args: {"result": hits})
    client = module.ContractClient(stub, module.Record(str))
    await client.discover(("get_transcript",))
    assert client.dynamic and client.schemas == {"get_transcript": OBJECT}
    with pytest.raises(LookupError, match="did not return 'get_artifact' first"):
        await client.discover(("get_artifact",))


async def test_a_reply_its_schema_refuses_is_a_failure() -> None:
    """Every success is validated against the advertised schema, not just read (I53)."""
    module: Any = load_client()
    stub = StubClient({"describe_backend": OBJECT}, lambda tool, args: {"version": "1"})
    client = module.ContractClient(stub, module.Record(str))
    await client.discover(("describe_backend",))
    assert await client.call("describe_backend") == {"version": "1"}
    client.schemas["describe_backend"] = {"type": "object", "required": ["default_engine"]}
    with pytest.raises(jsonschema.ValidationError):
        await client.call("describe_backend")
    assert client.record.validated == {"describe_backend": 1}


def test_the_record_hides_secrets_link_tokens_and_folders(tmp_path: Path) -> None:
    """Each folder is hidden as given and as resolved, and the longest first (I54)."""
    module: Any = load_client()
    real = tmp_path / "real"
    real.mkdir()
    (link := tmp_path / "link").symlink_to(real)
    nested = real / "out"
    redact = module.redactor(["s3cret"], {"media": link, "output": nested, "other": tmp_path})
    token = "Ab_-" * 6
    text = (
        f"key s3cret; {link}/a.mp3 and {real}/a.mp3; {nested}/a.srt; {tmp_path}/b.mp4; "
        f"http://h:1/uploads/{token}/a.mp3 and /files/{token}.srt and /files/short; "
        f"{Path.home()}/x"
    )
    assert redact(text) == (
        "key <secret>; <media>/a.mp3 and <media>/a.mp3; <output>/a.srt; <other>/b.mp4; "
        "http://h:1/uploads/<token>/a.mp3 and /files/<token>.srt and /files/short; ~/x"
    )


def test_a_home_folder_of_slash_is_left_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", "/")
    module: Any = load_client()
    assert module.redactor([], {})("/srv/media/a.mp3") == "/srv/media/a.mp3"


async def test_polling_stops_at_the_limit() -> None:
    """A job or upload that never moves ends the wait at `--wait-limit-s`, and no wait asks
    for more time than is left (I55)."""
    module: Any = load_client()
    waits: list[float] = []

    class Busy:
        async def call(self, tool: str, **arguments: Any) -> dict[str, Any]:
            waits.append(arguments["wait_s"])
            await asyncio.sleep(arguments["wait_s"])  # the server waits as long as it's asked
            return {"status": "running"}

    reply = await module.poll(Busy(), "get_work_status", module.RUNNING, 1.0, ref="x")
    assert reply == {"status": "running"}
    assert 0 < waits[0] <= 1.0 and waits[-1] == 0 and len(waits) <= 3, waits


async def test_a_cursor_that_never_ends_is_cut_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """A server that always returns `next_cursor` can't keep the client reading (I55)."""
    module: Any = load_client()
    monkeypatch.setattr(module, "MAX_PIECES", 3)
    piece = {"total_segments": 9, "segments": [{"index": 0}], "next_cursor": "c"}

    class Endless:
        record = module.Record(str)

        async def call(self, tool: str, **arguments: Any) -> dict[str, Any]:
            return piece

    with pytest.raises(RuntimeError, match="more than 3 pieces"):
        await module.read_segments(Endless(), "transcription:x")


REF = "transcription:third"


class Scripted:
    """A `ContractClient` stand-in for `cancel_delete_configure`: each tool's reply, by name,
    and the calls made."""

    def __init__(self, module: Any, **changes: dict[str, Any]) -> None:
        self.record = module.Record(str)
        self.calls: list[tuple[str, dict[str, Any]]] = []
        defaults: dict[str, dict[str, Any]] = {
            "transcribe_media": {"ref": REF, "status": "queued", "reused": False,
                                 "replayed": False},
            "cancel_transcription": {"status": "cancelled"},
            "delete_transcription": {"deleted": REF},
            "get_work_status": {"status": "not_found"},
            "describe_backend": {"default_engine": "now"},
            "configure_engines": {
                "before": {"default_engine": "now", "enabled_engines": ["now"]},
                "after": {"default_engine": "now", "enabled_engines": ["now"]},
            },
        }  # fmt: skip
        self.replies = defaults | changes

    async def discover(self, names: tuple[str, ...]) -> None:
        return None

    async def call(self, tool: str, **arguments: Any) -> dict[str, Any]:
        self.calls.append((tool, arguments))
        return self.replies[tool]

    def called(self, tool: str) -> list[dict[str, Any]]:
        return [arguments for name, arguments in self.calls if name == tool]


async def cancel_step(module: Any, mcp: Scripted, wait_limit_s: float = 900.0) -> None:
    """The client's cancel, delete and configure step over stdio. `describe_backend` said
    `then` was the default engine when the run started."""
    args = SimpleNamespace(transport="stdio", media=Path("talk.mp3"), wait_limit_s=wait_limit_s)
    info = {"server": {"delete_tool": True, "admin_tool": True}, "default_engine": "then"}
    await module.cancel_delete_configure(mcp, args, info)


async def test_the_engine_setting_is_read_again_just_before_it_is_sent() -> None:
    """A default engine changed during the run isn't put back by `configure_engines` (I90)."""
    module: Any = load_client()
    mcp = Scripted(module)
    await cancel_step(module, mcp)
    assert mcp.called("configure_engines") == [{"default_engine": "now"}]
    assert mcp.record.failures == []


async def test_a_job_an_earlier_run_left_is_reported_and_left_alone() -> None:
    """The cancel step's submission found an earlier run's job: the record fails, naming it,
    and the client neither cancels nor deletes a job it didn't make (I81)."""
    module: Any = load_client()
    left = {"ref": REF, "status": "complete", "reused": True, "replayed": False}
    mcp = Scripted(module, transcribe_media=left)
    await cancel_step(module, mcp)
    assert not mcp.called("cancel_transcription") and not mcp.called("delete_transcription")
    assert len(mcp.record.failures) == 1 and REF in mcp.record.failures[0], mcp.record.failures
    assert "earlier run" in mcp.record.failures[0]
    assert mcp.called("configure_engines")  # the engine check still runs


async def test_the_cancel_waits_no_longer_than_the_wait_limit() -> None:
    """`--wait-limit-s` bounds the cancel's wait like every other wait (I96)."""
    module: Any = load_client()
    mcp = Scripted(module)
    await cancel_step(module, mcp, wait_limit_s=5.0)
    assert [call["wait_s"] for call in mcp.called("cancel_transcription")] == [5.0]


async def test_a_call_that_never_answers_ends_in_a_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A server that takes a call and never answers can't hang the run: the call times out,
    and the record still ends in a FAIL line and the Result line (I91)."""
    module: Any = load_client()
    monkeypatch.setattr(module, "CALL_TIMEOUT_S", 0.3)
    silent = FastMCP("silent")

    def tool(name: str) -> None:
        async def answer() -> dict[str, Any]:
            if name == "describe_backend":
                await asyncio.sleep(3)  # far longer than the client's timeout
            return {}

        silent.tool(name=name)(answer)

    for name in module.HTTP_TOOLS:
        tool(name)
    files = [tmp_path / "a.mp3", tmp_path / "b.mp4"]
    for file in files:
        file.write_bytes(b"x")
    with LiveServer(silent.http_app()) as server:
        args = module.parse(["--transport", "http", "--mode", "eager", "--url",
                             f"{server.url}/mcp", "--media", str(files[0]),
                             "--broken-media", str(files[1])])  # fmt: skip
        started = time.monotonic()
        assert await module.run(args) == 1
        took = time.monotonic() - started
    record = capsys.readouterr().out
    assert took < 2.5, took
    assert "- FAIL: " in record and record.rstrip().endswith("; 1 failed check(s)."), record


async def test_text_shorter_than_the_summary_says_fails() -> None:
    """Contiguous pieces aren't enough: they must hold `summary.character_count` (I57)."""
    module: Any = load_client()
    piece = {"summary": {"character_count": 50}, "text": "hello", "chars": 5,
             "char_start": 0, "char_end": 5}  # fmt: skip

    class Short:
        record = module.Record(str)

        async def call(self, tool: str, **arguments: Any) -> dict[str, Any]:
            return piece

    mcp = Short()
    await module.read_text(mcp, "transcription:x")
    assert len(mcp.record.failures) == 1 and "text: all 5 characters, as" in mcp.record.failures[0]
    piece["summary"] = {"character_count": 5}
    await module.read_text(mcp, "transcription:x")
    assert len(mcp.record.failures) == 1
