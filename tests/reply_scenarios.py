"""Every reply shape this server sends, from scenarios on the fake backend.

`stdio_replies` and `http_replies` run the edge scenarios the typed-contracts plan lists
(docs/plans/2026-12-12-typed-tool-contracts/notes.md#d7) and return each successful reply's
text and structured content by scenario name, with the output schema the server advertised for
its tool. `tests/test_reply_parity.py` compares them, normalized, with fixtures recorded before
the replies were typed; the contract tests validate them against the advertised schemas.

Job ids come from a counter (`pin_fake_ids`), so refs and cursors repeat from run to run;
`normalize` replaces what still varies: times, link tokens, upload ids, ports and temp paths.
"""

from __future__ import annotations

import asyncio
import re
import types
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fastmcp import Client
from pydantic import SecretStr

from mx_transcription_mcp.backend.client import BackendClient
from mx_transcription_mcp.backend.errors import BackendError, Category
from mx_transcription_mcp.service import MxtMCPService
from mx_transcription_mcp.tasks import refs, transcribe
from mx_transcription_mcp.tasks.status import FAILURE_ACTIONS

from . import fake_backend
from .conftest import LiveServer, invoke, make_config, mcp_client_for, proxies, search_hit
from .fake_backend.app import FakeBackend, fake_audio
from .test_http import all_tools, put, serve_http


@dataclass
class Reply:
    tool: str
    text: str
    structured: dict[str, Any]
    schema: dict[str, Any]  # the tool's outputSchema as the server advertised it


async def advertised_schema(client: Client[Any], tool: str) -> dict[str, Any]:
    """`tool`'s outputSchema as a client finds it: listed in eager mode, searched in dynamic."""
    if await proxies(client):
        found = await client.call_tool("search_tools", {"query": tool})
        entry = search_hit(found.structured_content, tool)
    else:
        listed = (await client.list_tools_mcp()).model_dump(by_alias=True, mode="json")
        entry = next(t for t in listed["tools"] if t["name"] == tool)
    schema: dict[str, Any] = entry["outputSchema"]
    return schema


class Recorder:
    """Calls tools that must succeed and keeps each reply under a scenario name."""

    def __init__(self, client: Client[Any]) -> None:
        self.client = client
        self.replies: dict[str, Reply] = {}
        self.schemas: dict[str, dict[str, Any]] = {}

    async def __call__(self, name: str, tool: str, **args: Any) -> dict[str, Any]:
        assert name not in self.replies, name
        result = await invoke(self.client, tool, args)
        assert result.structured_content is not None, (name, result)
        text = "".join(getattr(block, "text", "") for block in result.content)
        if tool not in self.schemas:
            self.schemas[tool] = await advertised_schema(self.client, tool)
        self.replies[name] = Reply(tool, text, result.structured_content, self.schemas[tool])
        return result.structured_content


def pin_fake_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    """The fake's job ids (and the audio tags made from them) come from a counter."""
    counter = iter(range(1, 1_000_000))
    stub = types.SimpleNamespace(uuid4=lambda: uuid.UUID(int=next(counter)))
    monkeypatch.setattr(fake_backend.app, "uuid", stub)


