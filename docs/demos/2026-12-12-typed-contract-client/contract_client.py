"""Use mx-transcription-mcp from its advertised contract alone: no LLM, and no text parsing.

The client follows the tested recipe of mcp-service-kit v0.4.0 (`docs/CONTRACT.md`, "Calling
tools programmatically") and this server's contract (`docs/tool-contracts.md`):

- It detects the discovery mode from `tools/list` (dynamic mode lists only `search_tools`,
  `call_tool` and `get_instructions`).
- It finds each tool it uses by its exact name: in `tools/list` in eager mode, or as the first
  hit of a `search_tools` query in dynamic mode. It keeps each tool's `outputSchema`.
- It calls a tool directly in eager mode, or through `call_tool` in dynamic mode.
- It reads only `isError` and `structuredContent`. It checks `isError` first, then
  `error.code`, and validates every success against its tool's schema with `jsonschema`.
- On `output_validation_failed` it keeps the rejected reply from `error.details` and doesn't
  retry, because the tool already ran.

It submits a file and a broken one, waits for both, lists jobs, and reads every piece of the
transcript in both modes by cursor. Then it gets an SRT artifact, reads the failed job as a
successful reply, and triggers a coded error (a failed job has no transcript: `not_ready`). It
prints a Markdown record and exits non-zero if any check fails.

    # stdio: the client starts the server, which reads the backend URL and key from the
    # environment (MX_TRANSCRIPTION_MCP_BACKEND_URL, MX_TRANSCRIPTION_MCP_BACKEND_API_KEY)
    uv run python docs/demos/2026-12-12-typed-contract-client/contract_client.py \\
        --transport stdio --mode dynamic --media talk.mp3 --broken-media broken.mp4

    # Streamable HTTP: a running server; the bearer token comes from MXT_MCP_TOKEN
    uv run python docs/demos/2026-12-12-typed-contract-client/contract_client.py \\
        --transport http --url http://127.0.0.1:8090/mcp --mode eager \\
        --media talk.mp3 --broken-media broken.mp4

Secrets come only from the environment. The record replaces them, link tokens, and the media
and output folders with placeholders, as `docs/demos/real_backend_demo.py` does.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import jsonschema
from fastmcp import Client
from fastmcp.client.transports import StdioTransport

ROOT = Path(__file__).resolve().parents[3]
DISCOVERY_TOOLS = frozenset({"search_tools", "call_tool", "get_instructions"})
TOOLS = (
    "describe_backend", "transcribe_media", "get_work_status", "list_transcriptions",
    "get_transcript", "get_artifact",
)  # fmt: skip
HTTP_TOOLS = (*TOOLS, "check_upload")
SECRET_VARIABLES = (
    "MX_TRANSCRIPTION_MCP_BACKEND_API_KEY", "MX_TRANSCRIPTION_MCP_BACKEND_ADMIN_KEY",
    "MXT_MCP_TOKEN",
)  # fmt: skip
RUNNING = ("queued", "running")
UPLOADING = ("waiting", "receiving", "partial")
SEGMENTS_PER_PIECE = 5
CHARS_PER_PIECE = 200  # the server's minimum, so a short transcript still takes a few pieces


class ToolFailed(Exception):
    """An error result. `code` is `structuredContent.error.code`, or None for a framework
    failure that carries no code (an unknown tool, invalid arguments). `rejected` is the reply
    the server refused to send when the code is `output_validation_failed`."""

    def __init__(self, tool: str, code: str | None, details: dict[str, Any]) -> None:
        super().__init__(f"{tool} failed: code={code}")
        self.tool, self.code, self.details = tool, code, details
        self.rejected: Any = details.get("structured_content")


class Record:
    """The run's Markdown record on stdout, redacted, with its checks."""

    def __init__(self, redact: Callable[[str], str]) -> None:
        self.redact = redact
        self.failures: list[str] = []
        self.validated: dict[str, int] = {}

    def out(self, line: str = "") -> None:
        print(self.redact(line), flush=True)

    def check(self, ok: bool, what: str) -> None:
        self.out(f"- {'PASS' if ok else 'FAIL'}: {what}")
        if not ok:
            self.failures.append(what)


