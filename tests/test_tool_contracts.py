"""Protocol contract tests: what each tool advertises and returns, on every client harness.

A cell is one server, in one discovery mode, behind one transport: a client in process, over
HTTP under uvicorn (`LiveServer`), or over a stdio subprocess. Cells in both modes sit side by
side in one run, whatever `--tool-discovery` says, because the comparisons need both. A cell
speaks raw MCP results (JSON objects), so every transport is checked the same way. Admin and
delete tools are on in every cell; `check_upload` exists only over HTTP (notes.md#d7).

- Each cell starts, advertises each tool's reply-model schema, and answers.
- A search entry equals the eager `tools/list` entry; a proxied call equals a direct one, for
  successes and errors (this extends the in-process check `test_tool_discovery.py` had).
- Every edge reply from `reply_scenarios.py` meets its advertised schema; a reply missing a key
  or carrying another branch's key doesn't. These replies come from servers in the
  `--tool-discovery` mode, in process (stdio settings) and over HTTP, not from cells, so each
  CI run checks them in its own mode (R11), as `test_reply_parity.py` does.
- Every error category reaches the client as the same `error.code` on direct and proxied calls;
  a framework refusal (an unknown tool) carries no code.
"""

from __future__ import annotations

import asyncio
import copy
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import pytest
from fastmcp import Client
from jsonschema.validators import validator_for
from pydantic import BaseModel

from mx_transcription_mcp import __version__
from mx_transcription_mcp import replies as r
from mx_transcription_mcp.backend.errors import Category
from mx_transcription_mcp.tasks import refs

from .conftest import (
    Discovery,
    LiveServer,
    all_tools_env,
    asgi_service_for,
    mcp_client_for,
    search_hit,
    server_env,
)
from .fake_backend.app import PREFIX, FakeBackend, fake_audio
from .reply_scenarios import Reply, http_replies, stdio_replies
from .test_guards import StdioSession
from .test_http import all_tools, serve_http

Transport = Literal["in_process", "http", "stdio"]
Send = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]
TRANSPORTS: list[Transport] = ["in_process", "http", "stdio"]
MODES: list[Discovery] = ["eager", "dynamic"]
CELLS = [(transport, mode) for transport in TRANSPORTS for mode in MODES]


def reply_models(http: bool) -> dict[str, type[BaseModel]]:
    """Each service tool's reply model on a transport (notes.md#audit; plan D4)."""
    models: dict[str, type[BaseModel]] = {
        "describe_backend": r.DescribeBackendReply,
        "transcribe_media": r.TranscribeMediaLinkReply if http else r.TranscribeMediaLocalReply,
        "transcribe_url": r.TranscribeUrlReply,
        "get_work_status": r.GetWorkStatusReply,
        "list_transcriptions": r.ListTranscriptionsReply,
        "get_transcript": r.GetTranscriptReply,
        "get_artifact": r.GetArtifactLinkReply if http else r.GetArtifactSavedReply,
        "cancel_transcription": r.CancelTranscriptionReply,
        "delete_transcription": r.DeleteTranscriptionReply,
        "configure_engines": r.ConfigureEnginesReply,
    }
    if http:
        models["check_upload"] = r.CheckUploadReply
    return models