async def common_scenarios(r: Recorder, fake: FakeBackend, monkeypatch: pytest.MonkeyPatch) -> None:
    """Replies that don't depend on the transport (some still name it, like describe_backend)."""
    await r("describe_backend", "describe_backend")
    fake.unavailable.add("english-only")

    async def unreadable(self: BackendClient, deadline: Any = None) -> Any:
        raise BackendError(Category.BACKEND_UNAVAILABLE, "readiness unreadable", status=503)

    with monkeypatch.context() as patch:
        patch.setattr(BackendClient, "readiness", unreadable)
        await r("describe_backend.unavailable_engine.unknown_readiness", "describe_backend")
    fake.unavailable.clear()

    # get_work_status in each state
    queued = refs.make(fake.add_job())
    await r("get_work_status.queued", "get_work_status", ref=queued)
    running = fake.add_job(status="running")
    fake.advance(running, "running", "transcribing", 0.5,
                 detail={"processed_seconds": 30, "total_seconds": 60.0})  # fmt: skip
    await r("get_work_status.running", "get_work_status", ref=refs.make(running))
    words = refs.make(fake.add_job(status="complete", word_timestamps=True, language="en"))
    done = refs.make(fake.add_job(status="complete"))
    await r("get_work_status.complete", "get_work_status", ref=done)
    await r("get_work_status.complete.words", "get_work_status", ref=words)
    bare = fake.add_job()
    fake.complete(bare, result=False)
    await r("get_work_status.complete.no_result", "get_work_status", ref=refs.make(bare))
    for code in FAILURE_ACTIONS:
        failed = fake.add_job()
        fake.fail(failed, code, f"{code} happened")
        await r(f"get_work_status.failed.{code}", "get_work_status", ref=refs.make(failed))
    cancelled = refs.make(fake.add_job(status="cancelled"))
    await r("get_work_status.cancelled", "get_work_status", ref=cancelled)
    await r("get_work_status.not_found", "get_work_status", ref=refs.make("f" * 32))
    await r("get_work_status.waited_out", "get_work_status", ref=queued, wait_s=1)
    doomed = fake.add_job()

    async def delete_soon() -> None:
        await asyncio.sleep(0.3)
        fake.delete_job(doomed)

    deleting = asyncio.create_task(delete_soon())
    await r("get_work_status.deleted", "get_work_status", ref=refs.make(doomed), wait_s=10)
    await deleting

    # list_transcriptions
    await r("list_transcriptions.first_page", "list_transcriptions", limit=2)
    await r("list_transcriptions.last_page", "list_transcriptions", limit=50)
    await r("list_transcriptions.failed", "list_transcriptions", status="failed", limit=3)

    # get_transcript: three pieces in each mode, words, ranges, a cut segment, no result
    first = await r("get_transcript.segments.first", "get_transcript", ref=done, limit=5)
    middle = await r("get_transcript.segments.middle", "get_transcript", ref=done,
                     cursor=first["next_cursor"])  # fmt: skip
    await r("get_transcript.segments.last", "get_transcript", ref=done,
            cursor=middle["next_cursor"])  # fmt: skip
    await r("get_transcript.segments.words", "get_transcript", ref=words, include_words=True,
            limit=2)  # fmt: skip
    await r("get_transcript.segments.time_range", "get_transcript", ref=done, start_seconds=10,
            end_seconds=20)  # fmt: skip
    await r("get_transcript.segments.empty_range", "get_transcript", ref=done,
            start_seconds=1000)  # fmt: skip
    first = await r("get_transcript.text.first", "get_transcript", ref=done, mode="text",
                    max_chars=200)  # fmt: skip
    middle = await r("get_transcript.text.middle", "get_transcript", ref=done,
                     cursor=first["next_cursor"])  # fmt: skip
    while middle.get("next_cursor"):
        last = await invoke(r.client, "get_transcript",
                            {"ref": done, "cursor": middle["next_cursor"]})  # fmt: skip
        assert last.structured_content is not None
        if not last.structured_content.get("next_cursor"):
            break
        middle = last.structured_content
    await r("get_transcript.text.last", "get_transcript", ref=done, cursor=middle["next_cursor"])
    await r("get_transcript.text.empty_range", "get_transcript", ref=done, mode="text",
            start_seconds=1000)  # fmt: skip
    long_text, fake.segment_text = fake.segment_text, " ".join(["word"] * 120) + " {i}"
    long = fake.add_job()
    fake.complete(long, segments=2)
    fake.segment_text = long_text
    await r("get_transcript.text.cut_inside_segment", "get_transcript", ref=refs.make(long),
            mode="text", max_chars=200)  # fmt: skip
    await r("get_transcript.no_result", "get_transcript", ref=refs.make(bare))

    # cancel_transcription, delete_transcription, configure_engines
    await r("cancel_transcription.queued", "cancel_transcription", ref=refs.make(fake.add_job()))
    fake.cancel_completes = True
    late = refs.make(fake.add_job(status="running"))
    await r("cancel_transcription.too_late", "cancel_transcription", ref=late)
    fake.cancel_completes = False
    gone = refs.make(fake.add_job(status="complete"))
    await r("delete_transcription", "delete_transcription", ref=gone, confirm_ref=gone)
    await r("configure_engines", "configure_engines", enabled_engines=["faster-whisper"])
    both = ["faster-whisper", "english-only"]
    await r("configure_engines.both", "configure_engines", enabled_engines=both,
            default_engine="faster-whisper")  # fmt: skip

    # transcribe_url: the same reply on both transports — a new link job, then a resubmitted one
    url = "https://example.org/talk.mp3"
    started = await r("transcribe_url.new", "transcribe_url", url=url)
    fake.fail(refs.parse(started["ref"]), "media_unavailable", "the download failed")
    await r("transcribe_url.resubmitted", "transcribe_url", url=url, resubmit=True)
    await r("transcribe_url.reused", "transcribe_url", url=url)
    fake.auto_run_s = 0.3
    await r(
        "transcribe_url.waited", "transcribe_url", url="https://example.org/short.mp3", wait_s=10
    )
    fake.auto_run_s = None
    downloading = fake.add_url_job("https://example.org/downloading.mp3", status="running")
    await r("get_work_status.url_downloading", "get_work_status", ref=refs.make(downloading))
    await r("list_transcriptions.url_jobs", "list_transcriptions", status="running", limit=3)


