"""The error envelope: every failure in a tool body carries its category, or `server_error`.

A failure is an `isError` result whose text is unchanged, plus the structured content
`{"error": {"code", "message" (the text), "details": {"next_action", "backend_code"?}}}`, built
only in `results.py` (plan D6, R7, R8). Calls route by the server's mode (`conftest.invoke`), so
the dynamic run checks the proxied path too. A job that failed is still a success (R9).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pytest
from fastmcp import Client
from fastmcp.client.client import CallToolResult
from fastmcp.exceptions import ToolError

from mx_transcription_mcp.auth import TOOL_SCOPES
from mx_transcription_mcp.backend.errors import Category
from mx_transcription_mcp.results import (
    NEXT_ACTIONS,
    SERVER_ERROR_ACTION,
    tool_errors,
    tool_result,
)
from mx_transcription_mcp.tasks import refs
from mx_transcription_mcp.tasks.discovery import server_view

from .conftest import LiveServer, call, invoke
from .fake_backend.app import PREFIX, FakeBackend, fake_audio
from .test_http import serve_http

INVALID_ACTION = NEXT_ACTIONS[Category.INVALID]


def envelope(result: CallToolResult) -> dict[str, Any]:
    """The error of an `isError` result, whose message is the result's only text block."""
    assert result.is_error, result
    assert len(result.content) == 1
    assert result.structured_content is not None
    error: dict[str, Any] = result.structured_content["error"]
    assert error["message"] == getattr(result.content[0], "text", None)
    assert set(result.structured_content) == {"error"}
    return error


async def failure(client: Client[Any], tool: str, **args: Any) -> dict[str, Any]:
    return envelope(await invoke(client, tool, args, raise_on_error=False))


def dumped(result: CallToolResult) -> str:
    """Everything the client got: text, structured content, metadata and data."""
    return repr(result)


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("get_work_status", {}),
        ("get_transcript", {}),
        ("get_artifact", {"format": "srt"}),
        ("cancel_transcription", {}),
        ("delete_transcription", {"confirm_ref": "abc"}),
    ],
)
async def test_a_malformed_ref_is_invalid(
    admin_client: Client[Any], tool: str, args: dict[str, Any]
) -> None:
    error = await failure(admin_client, tool, ref="abc", **args)
    assert error["code"] == "invalid" and error["message"].startswith("[invalid] ")
    assert error["details"] == {"next_action": INVALID_ACTION}
    assert error["message"].endswith(f"\nNext action: {INVALID_ACTION}")


async def test_a_task_refusal_keeps_its_own_next_action(
    admin_client: Client[Any], fake: FakeBackend
) -> None:
    ref = refs.make(fake.add_job(status="complete"))
    error = await failure(admin_client, "delete_transcription", ref=ref, confirm_ref="nope")
    assert error["code"] == "invalid"
    assert error["details"] == {
        "next_action": f"Call again with confirm_ref={ref!r} once the user has agreed."
    }


async def test_a_backend_code_goes_with_the_category(
    admin_client: Client[Any], fake: FakeBackend
) -> None:
    ref = refs.make(fake.add_job(status="running"))
    error = await failure(admin_client, "delete_transcription", ref=ref, confirm_ref=ref)
    assert error["code"] == "conflict" and error["message"].startswith("[conflict] ")
    assert error["details"]["backend_code"] == "job_active"
    assert error["details"]["next_action"].startswith("It is still running: cancel it")


async def test_an_unknown_outcome_says_what_to_check(
    client: Client[Any], fake: FakeBackend
) -> None:
    ref = refs.make(fake.add_job(status="running"))
    fake.fail_next.append((PREFIX + "/{job_id}/cancel", 500, None))
    error = await failure(client, "cancel_transcription", ref=ref)
    assert error["code"] == "outcome_unknown"
    assert error["details"] == {
        "next_action": f"Check what happened with get_work_status(ref={ref!r}) before trying again."
    }  # no backend code: the backend gave none


