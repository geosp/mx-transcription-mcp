"""Every tool over stdio, on the fake backend in process: success, refusals and convergence."""

from __future__ import annotations

import base64
import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastmcp import Client
from mcp_types import ToolAnnotations
from pydantic import SecretStr

from mx_transcription_mcp.service import MxtMCPService
from mx_transcription_mcp.tasks import discovery, refs

from .conftest import (
    Discovery,
    asgi_service_for,
    assert_serves,
    call,
    call_error,
    discovery_mode,
    invoke,
    mcp_client_for,
    visible_tools,
)
from .fake_backend.app import FakeBackend, fake_audio, fake_video

WriteFile = Callable[[str, bytes], Path]
READ_TOOLS = {"describe_backend", "get_work_status", "list_transcriptions", "get_transcript"}


def job_id(ref: str) -> str:
    return refs.parse(ref)


# -- Catalog --------------------------------------------------------------------------------


def annotations_of(tool: Any) -> ToolAnnotations:
    assert tool.annotations is not None, tool.name
    annotations: ToolAnnotations = tool.annotations
    return annotations


async def test_the_in_process_server_serves_the_option_mode(
    client: Client[Any], pytestconfig: pytest.Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    mode = discovery_mode()
    assert mode == pytestconfig.getoption("--tool-discovery")  # the option reached the harnesses
    assert_serves(mode, {t.name for t in await client.list_tools()})
    # invoke() (under call() and call_error()) sends a service tool through call_tool exactly
    # when the server serves dynamic discovery, and never wraps the kit's own tools.
    sent: list[str] = []
    real_call = client.call_tool

    async def spy(name: str, arguments: dict[str, Any] | None = None, **options: Any) -> Any:
        sent.append(name)
        return await real_call(name, arguments, **options)

    monkeypatch.setattr(client, "call_tool", spy)
    await invoke(client, "describe_backend", {})
    if mode == "dynamic":
        await invoke(client, "search_tools", {"query": "describe_backend"})
        await invoke(client, "get_instructions", {})
        assert sent == ["call_tool", "search_tools", "get_instructions"]
    else:
        assert sent == ["describe_backend"]


# Catalog tests read the advertised list, so they pin eager mode.


async def test_the_stdio_catalog_and_its_annotations(
    fake: FakeBackend, tmp_path: Path, roots: Path
) -> None:
    async with mcp_client_for(asgi_service_for(fake, tmp_path, tool_discovery="eager")) as mcp:
        tools = {tool.name: tool for tool in await mcp.list_tools()}
    assert set(tools) == READ_TOOLS | {
        "transcribe_media",
        "transcribe_url",
        "get_artifact",
        "cancel_transcription",
    }
    notes = {name: annotations_of(tool) for name, tool in tools.items()}
    for name in READ_TOOLS:
        assert notes[name].read_only_hint is True, name
    write = notes["transcribe_media"]
    assert (write.read_only_hint, write.destructive_hint, write.idempotent_hint) == (
        False,
        False,
        True,
    )
    url = notes["transcribe_url"]
    assert (url.read_only_hint, url.destructive_hint, url.idempotent_hint) == (
        False,
        False,
        True,
    )
    assert notes["get_artifact"].read_only_hint is False  # it writes a local file
    assert notes["cancel_transcription"].destructive_hint is True
    for name, tool in tools.items():
        # transcribe_url is the only open-world tool: its backend fetches the link itself.
        assert annotations_of(tool).open_world_hint is (name == "transcribe_url"), name
        assert tool.description and len(tool.description) < 1200


@pytest.mark.parametrize("enabled", [True, False])
@pytest.mark.parametrize("discovery", ["eager", "dynamic"])
async def test_delete_and_admin_tools_appear_only_when_enabled(
    fake: FakeBackend, tmp_path: Path, roots: Path, discovery: Discovery, enabled: bool
) -> None:
    service = asgi_service_for(fake, tmp_path, tool_discovery=discovery,
                               enable_admin_tools=enabled, enable_delete_tools=enabled)  # fmt: skip
    async with mcp_client_for(service) as mcp:
        tools = await visible_tools(mcp)
        error = await call_error(mcp, "delete_transcription", ref="r", confirm_ref="r")
    optional = {"delete_transcription", "configure_engines"}
    assert set(tools) == READ_TOOLS | {
        "get_artifact",
        "transcribe_media",
        "transcribe_url",
        "cancel_transcription",
    } | (optional if enabled else set())
    if enabled:
        assert all(tools[name]["annotations"]["destructiveHint"] is True for name in optional)
        assert error.startswith("[invalid] ")  # it ran
    else:
        assert "Unknown tool: 'delete_transcription'" in error


# -- describe_backend -----------------------------------------------------------------------


async def test_describe_backend_lists_engines_limits_and_server(
    client: Client[Any], fake: FakeBackend
) -> None:
    fake.unavailable.add("english-only")
    out = await call(client, "describe_backend")
    engines = {e["name"]: e for e in out["engines"]}
    assert engines["faster-whisper"]["capabilities"]["options"]["beam_size"]["maximum"] == 10
    assert engines["english-only"]["state"] == "unavailable"
    assert "internal" not in json.dumps(out)  # engine URLs are scrubbed from health errors
    assert out["upload"]["max_bytes"] == fake.max_bytes
    assert out["server"]["transport"] == "stdio" and out["server"]["max_wait_s"] == 60
    assert out["next_action"] and out["message"]


async def test_describe_backend_reports_the_wait_limit_it_enforces(
    client: Client[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(discovery, "MAX_WAIT_S", 30.0)
    out = await call(client, "describe_backend")
    assert out["server"]["max_wait_s"] == 30


async def test_describe_backend_reports_an_unreachable_backend(tmp_path: Path, roots: Path) -> None:
    from .conftest import make_config

    config = make_config("http://127.0.0.1:9", "k", tmp_path, connect_timeout_s=0.5)
    async with mcp_client_for(MxtMCPService(config)) as mcp:
        text = await call_error(mcp, "describe_backend")
    assert text.startswith("[backend_unavailable]") and "127.0.0.1" not in text


async def test_a_wrong_backend_key_is_backend_auth(
    fake: FakeBackend, tmp_path: Path, roots: Path
) -> None:
    service = asgi_service_for(fake, tmp_path)
    service.config.mxt.backend_api_key = SecretStr("wrong")
    async with mcp_client_for(service) as mcp:
        text = await call_error(mcp, "describe_backend")
    assert text.startswith("[backend_auth]")
    assert "wrong" not in text and fake.api_key not in text


# -- transcribe_media -------------------------------------------------------------------------


async def test_transcribe_then_call_again_returns_the_same_job_without_reuploading(
    client: Client[Any], fake: FakeBackend, write_file: WriteFile
) -> None:
    path = write_file("talk.mp3", fake_audio(3))
    first = await call(client, "transcribe_media", path=str(path), language="es")
    assert first["status"] == "queued" and not first["reused"] and first["uploads"] == 1
    again = await call(client, "transcribe_media", path=str(path), language="es")
    assert again["ref"] == first["ref"] and again["reused"] and again["uploads"] == 0
    assert len(fake.jobs) == 1 and fake.uploads == 1
    # Submitted fields went before the file, with the key the backend fingerprints.
    [sent] = fake.submissions
    assert sent["fields"]["language"] == "es" and sent["key"].startswith("mxtm1-")
    assert len(sent["key"]) <= 128


async def test_without_the_scan_the_backend_replays_the_same_job(
    fake: FakeBackend, tmp_path: Path, write_file: WriteFile
) -> None:
    path = write_file("talk.mp3", fake_audio(2))
    service = asgi_service_for(fake, tmp_path, reuse_scan_limit=0)
    async with mcp_client_for(service) as mcp:
        first = await call(mcp, "transcribe_media", path=str(path))
        again = await call(mcp, "transcribe_media", path=str(path))
    assert again["ref"] == first["ref"] and again["replayed"] and not again["reused"]
    assert len(fake.jobs) == 1 and fake.uploads == 2


async def test_different_settings_make_a_different_job(
    client: Client[Any], fake: FakeBackend, write_file: WriteFile
) -> None:
    path = write_file("talk.mp3", fake_audio(2))
    a = await call(client, "transcribe_media", path=str(path), language="es")
    b = await call(client, "transcribe_media", path=str(path), language="es", formats=["srt"])
    c = await call(client, "transcribe_media", path=str(path), language="es",
                   options={"beam_size": 5})  # fmt: skip
    assert len({a["ref"], b["ref"], c["ref"]}) == 3
    assert b["formats"] == ["json", "srt"]  # json is always made


async def test_equivalent_spellings_converge(
    client: Client[Any], fake: FakeBackend, write_file: WriteFile
) -> None:
    """'auto' and no language, and format order, are the same request to the backend."""
    path = write_file("talk.mp3", fake_audio(2))
    a = await call(client, "transcribe_media", path=str(path), language="auto",
                   formats=["vtt", "srt"])  # fmt: skip
    b = await call(client, "transcribe_media", path=str(path), formats=["srt", "vtt", "json"])
    assert a["ref"] == b["ref"] and len(fake.jobs) == 1


async def test_a_lost_reply_is_resent_and_converges(
    client: Client[Any], fake: FakeBackend, write_file: WriteFile
) -> None:
    fake.lose_replies = 1
    path = write_file("talk.mp3", fake_audio(2))
    out = await call(client, "transcribe_media", path=str(path))
    assert out["replayed"] and len(fake.jobs) == 1 and fake.uploads == 2
    assert len({s["key"] for s in fake.submissions}) == 1


async def test_a_gateway_error_before_storing_is_resent(
    client: Client[Any], fake: FakeBackend, write_file: WriteFile
) -> None:
    fake.drop_before_store = 1
    path = write_file("talk.mp3", fake_audio(2))
    out = await call(client, "transcribe_media", path=str(path))
    assert not out["replayed"] and len(fake.jobs) == 1


async def test_persistent_backend_failure_says_to_call_again(
    client: Client[Any], fake: FakeBackend, write_file: WriteFile, monkeypatch: pytest.MonkeyPatch
) -> None:
    import mx_transcription_mcp.tasks.transcribe as transcribe

    monkeypatch.setattr(transcribe, "BACKOFF_S", (0.0, 0.0))  # no waits between the resends
    fake.drop_before_store = 5
    path = write_file("talk.mp3", fake_audio(2))
    text = await call_error(client, "transcribe_media", path=str(path))
    assert text.startswith("[backend_unavailable]") and "same" in text.lower()
    assert not fake.jobs


@pytest.mark.parametrize(
    ("args", "category", "words"),
    [
        ({"language": "xx"}, "invalid", "language"),
        ({"engine": "english-only"}, "invalid", "detect"),
        ({"engine": "english-only", "language": "en", "word_timestamps": True}, "invalid", "word"),
        ({"options": {"beam_size": 20}}, "invalid", "beam_size"),
        ({"options": {"beam_size": "5"}}, "invalid", "beam_size"),
        ({"options": {"vad_filter": 1}}, "invalid", "vad_filter"),
        ({"options": {"nope": 1}}, "invalid", "nope"),
        ({"options": {"initial_prompt": "x" * 1001}}, "invalid", "initial_prompt"),
        ({"engine": "missing"}, "invalid", "missing"),
        ({"formats": ["pdf"]}, "invalid", ""),
    ],
)
async def test_requests_the_engine_cannot_do_are_refused_before_any_upload(
    client: Client[Any], fake: FakeBackend, write_file: WriteFile,
    args: dict[str, Any], category: str, words: str,
) -> None:  # fmt: skip
    path = write_file("talk.mp3", fake_audio(2))
    text = await call_error(client, "transcribe_media", path=str(path), **args)
    assert text.startswith(f"[{category}]") or "validation error" in text.lower(), text
    assert words in text
    assert fake.uploads == 0 and fake.writes() == []


async def test_a_disabled_or_unavailable_engine_is_refused_before_upload(
    client: Client[Any], fake: FakeBackend, write_file: WriteFile
) -> None:
    path = write_file("talk.mp3", fake_audio(2))
    fake.enabled = ["faster-whisper"]
    text = await call_error(client, "transcribe_media", path=str(path), engine="english-only",
                            language="en")  # fmt: skip
    assert text.startswith("[engine_disabled]")
    fake.unavailable.add("faster-whisper")
    text = await call_error(client, "transcribe_media", path=str(path))
    assert text.startswith("[engine_unavailable]") and "internal" not in text
    assert fake.uploads == 0


async def test_files_are_checked_before_any_upload(
    client: Client[Any], fake: FakeBackend, write_file: WriteFile, tmp_path: Path, roots: Path
) -> None:
    fake.max_bytes = 1000
    big = write_file("big.mp3", fake_audio(8))
    assert (await call_error(client, "transcribe_media", path=str(big))).startswith("[too_large]")
    empty = write_file("empty.mp3", b"")
    assert "empty" in await call_error(client, "transcribe_media", path=str(empty))
    notes = write_file("notes.txt", b"hello")
    assert ".txt" in await call_error(client, "transcribe_media", path=str(notes))
    outside = tmp_path / "outside.mp3"
    outside.write_bytes(fake_audio())
    assert "[invalid]" in await call_error(client, "transcribe_media", path=str(outside))
    dotted = f"{roots}/../outside.mp3"
    assert "[invalid]" in await call_error(client, "transcribe_media", path=dotted)
    (roots / "link.mp3").symlink_to(outside)
    assert "[invalid]" in await call_error(client, "transcribe_media", path=str(roots / "link.mp3"))
    relative = "talk.mp3"
    assert "[invalid]" in await call_error(client, "transcribe_media", path=relative)
    missing = await call_error(client, "transcribe_media", path=str(roots / "missing.mp3"))
    assert "[invalid]" in missing or "[not_found]" in missing
    assert fake.uploads == 0


async def test_stdio_refuses_file_names(client: Client[Any], fake: FakeBackend) -> None:
    text = await call_error(client, "transcribe_media", file_names=["a.mp3"])
    assert "path" in text and fake.uploads == 0


async def test_a_link_in_path_goes_to_transcribe_url(
    client: Client[Any], fake: FakeBackend
) -> None:
    for link in ("https://example.com/talk.mp4", "http://example.com/watch"):
        text = await call_error(client, "transcribe_media", path=link)
        assert text.startswith("[invalid]") and "transcribe_url" in text
    assert fake.uploads == 0 and fake.submissions == []


async def test_media_the_backend_rejects_is_reported(
    client: Client[Any], fake: FakeBackend, write_file: WriteFile
) -> None:
    path = write_file("fake.mp3", b"this is plain text, not audio at all" * 3)
    text = await call_error(client, "transcribe_media", path=str(path))
    assert text.startswith("[invalid]") and "unsupported_media" in text or "audio" in text


async def test_video_is_accepted(
    client: Client[Any], fake: FakeBackend, write_file: WriteFile
) -> None:
    path = write_file("clip.mp4", fake_video())
    out = await call(client, "transcribe_media", path=str(path))
    assert out["status"] == "queued" and out["source"]["filename"] == "clip.mp4"


async def test_a_failed_identical_job_is_returned_unless_resubmit(
    client: Client[Any], fake: FakeBackend, write_file: WriteFile
) -> None:
    path = write_file("talk.mp3", fake_audio(2))
    first = await call(client, "transcribe_media", path=str(path))
    fake.fail(job_id(first["ref"]), "engine_timeout", "the engine took too long")
    again = await call(client, "transcribe_media", path=str(path))
    assert again["ref"] == first["ref"] and again["status"] == "failed"
    assert "resubmit=true" in again["next_action"]
    fresh = await call(client, "transcribe_media", path=str(path), resubmit=True)
    assert fresh["ref"] != first["ref"] and fresh["resubmitted_after"] == first["ref"]
    # Resubmitting again converges on the new job while it is alive.
    same = await call(client, "transcribe_media", path=str(path), resubmit=True)
    assert same["ref"] == fresh["ref"] and len(fake.jobs) == 2


async def test_resubmitting_converges_even_without_the_scan(
    fake: FakeBackend, tmp_path: Path, write_file: WriteFile
) -> None:
    path = write_file("talk.mp3", fake_audio(2))
    service = asgi_service_for(fake, tmp_path, reuse_scan_limit=0)
    async with mcp_client_for(service) as mcp:
        first = await call(mcp, "transcribe_media", path=str(path))
        fake.fail(job_id(first["ref"]), "engine_timeout", "slow")
        fresh = await call(mcp, "transcribe_media", path=str(path), resubmit=True)
        same = await call(mcp, "transcribe_media", path=str(path), resubmit=True)
    assert fresh["ref"] != first["ref"] and same["ref"] == fresh["ref"]
    assert len(fake.jobs) == 2


# -- get_work_status, list_transcriptions -----------------------------------------------------


async def test_status_of_each_state(client: Client[Any], fake: FakeBackend) -> None:
    running = refs.make(fake.add_job(status="running"))
    out = await call(client, "get_work_status", ref=running)
    assert out["status"] == "running" and "wait_s=60" in out["next_action"]
    failed = refs.make(fake.add_job(status="failed"))
    out = await call(client, "get_work_status", ref=failed)
    assert out["error"]["code"] == "media_invalid" and "fixed file" in out["next_action"]
    cancelled = refs.make(fake.add_job(status="cancelled"))
    out = await call(client, "get_work_status", ref=cancelled)
    assert out["status"] == "cancelled"


@pytest.mark.parametrize(
    "value", ["abc", "transcription:XYZ", "job:" + "a" * 32, "transcription:" + "A" * 32]
)
async def test_bad_refs_are_invalid(client: Client[Any], value: str) -> None:
    assert (await call_error(client, "get_work_status", ref=value)).startswith("[invalid]")


async def test_a_missing_job_is_reported_as_not_found(client: Client[Any]) -> None:
    out = await call(client, "get_work_status", ref=refs.make("0" * 32))
    assert out["status"] == "not_found" and "list_transcriptions" in out["next_action"]


async def test_list_pages_and_filters(client: Client[Any], fake: FakeBackend) -> None:
    for _ in range(3):
        fake.add_job(status="complete")
    fake.add_job(status="failed")
    page = await call(client, "list_transcriptions", limit=2)
    assert page["total"] == 4 and len(page["items"]) == 2 and page["next_offset"] == 2
    rest = await call(client, "list_transcriptions", limit=2, offset=2)
    assert rest["next_offset"] is None
    failed = await call(client, "list_transcriptions", status="failed")
    assert [i["status"] for i in failed["items"]] == ["failed"]
    assert "transcription:" in failed["items"][0]["ref"]


async def test_list_is_bounded(client: Client[Any]) -> None:
    text = await call_error(client, "list_transcriptions", limit=500)
    assert text.startswith("1 validation error for call[list_transcriptions]\nlimit"), text
    assert "less than or equal to 50 " in text


async def test_a_result_value_of_another_type_is_left_out(
    client: Client[Any], fake: FakeBackend, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="mx_transcription_mcp")
    job = fake.add_job(status="complete")
    result = fake.jobs[job]["result"]
    result.update(language=3, segment_count="12", engine=7, warnings="abc", features=["x"])
    ref = refs.make(job)
    summary = (await call(client, "get_work_status", ref=ref))["result"]
    assert not {"language", "segment_count", "warnings", "features"} & set(summary)
    assert summary["engine"] == "faster-whisper" and summary["warning_count"] == 0
    assert summary["word_count"] == result["word_count"]  # the values that fit stay
    transcript = await call(client, "get_transcript", ref=ref)
    assert not {"language", "segment_count"} & set(transcript["summary"])
    listed = await call(client, "list_transcriptions")
    assert "detected_language" not in listed["items"][0]
    logged = {r.getMessage() for r in caplog.records if "a reply" in r.getMessage()}
    assert logged == {
        "left out language, segment_count, warnings, features from a reply: unexpected type",
        "left out detected_language from a reply: unexpected type",
        "replaced engine with the job's in a reply: unexpected type",
    }


async def test_a_null_result_engine_is_replaced_by_the_jobs(
    client: Client[Any], fake: FakeBackend, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="mx_transcription_mcp")
    job = fake.add_job(status="complete")
    fake.jobs[job]["result"]["engine"] = None
    summary = (await call(client, "get_work_status", ref=refs.make(job)))["result"]
    assert summary["engine"] == fake.jobs[job]["engine"]
    del fake.jobs[job]["result"]["engine"]  # absent: the job's engine, as before, unlogged
    summary = (await call(client, "get_work_status", ref=refs.make(job)))["result"]
    assert summary["engine"] == fake.jobs[job]["engine"]
    logged = [r.getMessage() for r in caplog.records if "a reply" in r.getMessage()]
    assert logged == ["replaced engine with the job's in a reply: unexpected type"]


# -- get_transcript -------------------------------------------------------------------------


@pytest.fixture
def done(fake: FakeBackend) -> str:
    return refs.make(fake.add_job(status="complete", word_timestamps=True))


def transcript_text(fake: FakeBackend, ref: str) -> str:
    return str(fake.jobs[job_id(ref)]["text"])


async def test_a_transcript_not_ready_is_not_ready(client: Client[Any], fake: FakeBackend) -> None:
    ref = refs.make(fake.add_job(status="running"))
    text = await call_error(client, "get_transcript", ref=ref)
    assert text.startswith("[not_ready]") and "get_work_status" in text


async def test_segments_page_through_with_cursors(client: Client[Any], done: str) -> None:
    out = await call(client, "get_transcript", ref=done, limit=5)
    seen = [s["index"] for s in out["segments"]]
    assert out["summary"]["segment_count"] == 12 and "words" not in out["segments"][0]
    while out.get("next_cursor"):
        out = await call(client, "get_transcript", ref=done, cursor=out["next_cursor"])
        seen += [s["index"] for s in out["segments"]]
    assert seen == list(range(12))


async def test_segments_respect_the_character_budget(
    client: Client[Any], fake: FakeBackend
) -> None:
    fake.segment_count = 60
    ref = refs.make(fake.add_job(status="complete"))
    out = await call(client, "get_transcript", ref=ref, limit=200, max_chars=200)
    assert 1 <= out["returned"] <= 5 and out["chars"] <= 200 + 60
    assert out["next_cursor"]


async def test_text_mode_rebuilds_the_exact_transcript(
    client: Client[Any], fake: FakeBackend
) -> None:
    fake.segment_count = 40
    fake.segment_text = "Segment {i} says    something   with spaces and ünïcode"
    ref = refs.make(fake.add_job(status="complete"))
    for budget in (200, 333, 1000, 20000):
        out = await call(client, "get_transcript", ref=ref, mode="text", max_chars=budget)
        pieces = [out["text"]]
        while out.get("next_cursor"):
            out = await call(client, "get_transcript", ref=ref, cursor=out["next_cursor"])
            assert out["chars"] <= budget
            pieces.append(out["text"])
        assert "".join(pieces) == transcript_text(fake, ref), budget


async def test_one_long_segment_is_cut_into_pieces(client: Client[Any], fake: FakeBackend) -> None:
    fake.segment_count = 2
    fake.segment_text = "word{i} " * 200 + "end"
    ref = refs.make(fake.add_job(status="complete"))
    out = await call(client, "get_transcript", ref=ref, mode="text", max_chars=300)
    pieces = [out["text"]]
    while out.get("next_cursor"):
        out = await call(client, "get_transcript", ref=ref, cursor=out["next_cursor"])
        assert out["chars"] <= 300
        pieces.append(out["text"])
    assert "".join(pieces) == transcript_text(fake, ref) and len(pieces) > 4


async def test_a_time_range(client: Client[Any], done: str) -> None:
    out = await call(client, "get_transcript", ref=done, start_seconds=12, end_seconds=21)
    assert [s["index"] for s in out["segments"]] == [2, 3, 4]
    text = await call_error(client, "get_transcript", ref=done, start_seconds=5, end_seconds=5)
    assert text.startswith("[invalid]")


async def test_words_are_bounded(client: Client[Any], done: str) -> None:
    out = await call(client, "get_transcript", ref=done, include_words=True, limit=2)
    assert out["segments"][0]["words"][0]["text"] == "This"
    text = await call_error(client, "get_transcript", ref=done, include_words=True, limit=51)
    assert text.startswith("[invalid]") and "50" in text


async def test_cursors_are_checked(client: Client[Any], fake: FakeBackend, done: str) -> None:
    out = await call(client, "get_transcript", ref=done, limit=2)
    other = refs.make(fake.add_job(status="complete"))
    text = await call_error(client, "get_transcript", ref=other, cursor=out["next_cursor"])
    assert text.startswith("[invalid]")
    forged = base64.urlsafe_b64encode(b'{"v":1,"j":"x","m":"rm -rf"}').decode().rstrip("=")
    assert (await call_error(client, "get_transcript", ref=done, cursor=forged)).startswith(
        "[invalid]"
    )
    assert (await call_error(client, "get_transcript", ref=done, cursor="!!")).startswith(
        "[invalid]"
    )


async def test_limits_are_enforced_by_the_schema(client: Client[Any], done: str) -> None:
    for name, value in [("limit", 201), ("max_chars", 50_000)]:
        text = await call_error(client, "get_transcript", ref=done, **{name: value})
        assert text.startswith("1 validation error for call[get_transcript]\n" + name), text


# -- get_artifact ---------------------------------------------------------------------------


async def test_save_an_artifact_and_refuse_to_overwrite(
    client: Client[Any], fake: FakeBackend, done: str, tmp_path: Path
) -> None:
    out = await call(client, "get_artifact", ref=done, format="srt")
    path = Path(out["path"])
    assert path.parent == tmp_path / "out" and path.read_bytes().startswith(b"1\n00:00:00,000")
    assert out["verified"] is True
    text = await call_error(client, "get_artifact", ref=done, format="srt")
    assert "overwrite" in text
    path.write_bytes(b"changed")
    again = await call(client, "get_artifact", ref=done, format="srt", overwrite=True)
    assert Path(again["path"]).read_bytes().startswith(b"1\n")


async def test_save_as_stays_in_the_output_folder(
    client: Client[Any], done: str, tmp_path: Path
) -> None:
    out = await call(client, "get_artifact", ref=done, format="vtt", save_as="sub/talk.vtt")
    assert Path(out["path"]) == tmp_path / "out" / "sub" / "talk.vtt"
    for bad in ("../escape.vtt", "/etc/passwd"):
        assert "[invalid]" in await call_error(client, "get_artifact", ref=done, format="vtt",
                                               save_as=bad)  # fmt: skip
    assert not (tmp_path / "escape.vtt").exists()


async def test_a_corrupt_download_is_not_kept(
    client: Client[Any], fake: FakeBackend, done: str, tmp_path: Path
) -> None:
    fake.corrupt_artifacts = True
    text = await call_error(client, "get_artifact", ref=done, format="txt")
    assert text.startswith("[backend_unavailable]")
    assert not list((tmp_path / "out").glob("*")) if (tmp_path / "out").exists() else True


async def test_a_format_not_requested_is_refused(client: Client[Any], fake: FakeBackend) -> None:
    ref = refs.make(fake.add_job(status="complete", formats=["json", "txt"]))
    text = await call_error(client, "get_artifact", ref=ref, format="srt")
    assert text.startswith("[not_found]") or text.startswith("[invalid]")
    assert "txt" in text


async def test_an_artifact_before_completion_is_not_ready(
    client: Client[Any], fake: FakeBackend
) -> None:
    ref = refs.make(fake.add_job())
    assert (await call_error(client, "get_artifact", ref=ref, format="txt")).startswith(
        "[not_ready]"
    )


# -- cancel_transcription -------------------------------------------------------------------


async def test_cancel_a_queued_job(client: Client[Any], fake: FakeBackend) -> None:
    ref = refs.make(fake.add_job())
    out = await call(client, "cancel_transcription", ref=ref)
    assert out["status"] == "cancelled" and out["cancel_requested"]


async def test_cancel_a_finished_job_says_so(client: Client[Any], fake: FakeBackend) -> None:
    ref = refs.make(fake.add_job(status="complete"))
    text = await call_error(client, "cancel_transcription", ref=ref)
    assert text.startswith("[conflict]") and "complete" in text


async def test_a_cancel_that_arrives_too_late(client: Client[Any], fake: FakeBackend) -> None:
    fake.cancel_completes = True
    ref = refs.make(fake.add_job(status="running"))
    out = await call(client, "cancel_transcription", ref=ref)
    assert out["status"] == "complete"


# -- delete_transcription, configure_engines ------------------------------------------------


async def test_delete_needs_the_ref_repeated(admin_client: Client[Any], fake: FakeBackend) -> None:
    ref = refs.make(fake.add_job(status="complete"))
    text = await call_error(admin_client, "delete_transcription", ref=ref, confirm_ref="yes")
    assert text.startswith("[invalid]") and job_id(ref) in fake.jobs
    out = await call(admin_client, "delete_transcription", ref=ref, confirm_ref=ref)
    assert out["deleted"] == ref and job_id(ref) not in fake.jobs
    again = await call_error(admin_client, "delete_transcription", ref=ref, confirm_ref=ref)
    assert again.startswith("[not_found]")


async def test_delete_refuses_active_work(admin_client: Client[Any], fake: FakeBackend) -> None:
    ref = refs.make(fake.add_job(status="running"))
    text = await call_error(admin_client, "delete_transcription", ref=ref, confirm_ref=ref)
    assert text.startswith("[conflict]") and "cancel_transcription" in text


async def test_configure_engines(admin_client: Client[Any], fake: FakeBackend) -> None:
    out = await call(admin_client, "configure_engines", enabled_engines=["faster-whisper"])
    assert out["after"]["enabled_engines"] == ["faster-whisper"] and fake.enabled == [
        "faster-whisper"
    ]
    assert "english-only" in out["before"]["enabled_engines"]
    text = await call_error(admin_client, "configure_engines", default_engine="nope")
    assert text.startswith("[invalid]")
    text = await call_error(admin_client, "configure_engines", default_engine="english-only")
    assert text.startswith("[invalid]")  # not enabled: the backend's 422
    assert fake.default_engine == "faster-whisper"


async def test_configure_engines_without_the_admin_key(
    fake: FakeBackend, tmp_path: Path, roots: Path
) -> None:
    service = asgi_service_for(fake, tmp_path, enable_admin_tools=True)
    async with mcp_client_for(service) as mcp:
        text = await call_error(mcp, "configure_engines", default_engine="faster-whisper")
    assert text.startswith("[backend_auth]")
    assert ("PATCH", "/api/v1/engines") not in fake.requests