async def stdio_replies(
    fake: FakeBackend, live_fake: LiveServer, admin_key: str, tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> dict[str, Reply]:  # fmt: skip
    """Every scenario over stdio, admin and delete tools on, the fake over a real socket."""
    pin_fake_ids(monkeypatch)
    roots = tmp_path / "inputs"
    roots.mkdir(exist_ok=True)
    config = make_config(
        live_fake.url, fake.api_key, tmp_path, enable_admin_tools=True, enable_delete_tools=True,
        backend_admin_key=SecretStr(admin_key),
    )  # fmt: skip
    async with mcp_client_for(MxtMCPService(config)) as mcp:
        r = Recorder(mcp)
        talk = roots / "talk.mp3"
        talk.write_bytes(fake_audio(3))
        submitted = await r("transcribe_media.submitted", "transcribe_media", path=str(talk),
                            language="es")  # fmt: skip
        await r("transcribe_media.reused", "transcribe_media", path=str(talk), language="es")
        fake.fail(refs.parse(submitted["ref"]), "engine_timeout", "the engine took too long")
        await r("transcribe_media.failed_identical", "transcribe_media", path=str(talk),
                language="es")  # fmt: skip
        await r("transcribe_media.resubmitted", "transcribe_media", path=str(talk),
                language="es", resubmit=True)  # fmt: skip
        fake.auto_run_s = 0.3
        waited = roots / "waited.mp4"
        waited.write_bytes(fake_audio(2, b"video"))
        await r("transcribe_media.waited", "transcribe_media", path=str(waited), wait_s=10)
        fake.auto_run_s = None
        done = refs.make(fake.add_job(status="complete"))
        await r("get_artifact.saved", "get_artifact", ref=done, format="srt")
        await common_scenarios(r, fake, monkeypatch)
        replies = r.replies
    replay_config = make_config(live_fake.url, fake.api_key, tmp_path, reuse_scan_limit=0)
    async with mcp_client_for(MxtMCPService(replay_config)) as mcp:
        r = Recorder(mcp)
        again = roots / "again.mp3"
        again.write_bytes(fake_audio(2, b"again"))
        await invoke(mcp, "transcribe_media", {"path": str(again)})
        await r("transcribe_media.replayed", "transcribe_media", path=str(again))
        replies |= r.replies
    async with mcp_client_for(MxtMCPService(config)) as mcp:
        replies |= await rarer_scenarios(Recorder(mcp), fake, roots, monkeypatch)
    return replies


async def rarer_scenarios(
    r: Recorder, fake: FakeBackend, roots: Path, monkeypatch: pytest.MonkeyPatch
) -> dict[str, Reply]:
    """Optional keys the scenarios above never produce. Recorded last, so the refs of every
    earlier scenario stay as they were."""
    fake.auto_run_s, fake.cancel_completes = 100, True  # still running when the waits end
    slow = roots / "slow.mp3"
    slow.write_bytes(fake_audio(2, b"slow"))
    submitted = await r("transcribe_media.options.waited_out", "transcribe_media",
                        path=str(slow), options={"beam_size": 5}, wait_s=1)  # fmt: skip
    await r("cancel_transcription.waited_out", "cancel_transcription", ref=submitted["ref"],
            wait_s=1)  # fmt: skip
    fake.auto_run_s, fake.cancel_completes = None, False
    real = transcribe._submit_file

    async def changed_while_sent(*args: Any, **kwargs: Any) -> Any:
        submitted, _, attempts = await real(*args, **kwargs)
        return submitted, "0" * 64, attempts

    changing = roots / "changing.mp3"
    changing.write_bytes(fake_audio(2, b"changing"))
    with monkeypatch.context() as patch:
        patch.setattr(transcribe, "_submit_file", changed_while_sent)
        await r("transcribe_media.warnings", "transcribe_media", path=str(changing))
    spoken = fake.add_job()
    fake.complete(spoken, segments=2)
    for i, segment in enumerate(fake.jobs[spoken]["segments"]):
        segment["speaker"] = f"SPEAKER_0{i}"
    await r("get_transcript.segments.speakers", "get_transcript", ref=refs.make(spoken))
    return r.replies


@asynccontextmanager
async def http_owner(
    fake: FakeBackend, live_fake: LiveServer, admin_key: str, tmp_path: Path, **mxt: Any
) -> AsyncIterator[tuple[Client[Any], MxtMCPService]]:
    """An HTTP server under uvicorn, admin and delete tools on, and an all-scopes client."""
    settings = all_tools(admin_key) | mxt
    with serve_http(live_fake.url, fake.api_key, tmp_path, **settings) as server:
        async with server.client("owner") as mcp:
            yield mcp, server.service


def expire(service: MxtMCPService, upload_id: str) -> None:
    uploads = service.context.uploads
    assert uploads is not None
    uploads._by_id[upload_id].expires_at = uploads.clock() - 1


async def http_replies(
    fake: FakeBackend, live_fake: LiveServer, admin_key: str, tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> dict[str, Reply]:  # fmt: skip
    """Every scenario over HTTP: upload links in each state, download links, then spooling."""
    pin_fake_ids(monkeypatch)
    monkeypatch.setattr(transcribe, "BACKOFF_S", (0.0, 0.0))
    wav = b"RIFF\x00\x00\x00\x00WAVEfmt " + bytes(64)
    not_audio = b"plain text, not audio, sorry" * 4
    async with http_owner(fake, live_fake, admin_key, tmp_path) as (mcp, service):
        r = Recorder(mcp)
        link = await r("transcribe_media.link", "transcribe_media", file_names=["talk.mp3"],
                       language="es", formats=["srt"])  # fmt: skip
        await r("check_upload.waiting", "check_upload", upload_id=link["upload_id"])
        assert put(f"{link['upload_url']}/talk.mp3", fake_audio(4)).status_code == 200
        done = await r("check_upload.done", "check_upload", upload_id=link["upload_id"])
        two = await r("transcribe_media.link.two_files", "transcribe_media",
                      file_names=["a.mp3", "b.wav"])  # fmt: skip
        assert put(f"{two['upload_url']}/a.mp3", fake_audio(1, b"a")).status_code == 200
        await r("check_upload.partial", "check_upload", upload_id=two["upload_id"])
        assert put(f"{two['upload_url']}/b.wav", not_audio).status_code == 422
        await r("check_upload.partly_failed", "check_upload", upload_id=two["upload_id"])
        bad = await invoke(mcp, "transcribe_media", {"file_names": ["fake.mp3"]})
        bad_id = (bad.structured_content or {})["upload_id"]
        assert (
            put(f"{(bad.structured_content or {})['upload_url']}/fake.mp3", not_audio).status_code
            == 422
        )
        await r("check_upload.failed", "check_upload", upload_id=bad_id)
        fake.lose_replies = 1
        lost = await invoke(mcp, "transcribe_media", {"file_names": ["lost.mp3"]})
        lost_out = lost.structured_content or {}
        assert put(f"{lost_out['upload_url']}/lost.mp3", fake_audio(2, b"lost")).status_code == 502
        await r("check_upload.settled", "check_upload", upload_id=lost_out["upload_id"])
        fake.drop_before_store = 1
        unknown = await invoke(mcp, "transcribe_media", {"file_names": ["unknown.mp3"]})
        unknown_out = unknown.structured_content or {}
        assert put(f"{unknown_out['upload_url']}/unknown.mp3", wav).status_code == 502
        await r("check_upload.outcome_unknown", "check_upload", upload_id=unknown_out["upload_id"])
        fake.drop_before_store = 0
        late = await invoke(mcp, "transcribe_media", {"file_names": ["late.mp3"]})
        expire(service, (late.structured_content or {})["upload_id"])
        await r("check_upload.expired", "check_upload",
                upload_id=(late.structured_content or {})["upload_id"])  # fmt: skip
        half = await invoke(mcp, "transcribe_media", {"file_names": ["p.mp3", "q.mp3"]})
        half_out = half.structured_content or {}
        assert put(f"{half_out['upload_url']}/p.mp3", fake_audio(1, b"p")).status_code == 200
        expire(service, half_out["upload_id"])
        await r("check_upload.partly_expired", "check_upload", upload_id=half_out["upload_id"])
        busy = await invoke(mcp, "transcribe_media", {"file_names": ["busy.mp3"]})
        busy_id = (busy.structured_content or {})["upload_id"]
        assert service.context.uploads is not None
        service.context.uploads._by_id[busy_id].busy = True
        await r("check_upload.receiving", "check_upload", upload_id=busy_id)
        service.context.uploads._by_id[busy_id].busy = False
        ref = done["results"]["talk.mp3"]["ref"]
        fake.complete(refs.parse(ref))
        await r("get_artifact.link", "get_artifact", ref=ref, format="srt")
        await common_scenarios(r, fake, monkeypatch)
        replies = r.replies
    spool = tmp_path / "spool"
    spool.mkdir(exist_ok=True)
    async with http_owner(fake, live_fake, admin_key, tmp_path, spool_uploads=True,
                          spool_dir=spool) as (mcp, _):  # fmt: skip
        r = Recorder(mcp)
        data = fake_audio(3, b"spooled")
        for name, file_name in [("spooled.done", "s.mp3"), ("spooled.reused", "copy.mp3")]:
            out = await invoke(mcp, "transcribe_media", {"file_names": [file_name]})
            link_out = out.structured_content or {}
            assert put(f"{link_out['upload_url']}/{file_name}", data).status_code == 200
            await r(f"check_upload.{name}", "check_upload", upload_id=link_out["upload_id"])
        fake.lose_replies = 1
        out = await invoke(mcp, "transcribe_media", {"file_names": ["r.mp3"]})
        link_out = out.structured_content or {}
        assert put(f"{link_out['upload_url']}/r.mp3", fake_audio(2, b"replay")).status_code == 200
        await r("check_upload.spooled.replayed", "check_upload", upload_id=link_out["upload_id"])
        failed = refs.parse(
            r.replies["check_upload.spooled.done"].structured["results"]["s.mp3"]["ref"]
        )
        fake.fail(failed, "engine_failed", "the engine stopped")
        out = await invoke(mcp, "transcribe_media", {"file_names": ["s.mp3"], "resubmit": True})
        link_out = out.structured_content or {}
        assert put(f"{link_out['upload_url']}/s.mp3", data).status_code == 200
        await r("check_upload.spooled.resubmitted", "check_upload",
                upload_id=link_out["upload_id"])  # fmt: skip
        replies |= r.replies
    return replies


TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)")
PORT = re.compile(r"127\.0\.0\.1:\d+")
LINK_TOKEN = re.compile(r"(/uploads/|/files/)[A-Za-z0-9_-]{20,}")


def normalize(replies: dict[str, Reply], tmp_path: Path) -> dict[str, Any]:
    """The replies as JSON data, with what varies between runs replaced by placeholders."""
    upload_ids: dict[str, str] = {}  # numbered in order of first appearance
    for reply in replies.values():
        upload_id = reply.structured.get("upload_id")
        if isinstance(upload_id, str) and upload_id not in upload_ids:
            upload_ids[upload_id] = f"<upload-{len(upload_ids) + 1}>"

    def clean(value: Any) -> Any:
        if isinstance(value, dict):
            return {clean(k): clean(v) for k, v in value.items()}
        if isinstance(value, list):
            return [clean(v) for v in value]
        if not isinstance(value, str):
            return value
        value = value.replace(str(tmp_path), "<tmp>")
        value = TIME.sub("<time>", value)
        value = PORT.sub("127.0.0.1:<port>", value)
        value = LINK_TOKEN.sub(r"\1<token>", value)
        for upload_id, placeholder in upload_ids.items():
            value = value.replace(upload_id, placeholder)
        return value

    return {
        name: {"tool": reply.tool, "text": clean(reply.text), "structured": clean(reply.structured)}
        for name, reply in sorted(replies.items())
    }