async def test_a_body_that_raises_is_a_server_error(
    client: Client[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def boom(api: Any) -> Any:
        raise KeyError("secret")

    monkeypatch.setattr("mx_transcription_mcp.features.describe_backend.tool.describe", boom)
    result = await invoke(client, "describe_backend", {}, raise_on_error=False)
    assert envelope(result) == {
        "code": "server_error",
        "message": "describe_backend failed (KeyError)",
        "details": {"next_action": SERVER_ERROR_ACTION},
    }
    assert "secret" not in dumped(result)


async def test_a_tool_error_from_a_body_is_a_server_error(
    client: Client[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def refuse(api: Any) -> Any:
        raise ToolError("secret")

    monkeypatch.setattr("mx_transcription_mcp.features.describe_backend.tool.describe", refuse)
    result = await invoke(client, "describe_backend", {}, raise_on_error=False)
    assert envelope(result)["message"] == "describe_backend failed (ToolError)"
    assert "secret" not in dumped(result)


async def test_a_reply_builder_that_raises_is_a_server_error(
    client: Client[Any], fake: FakeBackend, monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:  # fmt: skip
    caplog.set_level(logging.WARNING, logger="mx_transcription_mcp")
    monkeypatch.setattr(
        "mx_transcription_mcp.features.describe_backend.tool.server_view",
        lambda *a: {**server_view(*a), "stray": "secret"},
    )
    result = await invoke(client, "describe_backend", {}, raise_on_error=False)
    assert envelope(result) == {
        "code": "server_error",
        "message": "describe_backend failed (ValidationError)",  # the model refused the key
        "details": {"next_action": SERVER_ERROR_ACTION},
    }
    assert "secret" not in dumped(result)
    logged = [r.getMessage() for r in caplog.records if "describe_backend" in r.getMessage()]
    assert logged == [  # what drifted, by name, never its value
        "tool describe_backend failed (ValidationError: DescribeBackendReply refused server)"
    ]

    def broken(job: Any, timed_out: bool) -> Any:
        raise ValueError("secret")

    monkeypatch.setattr("mx_transcription_mcp.tasks.status.waited_view", broken)
    result = await invoke(
        client, "get_work_status", {"ref": refs.make(fake.add_job())}, raise_on_error=False
    )
    assert envelope(result)["message"] == "get_work_status failed (ValueError)"
    assert "secret" not in dumped(result)


def success_args(tool: str, fake: FakeBackend, roots: Path) -> dict[str, Any]:
    """Arguments with which `tool` succeeds over stdio, all tools on."""
    done = refs.make(fake.add_job(status="complete"))
    media = roots / "a.mp3"
    media.write_bytes(fake_audio(2))
    args: dict[str, dict[str, Any]] = {
        "describe_backend": {},
        "transcribe_media": {"path": str(media)},
        "transcribe_url": {"url": "https://example.org/a.mp3"},
        "get_work_status": {"ref": done},
        "list_transcriptions": {},
        "get_transcript": {"ref": done},
        "get_artifact": {"ref": done, "format": "srt"},
        "cancel_transcription": {"ref": refs.make(fake.add_job())},
        "delete_transcription": {"ref": done, "confirm_ref": done},
        "configure_engines": {"enabled_engines": ["faster-whisper"]},
    }
    return args[tool]


def break_reply(monkeypatch: pytest.MonkeyPatch, tool: str) -> None:
    def broken(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("secret")

    monkeypatch.setattr(f"mx_transcription_mcp.features.{tool}.tool.reply", broken)


@pytest.mark.parametrize("tool", [name for name in TOOL_SCOPES if name != "check_upload"])
async def test_every_tool_builds_its_reply_inside_the_error_handling(
    admin_client: Client[Any], fake: FakeBackend, roots: Path, monkeypatch: pytest.MonkeyPatch,
    tool: str,
) -> None:  # fmt: skip
    args = success_args(tool, fake, roots)
    break_reply(monkeypatch, tool)
    result = await invoke(admin_client, tool, args, raise_on_error=False)
    assert envelope(result)["message"] == f"{tool} failed (RuntimeError)"
    assert "secret" not in dumped(result)


@pytest.mark.parametrize("tool", ["transcribe_media", "get_artifact", "check_upload"])
async def test_every_http_reply_is_built_inside_the_error_handling(
    fake: FakeBackend, live_fake: LiveServer, api_key: str, tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch, tool: str,
) -> None:  # fmt: skip
    """The tools whose replies differ over HTTP, and the one that exists only there."""
    with serve_http(live_fake.url, api_key, tmp_path) as server:
        async with server.client("owner") as mcp:
            link = await call(mcp, "transcribe_media", file_names=["a.mp3"])
            calls: dict[str, dict[str, Any]] = {
                "transcribe_media": {"file_names": ["b.mp3"]},
                "get_artifact": {
                    "ref": refs.make(fake.add_job(status="complete")),
                    "format": "srt",
                },
                "check_upload": {"upload_id": link["upload_id"]},
            }
            break_reply(monkeypatch, tool)
            result = await invoke(mcp, tool, calls[tool], raise_on_error=False)
    assert envelope(result)["message"] == f"{tool} failed (RuntimeError)"
    assert "secret" not in dumped(result)


def test_a_body_without_a_reply_is_a_server_error() -> None:
    with tool_errors("some_tool") as call:
        pass
    result = tool_result(call)
    assert result.is_error and result.structured_content == {
        "error": {
            "code": "server_error",
            "message": "some_tool failed (no reply)",
            "details": {"next_action": SERVER_ERROR_ACTION},
        }
    }


async def test_a_failed_job_is_a_success(client: Client[Any], fake: FakeBackend) -> None:
    job = fake.add_job()
    fake.fail(job, "media_invalid", "not audio")
    result = await invoke(client, "get_work_status", {"ref": refs.make(job)})
    assert result.is_error is False
    assert result.structured_content is not None
    assert result.structured_content["status"] == "failed"
    assert result.structured_content["error"] == {"code": "media_invalid", "message": "not audio"}