def redactor(secrets: list[str], folders: dict[str, Path]) -> Callable[[str], str]:
    """Replace secrets, link tokens, the given folders and the home folder with placeholders."""
    names = [(str(folder.resolve()), f"<{label}>") for label, folder in folders.items()]
    home = str(Path.home())

    def redact(text: str) -> str:
        text = re.sub(r"/(uploads|files)/[A-Za-z0-9_-]{20,}", r"/\1/<token>", text)
        for secret in secrets:
            text = text.replace(secret, "<secret>")
        for folder, label in names:
            text = text.replace(folder, label)
        return text.replace(home, "~")

    return redact


def shown(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


class ContractClient:
    """Finds tools by exact name, calls them as the server's mode serves them, and validates
    every success against the tool's advertised `outputSchema`."""

    def __init__(self, client: Client[Any], record: Record) -> None:
        self.client, self.record = client, record
        self.dynamic = False
        self.schemas: dict[str, dict[str, Any]] = {}

    async def discover(self, names: tuple[str, ...]) -> None:
        listed = {tool.name: tool for tool in await self.client.list_tools()}
        self.dynamic = "search_tools" in listed  # the kit keeps this name free of service tools
        for name in names:
            if self.dynamic:
                search = await self.client.call_tool_mcp("search_tools", {"query": name})
                if search.is_error:
                    raise ToolFailed("search_tools", error_of(search.structured_content), {})
                hits = (search.structured_content or {}).get("result")
                first = hits[0] if isinstance(hits, list) and hits else None
                if not isinstance(first, dict) or first.get("name") != name:
                    raise LookupError(f"search_tools did not return {name!r} first")
                schema = first.get("outputSchema")
            else:
                if name not in listed:
                    raise LookupError(f"tools/list has no tool named {name!r}")
                schema = listed[name].output_schema
            if not isinstance(schema, dict):
                raise LookupError(f"{name} advertises no outputSchema")
            self.schemas[name] = schema

    async def call(self, tool: str, **arguments: Any) -> dict[str, Any]:
        """A validated success's `structuredContent`; raises `ToolFailed` on an error result."""
        if self.dynamic:
            result = await self.client.call_tool_mcp(
                "call_tool", {"name": tool, "arguments": arguments}
            )
        else:
            result = await self.client.call_tool_mcp(tool, arguments)
        structured = result.structured_content
        if result.is_error:  # the flag first: a job failure's success reply has an `error` too
            error = (structured or {}).get("error")
            details = error.get("details") if isinstance(error, dict) else None
            failed = ToolFailed(tool, error_of(structured), details or {})
            if failed.code == "output_validation_failed":
                # The tool already ran: keep what it made (a ref, say) and don't call it again.
                self.record.out(f"- {tool}: the server refused its own reply, kept here, not "
                                f"retried: `{shown(failed.rejected)}`")  # fmt: skip
            raise failed
        jsonschema.validate(structured, self.schemas[tool])
        self.record.validated[tool] = self.record.validated.get(tool, 0) + 1
        reply: dict[str, Any] = structured  # valid against an object schema, so a dict
        return reply


def error_of(structured: dict[str, Any] | None) -> str | None:
    error = (structured or {}).get("error")
    code = error.get("code") if isinstance(error, dict) else None
    return code if isinstance(code, str) else None


async def wait(mcp: ContractClient, ref: str, limit_s: float) -> dict[str, Any]:
    """`get_work_status` with `wait_s` until the job leaves queued and running."""
    deadline = time.monotonic() + limit_s
    status = await mcp.call("get_work_status", ref=ref, wait_s=30)
    while status["status"] in RUNNING and time.monotonic() < deadline:
        status = await mcp.call("get_work_status", ref=ref, wait_s=30)
    return status


async def submit_local(mcp: ContractClient, media: Path, broken: Path) -> tuple[str, str]:
    refs = []
    for path in (media, broken):
        job = await mcp.call("transcribe_media", path=str(path))
        mcp.record.out(f"- transcribe_media({path.name}): {job['ref']}, {job['status']}, "
                       f"reused {job['reused']}, replayed {job['replayed']}")  # fmt: skip
        refs.append(job["ref"])
    return refs[0], refs[1]


async def submit_remote(mcp: ContractClient, media: Path, broken: Path) -> tuple[str, str]:
    link = await mcp.call("transcribe_media", file_names=[media.name, broken.name])
    mcp.record.out(f"- transcribe_media(file_names): upload {link['upload_id']}, "
                   f"{link['upload_url']}, expires in {link['expires_in_s']} s")  # fmt: skip
    async with httpx.AsyncClient(timeout=300) as http:
        for path in (media, broken):
            put = await http.put(f"{link['upload_url']}/{path.name}", content=path.read_bytes())
            mcp.record.check(put.status_code == 200, f"PUT {path.name}: {put.status_code}")
    status = await mcp.call("check_upload", upload_id=link["upload_id"], wait_s=30)
    while status["status"] in UPLOADING:
        status = await mcp.call("check_upload", upload_id=link["upload_id"], wait_s=30)
    results = status["results"]
    mcp.record.out(f"- check_upload: {status['status']}, {shown(results)}")
    for path in (media, broken):
        mcp.record.check(results[path.name]["status"] == "done", f"{path.name} became a job")
    return results[media.name]["ref"], results[broken.name]["ref"]


async def read_segments(mcp: ContractClient, ref: str) -> None:
    piece = await mcp.call("get_transcript", ref=ref, mode="segments", limit=SEGMENTS_PER_PIECE)
    total, indexes, pieces = piece["total_segments"], [], 0
    while True:
        pieces += 1
        indexes += [segment["index"] for segment in piece["segments"]]
        if not piece.get("next_cursor"):
            break
        piece = await mcp.call("get_transcript", ref=ref, cursor=piece["next_cursor"])
    mcp.record.check(indexes == list(range(total)) and pieces > 1,
                     f"segments: {pieces} pieces of at most {SEGMENTS_PER_PIECE} hold all "
                     f"{total} segments in order")  # fmt: skip


async def read_text(mcp: ContractClient, ref: str) -> None:
    piece = await mcp.call("get_transcript", ref=ref, mode="text", max_chars=CHARS_PER_PIECE)
    joined, end, pieces, bounded = "", 0, 0, True
    while True:
        pieces += 1
        joined += piece["text"]
        bounded &= piece["chars"] <= CHARS_PER_PIECE and piece["chars"] == len(piece["text"])
        if piece["char_start"] is not None:
            bounded &= piece["char_start"] == end
            end = piece["char_end"]
        if not piece.get("next_cursor"):
            break
        piece = await mcp.call("get_transcript", ref=ref, cursor=piece["next_cursor"])
    mcp.record.check(bounded and pieces > 1 and len(joined) == end,
                     f"text: {pieces} pieces of at most {CHARS_PER_PIECE} characters follow on "
                     f"from each other and hold all {end} characters")  # fmt: skip


async def artifact(mcp: ContractClient, ref: str, http: bool) -> None:
    if http:
        linked = await mcp.call("get_artifact", ref=ref, format="srt")
        async with httpx.AsyncClient(timeout=120) as client:
            body = (await client.get(linked["download_url"])).content
        where, reply = f"downloaded from {linked['download_url']}", linked
    else:
        saved = await mcp.call("get_artifact", ref=ref, format="srt", overwrite=True)
        body = Path(saved["path"]).read_bytes()  # stdio: the server saved it on this machine
        where, reply = f"saved at {saved['path']}", saved
    mcp.record.check(len(body) == reply["size_bytes"]
                     and hashlib.sha256(body).hexdigest() == reply["sha256"],
                     f"srt {where}: its size and SHA-256 match the reply")  # fmt: skip


async def lifecycle(mcp: ContractClient, args: argparse.Namespace) -> None:
    http = args.transport == "http"
    record = mcp.record
    record.out("\n## Discovery\n")
    await mcp.discover(HTTP_TOOLS if http else TOOLS)
    mode = "dynamic" if mcp.dynamic else "eager"
    how = "through call_tool" if mcp.dynamic else "directly"
    record.check(mode == args.mode, f"the server is in {mode} mode; tools are called {how}")
    for name, schema in mcp.schemas.items():
        where = "first hit of search_tools" if mcp.dynamic else "tools/list"
        record.out(f"- {name}: {where}; outputSchema with {len(schema.get('properties', {}))} "
                   "properties")  # fmt: skip

    record.out("\n## Submit and wait\n")
    info = await mcp.call("describe_backend")
    record.check(info["server"]["transport"] == args.transport,
                 f"describe_backend: backend {info['version']}, default engine "
                 f"{info['default_engine']}, transport {info['server']['transport']}")  # fmt: skip
    submit = submit_remote if http else submit_local
    ref, broken_ref = await submit(mcp, args.media, args.broken_media)
    done = await wait(mcp, ref, args.wait_limit_s)
    record.check(done["status"] == "complete", f"{ref} is {done['status']}")
    listed = await mcp.call("list_transcriptions", limit=5)
    record.check(len(listed["items"]) <= 5 and listed["total"] >= 1,
                 f"list_transcriptions: {len(listed['items'])} of {listed['total']}, next "
                 f"offset {listed['next_offset']}")  # fmt: skip

    record.out("\n## Read every piece by cursor\n")
    await read_segments(mcp, ref)
    await read_text(mcp, ref)

    record.out("\n## Artifact\n")
    await artifact(mcp, ref, http)

    record.out("\n## A failed job is a reply, not an error\n")
    failed = await wait(mcp, broken_ref, args.wait_limit_s)  # returned, so isError was false
    code = (failed.get("error") or {}).get("code")
    record.check(failed["status"] == "failed" and isinstance(code, str),
                 f"get_work_status({broken_ref}): isError false, status {failed['status']}, "
                 f"the job's error.code {code}")  # fmt: skip

    record.out("\n## A coded error\n")
    try:
        await mcp.call("get_transcript", ref=broken_ref)
        record.check(False, "get_transcript of a failed job should have failed")
    except ToolFailed as error:
        record.check(error.code == "not_ready",
                     f"get_transcript({broken_ref}): isError true, error.code {error.code}, "
                     f"details keys {sorted(error.details)}")  # fmt: skip


def stdio_transport(args: argparse.Namespace, output: Path) -> StdioTransport:
    """This server as a stdio subprocess, the way a local client starts it."""
    roots = sorted({str(args.media.parent), str(args.broken_media.parent)})
    env = {k: v for k, v in os.environ.items() if not k.startswith("MCP_")}
    env |= {
        "MCP_TOOL_DISCOVERY": args.mode, "FASTMCP_SHOW_SERVER_BANNER": "false",
        "MX_TRANSCRIPTION_MCP_FILE_ROOTS": ",".join(roots),
        "MX_TRANSCRIPTION_MCP_OUTPUT_DIR": str(output),
    }  # fmt: skip
    return StdioTransport(
        sys.executable, ["-m", "mx_transcription_mcp.server", "--mode", "stdio"],
        env=env, cwd=str(ROOT), keep_alive=False,
    )  # fmt: skip


async def run(args: argparse.Namespace) -> int:
    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp)
        secrets = [v for v in (os.environ.get(n, "") for n in SECRET_VARIABLES) if v]
        record = Record(redactor(secrets, {"media": args.media.parent, "output": output}))
        if args.transport == "http":
            client: Client[Any] = Client(args.url, auth=os.environ.get("MXT_MCP_TOKEN") or None)
        else:
            client = Client(stdio_transport(args, output))
        record.out(f"# Contract client: {args.transport}, {args.mode} mode")
        try:
            async with client:
                server = client.server_info
                if server is not None:
                    record.out(f"\nServer: {server.name} {server.version}.")
                await lifecycle(ContractClient(client, record), args)
        except ToolFailed as error:
            record.check(False, f"{error.tool}: unexpected error result, code {error.code}, "
                         f"details {shown(error.details)}")  # fmt: skip
        except (LookupError, jsonschema.ValidationError) as error:
            record.check(False, f"{type(error).__name__}: {error}")
        validated = sum(record.validated.values())
        record.out("\n## Result\n")
        record.out(f"{validated} replies from {len(record.validated)} tools validated against "
                   f"their outputSchema; {len(record.failures)} failed check(s).")  # fmt: skip
        return 1 if record.failures else 0


def parse(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    parser.add_argument("--transport", choices=("stdio", "http"), required=True)
    parser.add_argument("--mode", choices=("eager", "dynamic"), required=True,
                        help="stdio: the mode the started server uses; http: the mode the "
                        "server at --url must be in")  # fmt: skip
    parser.add_argument("--url", help="http: the MCP endpoint, e.g. http://127.0.0.1:8090/mcp")
    parser.add_argument("--media", type=Path, required=True, help="a short audio or video file")
    parser.add_argument("--broken-media", type=Path, required=True,
                        help="a file that starts like media but can't be decoded")  # fmt: skip
    parser.add_argument("--wait-limit-s", type=float, default=900.0)
    args = parser.parse_args(argv)
    if args.transport == "http" and not args.url:
        parser.error("--transport http needs --url")
    args.media, args.broken_media = args.media.resolve(), args.broken_media.resolve()
    return args


if __name__ == "__main__":
    sys.exit(asyncio.run(run(parse())))