@dataclass
class Cell:
    """One server, in one discovery mode, behind one transport."""

    transport: Transport
    mode: Discovery
    send: Send
    inputs: Path  # the server's file root
    server: dict[str, Any]  # `serverInfo` from the `initialize` result

    @property
    def tools(self) -> dict[str, type[BaseModel]]:
        return reply_models(self.transport == "http")

    async def request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        """A raw MCP result."""
        return await self.send(method, params)

    async def direct(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """A `tools/call` of `tool` by its own name (hidden tools stay callable in dynamic mode)."""
        return await self.request("tools/call", {"name": tool, "arguments": arguments})

    async def call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """A `tools/call` of `tool` as the mode serves it: through `call_tool` in dynamic mode."""
        if self.mode == "dynamic":
            return await self.direct("call_tool", {"name": tool, "arguments": arguments})
        return await self.direct(tool, arguments)

    async def entries(self) -> dict[str, dict[str, Any]]:
        """Each service tool's entry as a client finds it: `tools/list` in eager mode; in dynamic
        mode, the hit of a `search_tools` query for the tool's exact name."""
        if self.mode == "eager":
            listed = await self.request("tools/list", {})
            return {tool["name"]: tool for tool in listed["tools"]}
        found: dict[str, dict[str, Any]] = {}
        for name in self.tools:
            result = await self.direct("search_tools", {"query": name})
            found[name] = search_hit(result["structuredContent"], name)
        return found


def client_send(mcp: Client[Any]) -> Send:
    async def send(method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method == "tools/list":
            result: BaseModel = await mcp.list_tools_mcp()
        elif method == "tools/call":
            result = await mcp.call_tool_mcp(params["name"], params.get("arguments", {}))
        else:
            raise ValueError(method)
        return result.model_dump(by_alias=True, mode="json", exclude_none=True)

    return send


def server_info(mcp: Client[Any]) -> dict[str, Any]:
    """The server's `serverInfo`, from whichever handshake the client negotiated."""
    assert mcp.server_info is not None
    info: dict[str, Any] = mcp.server_info.model_dump(by_alias=True, mode="json")
    return info


def stdio_send(session: StdioSession) -> Send:
    async def send(method: str, params: dict[str, Any]) -> dict[str, Any]:
        return await asyncio.to_thread(session.request, method, params)

    return send


@dataclass
class Setting:
    """What every cell of a test shares: the fake backend and a scratch folder."""

    fake: FakeBackend
    live_fake: LiveServer
    admin_key: str
    tmp_path: Path

    @asynccontextmanager
    async def cell(self, transport: Transport, mode: Discovery) -> AsyncIterator[Cell]:
        root = self.tmp_path / f"{transport}-{mode}"
        inputs = root / "inputs"
        inputs.mkdir(parents=True)
        fake, admin_key = self.fake, self.admin_key
        optional = all_tools(admin_key)
        if transport == "in_process":
            service = asgi_service_for(fake, root, tool_discovery=mode, **optional)
            async with mcp_client_for(service) as mcp:
                yield Cell(transport, mode, client_send(mcp), inputs, server_info(mcp))
        elif transport == "http":
            with serve_http(
                self.live_fake.url, fake.api_key, root, discovery=mode, **optional
            ) as s:
                async with s.client("owner") as mcp:
                    yield Cell(transport, mode, client_send(mcp), inputs, server_info(mcp))
        else:
            env = (
                server_env(self.live_fake.url, fake.api_key, discovery=mode)
                | all_tools_env(admin_key)
                | {
                    "MX_TRANSCRIPTION_MCP_FILE_ROOTS": str(inputs),
                    "MX_TRANSCRIPTION_MCP_OUTPUT_DIR": str(root / "out"),
                }
            )
            session = StdioSession(env)
            try:
                server = session.initialize()["serverInfo"]
                yield Cell(transport, mode, stdio_send(session), inputs, server)
            finally:
                session.close()

    @asynccontextmanager
    async def both(self, transport: Transport) -> AsyncIterator[tuple[Cell, Cell]]:
        """The eager and the dynamic cell of a transport."""
        async with self.cell(transport, "eager") as eager, self.cell(transport, "dynamic") as dyn:
            yield eager, dyn


@pytest.fixture
def setting(fake: FakeBackend, live_fake: LiveServer, admin_key: str, tmp_path: Path) -> Setting:
    return Setting(fake, live_fake, admin_key, tmp_path)


@pytest.fixture
async def cell(request: pytest.FixtureRequest, setting: Setting) -> AsyncIterator[Cell]:
    async with setting.cell(*request.param) as opened:
        yield opened


def every_cell() -> pytest.MarkDecorator:
    return pytest.mark.parametrize("cell", CELLS, indirect=True, ids=[f"{t}-{m}" for t, m in CELLS])


def every_transport() -> pytest.MarkDecorator:
    return pytest.mark.parametrize("transport", TRANSPORTS)


# -- Each cell starts, advertises and answers ------------------------------------------------


@every_cell()
async def test_each_tool_advertises_its_reply_models_schema(cell: Cell) -> None:
    entries = await cell.entries()
    assert set(entries) == set(cell.tools)  # so check_upload is absent over stdio
    for name, model in cell.tools.items():
        assert entries[name]["name"] == name
        assert entries[name]["outputSchema"] == r.output_schema(model), name


@every_cell()
async def test_each_cell_answers(cell: Cell) -> None:
    assert cell.server["version"] == __version__ == "0.2.1"  # this plan's release (D7)
    result = await cell.call("describe_backend", {})
    assert result.get("isError", False) is False, result
    transport = "http" if cell.transport == "http" else "stdio"
    assert result["structuredContent"]["server"]["transport"] == transport


# -- Discovery and call parity (R5, R6) ------------------------------------------------------


@every_transport()
async def test_a_search_entry_equals_the_eager_entry(
    setting: Setting, transport: Transport
) -> None:
    async with setting.both(transport) as (eager, dynamic):
        listed, found = await eager.entries(), await dynamic.entries()
    assert found == listed  # outputSchema, annotations, _meta and all


@every_transport()
async def test_a_proxied_call_equals_a_direct_one(setting: Setting, transport: Transport) -> None:
    fake = setting.fake
    done = refs.make(fake.add_job(status="complete"))
    running = refs.make(fake.add_job(status="running"))
    calls: list[tuple[str, dict[str, Any], bool]] = [  # deterministic replies; is it an error
        ("describe_backend", {}, False),
        ("list_transcriptions", {}, False),
        ("get_transcript", {"ref": done, "mode": "text", "max_chars": 200}, False),
        ("get_work_status", {"ref": "abc"}, True),
        ("get_transcript", {"ref": running}, True),
        ("delete_transcription", {"ref": running, "confirm_ref": running}, True),
    ]
    async with setting.cell(transport, "dynamic") as cell:
        for tool, args, failing in calls:
            proxied, direct = await cell.call(tool, args), await cell.direct(tool, args)
            assert proxied == direct, tool
            assert direct.get("isError", False) is failing, direct


# -- Every edge reply meets its advertised schema (R2, R3) -----------------------------------


TRANSCRIPT_BRANCHES: dict[str, dict[str, Any]] = {
    "segments": {"text": "x"},
    "text": {"segments": []},
}
OTHER_FILE_BRANCH: dict[str, dict[str, Any]] = {
    "done": {"category": "invalid"},
    "failed": {"ref": "transcription:x"},
}


def without(data: dict[str, Any], key: str) -> dict[str, Any]:
    return {k: v for k, v in data.items() if k != key}


def mutations(reply: Reply) -> Iterator[tuple[str, dict[str, Any]]]:
    """Replies the schema must refuse: each required key left out, another branch's key added,
    and a key of the reply's own branch left out."""
    data = reply.structured
    for key in reply.schema.get("required", []):
        yield f"without {key}", without(data, key)
    if reply.tool == "get_transcript":
        yield "the other mode's key", {**data, **TRANSCRIPT_BRANCHES[data["mode"]]}
        yield "without its mode's key", without(data, data["mode"])
    elif reply.tool == "get_work_status":
        if data["status"] in ("not_found", "deleted"):
            yield "a job's key", {**data, "stage": "queued"}
        else:
            yield "without stage", without(data, "stage")
    elif reply.tool == "check_upload":
        for name, result in data["results"].items():
            other = copy.deepcopy(data)
            other["results"][name].update(OTHER_FILE_BRANCH[result["status"]])
            yield f"{name}: the other status's key", other
            missing = copy.deepcopy(data)
            del missing["results"][name]["ref" if result["status"] == "done" else "detail"]
            yield f"{name}: without its status's key", missing


@pytest.mark.parametrize("transport", ["stdio", "http"])
async def test_every_edge_reply_meets_its_advertised_schema(
    fake: FakeBackend, live_fake: LiveServer, admin_key: str, tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch, transport: str,
) -> None:  # fmt: skip
    record = stdio_replies if transport == "stdio" else http_replies
    replies = await record(fake, live_fake, admin_key, tmp_path, monkeypatch)
    assert {reply.tool for reply in replies.values()} == set(reply_models(transport == "http"))
    for name, reply in replies.items():
        validator = validator_for(reply.schema)(reply.schema)
        assert [e.message for e in validator.iter_errors(reply.structured)] == [], name
        for change, mutated in mutations(reply):
            assert not validator.is_valid(mutated), f"{name}, {change}"


# -- Errors: one code on every path (R7, R10) ------------------------------------------------


Case = Callable[["Setting", Cell], tuple[str, dict[str, Any]]]


def invalid(s: Setting, cell: Cell) -> tuple[str, dict[str, Any]]:
    return "get_work_status", {"ref": "abc"}


def not_found(s: Setting, cell: Cell) -> tuple[str, dict[str, Any]]:
    return "get_transcript", {"ref": refs.make("0" * 32)}


def not_ready(s: Setting, cell: Cell) -> tuple[str, dict[str, Any]]:
    return "get_transcript", {"ref": refs.make(s.fake.add_job())}


def conflict(s: Setting, cell: Cell) -> tuple[str, dict[str, Any]]:
    running = refs.make(s.fake.add_job(status="running"))
    return "delete_transcription", {"ref": running, "confirm_ref": running}


def engine_disabled(s: Setting, cell: Cell) -> tuple[str, dict[str, Any]]:
    s.fake.enabled = ["faster-whisper"]
    return "transcribe_media", {"engine": "english-only"}


def engine_unavailable(s: Setting, cell: Cell) -> tuple[str, dict[str, Any]]:
    s.fake.unavailable = {"faster-whisper"}
    return "transcribe_media", {}


def too_large(s: Setting, cell: Cell) -> tuple[str, dict[str, Any]]:
    s.fake.max_bytes = 10
    (cell.inputs / "big.mp3").write_bytes(fake_audio(1))
    return "transcribe_media", {"path": str(cell.inputs / "big.mp3")}


def backend_auth(s: Setting, cell: Cell) -> tuple[str, dict[str, Any]]:
    s.fake.api_key = "another-key"
    return "list_transcriptions", {}


def backend_unavailable(s: Setting, cell: Cell) -> tuple[str, dict[str, Any]]:
    s.fake.fail_next.append((PREFIX, 500, None))  # an uncoded 500 on a read: not retried
    return "list_transcriptions", {}


def backend_incompatible(s: Setting, cell: Cell) -> tuple[str, dict[str, Any]]:
    s.fake.fail_next.append((PREFIX, 404, None))  # the route is missing
    return "list_transcriptions", {}


def outcome_unknown(s: Setting, cell: Cell) -> tuple[str, dict[str, Any]]:
    running = refs.make(s.fake.add_job(status="running"))
    s.fake.fail_next.append((PREFIX + "/{job_id}/cancel", 500, None))
    return "cancel_transcription", {"ref": running}


CASES: dict[str, Case] = {case.__name__: case for case in (
    invalid, not_found, not_ready, conflict, engine_disabled, engine_unavailable, too_large,
    backend_auth, backend_unavailable, backend_incompatible, outcome_unknown,
)}  # fmt: skip


def test_the_cases_cover_every_category() -> None:
    assert set(CASES) == {str(c) for c in Category}


@every_transport()
async def test_each_category_is_the_same_code_on_every_path(
    setting: Setting, transport: Transport
) -> None:
    """Eager direct, dynamic direct and dynamic proxied calls give the same error."""
    fake = setting.fake
    key, enabled, max_bytes = fake.api_key, list(fake.enabled), fake.max_bytes
    async with setting.both(transport) as (eager, dynamic):
        for category, case in CASES.items():
            if category == "too_large" and transport == "http":
                continue  # remote uploads don't pass through a tool: check_upload reports them
            errors = []
            for cell, how in ((eager, "call"), (dynamic, "direct"), (dynamic, "call")):
                tool, args = case(setting, cell)
                result = await getattr(cell, how)(tool, args)
                fake.api_key, fake.enabled, fake.max_bytes = key, list(enabled), max_bytes
                fake.unavailable = set()
                assert result.get("isError") is True, (category, how, result)
                errors.append(result["structuredContent"]["error"])
            assert [e["code"] for e in errors] == [category] * 3
            # A case makes a new job for each call, so compare what doesn't name it.
            assert len({tuple(sorted(e["details"])) for e in errors}) == 1, (category, errors)
            assert len({e["message"].split(" ", 1)[0] for e in errors}) == 1, errors


@every_transport()
async def test_an_unknown_tool_fails_without_a_code(setting: Setting, transport: Transport) -> None:
    async with setting.both(transport) as (eager, dynamic):
        results = [
            await eager.direct("no_such_tool", {}),
            await dynamic.direct("no_such_tool", {}),
            await dynamic.call("no_such_tool", {}),
        ]
        upload = await eager.direct("check_upload", {"upload_id": "x"})
    for result in results:
        assert result.get("isError") is True, result
        assert "structuredContent" not in result, result
        assert "Unknown tool: 'no_such_tool'" in result["content"][0]["text"]
    if transport == "http":  # it exists: the id is the problem
        assert upload["structuredContent"]["error"]["code"] == "not_found"
    else:
        assert upload.get("isError") is True and "structuredContent" not in upload
        assert "Unknown tool: 'check_upload'" in upload["content"][0]["text"]


@every_transport()
async def test_invalid_arguments_fail_without_a_code(
    setting: Setting, transport: Transport
) -> None:
    """Arguments that break the `inputSchema` never reach the tool, on every call path
    (`docs/tool-contracts.md`, "Failures with no code")."""
    arguments = {"limit": 201}  # the page's example; past LIST_MAX
    async with setting.both(transport) as (eager, dynamic):
        results = [
            await eager.direct("list_transcriptions", arguments),
            await dynamic.direct("list_transcriptions", arguments),
            await dynamic.call("list_transcriptions", arguments),
        ]
    for result in results:
        assert result.get("isError") is True, result
        assert "structuredContent" not in result, result
        text = result["content"][0]["text"]
        # The argument's refusal, not another failure with no code, such as an unknown tool.
        assert "limit" in text and "Unknown tool" not in text, text
