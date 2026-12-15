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

It submits a file and a broken one (with `resubmit`, so a job an earlier run left failed is
replaced), waits for both, lists jobs, and reads every piece of the transcript in both modes by
cursor. With `--link <url>` it also hands that link to `transcribe_url`, waits, reads the
transcript, and checks that the same link submitted again returns the same job. Then it gets an SRT artifact, reads the failed job as a successful reply, and triggers a
coded error (a failed job has no transcript: `not_ready`). Last, it submits a third job and
cancels it at once; when the server offers them, it deletes that job and calls
`configure_engines` with the default engine in use at that moment, which changes nothing. A
third job that an earlier run left is reported and left alone. It prints a Markdown record and
exits non-zero if any check fails; a call that gets no answer in `CALL_TIMEOUT_S` fails too.

    # stdio: the client starts the server, which reads the backend URL and keys from the
    # environment (MX_TRANSCRIPTION_MCP_BACKEND_URL, MX_TRANSCRIPTION_MCP_BACKEND_API_KEY and,
    # with MX_TRANSCRIPTION_MCP_ENABLE_ADMIN_TOOLS, MX_TRANSCRIPTION_MCP_BACKEND_ADMIN_KEY)
    uv run python docs/demos/2026-12-12-typed-contract-client/contract_client.py \\
        --transport stdio --mode dynamic --media talk.mp3 --broken-media broken.mp4 \
        --link https://example.org/talk.mp3

    # Streamable HTTP: a running server; the bearer token comes from MXT_MCP_TOKEN
    uv run python docs/demos/2026-12-12-typed-contract-client/contract_client.py \\
        --transport http --url http://127.0.0.1:8331/mcp --mode eager \\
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
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
import jsonschema
from fastmcp import Client
from fastmcp.client.transports import StdioTransport

ROOT = Path(__file__).resolve().parents[3]
DISCOVERY_TOOLS = frozenset({"search_tools", "call_tool", "get_instructions"})
TOOLS = (
    "describe_backend", "transcribe_media", "transcribe_url", "get_work_status",
    "list_transcriptions", "get_transcript", "get_artifact", "cancel_transcription",
)  # fmt: skip
HTTP_TOOLS = (*TOOLS, "check_upload")
# The tools an operator turns on, each with the `describe_backend` flag that says it is on.
OPTIONAL_TOOLS = {"delete_transcription": "delete_tool", "configure_engines": "admin_tool"}
SECRET_VARIABLES = (
    "MX_TRANSCRIPTION_MCP_BACKEND_API_KEY", "MX_TRANSCRIPTION_MCP_BACKEND_ADMIN_KEY",
    "MXT_MCP_TOKEN",
)  # fmt: skip
LINK_TOKEN = re.compile(r"/(uploads|files)/[A-Za-z0-9_-]{20,}")
RUNNING = ("queued", "running")
UPLOADING = ("waiting", "receiving", "partial")
SEGMENTS_PER_PIECE = 2  # the live run's media makes 4 segments: two pieces at least
CHARS_PER_PIECE = 200  # the server's minimum, so a short transcript still takes a few pieces
MAX_PIECES = 1000  # a server that never ends a transcript can't keep the client reading
MAX_WAIT_S = 30.0
# Each call's longest answer: a 30 s wait, or the upload of a short file over stdio, with room.
# A server that takes a call and never answers then ends the run with a FAIL line.
CALL_TIMEOUT_S = 120.0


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
    """Replace secrets, link tokens, the given folders and the home folder with placeholders.

    Each folder is matched as given and as resolved, longest path first, so a folder inside
    another keeps its own label. A folder or home of `/` is left alone.
    """
    labels: dict[str, str] = {}
    for label, folder in folders.items():
        for form in (str(folder), str(folder.resolve())):
            if form != "/":
                labels.setdefault(form, f"<{label}>")
    ordered = sorted(labels.items(), key=lambda item: len(item[0]), reverse=True)
    home = str(Path.home())

    def redact(text: str) -> str:
        text = LINK_TOKEN.sub(r"/\1/<token>", text)
        for secret in secrets:
            text = text.replace(secret, "<secret>")
        for folder, label in ordered:
            text = text.replace(folder, label)
        return text if home == "/" else text.replace(home, "~")

    return redact


def shown(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def counted(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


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
            where = "first hit of search_tools" if self.dynamic else "tools/list"
            self.record.out(f"- {name}: {where}; outputSchema with "
                            f"{len(schema.get('properties', {}))} properties")  # fmt: skip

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


async def poll(
    mcp: ContractClient, tool: str, busy: tuple[str, ...], limit_s: float, **arguments: Any
) -> dict[str, Any]:
    """Call `tool` with `wait_s` until its `status` leaves `busy` or `limit_s` has passed. No
    wait asks for more time than is left, so the limit holds to within one reply."""
    deadline = time.monotonic() + limit_s
    while True:
        wait_s = round(max(0.0, min(MAX_WAIT_S, deadline - time.monotonic())), 1)
        reply = await mcp.call(tool, wait_s=wait_s, **arguments)
        if reply["status"] not in busy or wait_s == 0:
            return reply


async def wait(mcp: ContractClient, ref: str, limit_s: float) -> dict[str, Any]:
    """`get_work_status` until the job leaves queued and running, or `limit_s` has passed."""
    return await poll(mcp, "get_work_status", RUNNING, limit_s, ref=ref)


async def submit_local(
    mcp: ContractClient, paths: list[Path], **settings: Any
) -> list[dict[str, Any]]:
    """Each file's job: its `ref`, and whether it was `reused` or `replayed`."""
    jobs = []
    for path in paths:
        job = await mcp.call("transcribe_media", path=str(path), **settings)
        mcp.record.out(f"- transcribe_media({path.name}): {job['ref']}, {job['status']}, "
                       f"reused {job['reused']}, replayed {job['replayed']}")  # fmt: skip
        jobs.append(job)
    return jobs


async def submit_remote(
    mcp: ContractClient, paths: list[Path], limit_s: float, **settings: Any
) -> list[dict[str, Any]]:
    """Each file's upload result: its `ref`, and whether it was `reused` or `replayed`."""
    names = [path.name for path in paths]
    link = await mcp.call("transcribe_media", file_names=names, **settings)
    mcp.record.out(f"- transcribe_media(file_names): upload {link['upload_id']}, "
                   f"{link['upload_url']}, expires in {link['expires_in_s']} s")  # fmt: skip
    async with httpx.AsyncClient(timeout=300) as http:
        for path in paths:
            # The name is one path segment: escape it, so `#` or `?` in it can't end the path.
            url = f"{link['upload_url']}/{quote(path.name, safe='')}"
            put = await http.put(url, content=path.read_bytes())
            mcp.record.check(put.status_code == 200, f"PUT {path.name}: {put.status_code}")
    status = await poll(mcp, "check_upload", UPLOADING, limit_s, upload_id=link["upload_id"])
    results = status["results"]
    mcp.record.out(f"- check_upload: {status['status']}, {shown(results)}")
    if status["status"] in UPLOADING:
        raise TimeoutError(f"check_upload is still {status['status']} after {limit_s:g} s")
    for name in names:
        mcp.record.check(results[name]["status"] == "done", f"{name} became a job")
    return [results[name] for name in names]


def earlier(job: dict[str, Any]) -> bool:
    """Whether a submission returned a job that already existed rather than making one."""
    return bool(job.get("reused") or job.get("replayed"))


async def pieces(mcp: ContractClient, ref: str, **first: Any) -> AsyncIterator[dict[str, Any]]:
    """Every piece of a transcript: the first asked with `first`, the rest by cursor."""
    piece = await mcp.call("get_transcript", ref=ref, **first)
    for _ in range(MAX_PIECES):
        yield piece
        if not piece.get("next_cursor"):
            return
        piece = await mcp.call("get_transcript", ref=ref, cursor=piece["next_cursor"])
    raise RuntimeError(f"get_transcript gave more than {MAX_PIECES} pieces")


async def read_segments(mcp: ContractClient, ref: str) -> None:
    total, indexes, sizes = 0, [], []
    async for piece in pieces(mcp, ref, mode="segments", limit=SEGMENTS_PER_PIECE):
        total = piece["total_segments"]
        indexes += [segment["index"] for segment in piece["segments"]]
        sizes.append(len(piece["segments"]))
    whole = indexes == list(range(total)) and max(sizes) <= SEGMENTS_PER_PIECE
    short = "" if total > SEGMENTS_PER_PIECE else (
        f" (the media must make more than {SEGMENTS_PER_PIECE} segments to need a cursor)"
    )  # fmt: skip
    mcp.record.check(whole and len(sizes) > 1,
                     f"segments: all {total}, in order, read in {counted(len(sizes), 'piece')} "
                     f"of at most {SEGMENTS_PER_PIECE}{short}")  # fmt: skip


async def read_text(mcp: ContractClient, ref: str) -> None:
    joined, end, count, n, follows = "", 0, None, 0, True
    async for piece in pieces(mcp, ref, mode="text", max_chars=CHARS_PER_PIECE):
        n += 1
        count = piece["summary"].get("character_count")
        joined += piece["text"]
        follows &= piece["chars"] <= CHARS_PER_PIECE and piece["chars"] == len(piece["text"])
        if piece["char_start"] is not None:
            follows &= piece["char_start"] == end
            end = piece["char_end"]
    # All of it: the pieces reach the last one's end, which is the summary's count when the
    # backend gave one, and a text longer than one piece took a cursor.
    whole = len(joined) == end and count in (None, len(joined))
    cursor = n > 1 or len(joined) <= CHARS_PER_PIECE
    told = ", as summary.character_count says" if count is not None else ""
    mcp.record.check(follows and whole and cursor,
                     f"text: all {len(joined)} characters{told}, read in {counted(n, 'piece')} "
                     f"of at most {CHARS_PER_PIECE} with no gap or overlap")  # fmt: skip


async def submit_link(mcp: ContractClient, url: str, limit_s: float) -> None:
    """The link's job: submit it, wait for it, read it, and submit it again as the same request."""
    mcp.record.out(f"- link: {url}")
    job = await mcp.call("transcribe_url", url=url, resubmit=True)
    mcp.record.out(f"- transcribe_url: {job['ref']}, {job['status']}, reused {job['reused']}, "
                   f"replayed {job['replayed']}")  # fmt: skip
    ref = job["ref"]
    done = await wait(mcp, ref, limit_s)
    mcp.record.check(done["status"] == "complete", f"{ref} (from a link) is {done['status']}")
    if done["status"] == "complete":
        await read_segments(mcp, ref)
    again = await mcp.call("transcribe_url", url=url)
    how = "reused" if again["reused"] else "replayed" if again["replayed"] else "a new job"
    mcp.record.check(
        again["ref"] == ref and earlier(again),
        f"transcribe_url with the same link again: the same ref, {how}",
    )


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


async def cancel_delete_configure(
    mcp: ContractClient, args: argparse.Namespace, info: dict[str, Any]
) -> None:
    """A third job, cancelled at once. Then, when the server offers them, that job deleted and
    an engine setting that changes nothing."""
    record = mcp.record
    offered = tuple(tool for tool, flag in OPTIONAL_TOOLS.items() if info["server"][flag])
    for tool in OPTIONAL_TOOLS.keys() - set(offered):
        record.out(f"- {tool}: not offered (`server.{OPTIONAL_TOOLS[tool]}` is false); skipped")
    await mcp.discover(offered)
    # Settings unlike the first job's make a new job; `resubmit` replaces one that an earlier
    # run cancelled and didn't delete.
    settings: dict[str, Any] = {"formats": ["json"], "resubmit": True}
    if args.transport == "http":
        (job,) = await submit_remote(mcp, [args.media], args.wait_limit_s, **settings)
    else:
        (job,) = await submit_local(mcp, [args.media], **settings)
    ref = job["ref"]
    if earlier(job):
        # An earlier run's job, left complete or running when that run was cut short. It may
        # not be this client's to stop or delete, and cancelling it checks nothing of this run.
        record.check(False, f"the cancel step got {ref}, a job an earlier run left; it isn't "
                     "cancelled or deleted here: delete it, then run again")  # fmt: skip
    else:
        await cancel_and_delete(mcp, ref, args, offered)
    if "configure_engines" in offered:
        # Read now, not at the start of the run: an engine changed since then stays changed.
        default = (await mcp.call("describe_backend"))["default_engine"]
        changed = await mcp.call("configure_engines", default_engine=default)  # already so
        before, after = changed["before"], changed["after"]
        record.check(before["default_engine"] == after["default_engine"] == default
                     and before["enabled_engines"] == after["enabled_engines"],
                     f"configure_engines: the default engine stays {default}, and the enabled "
                     f"engines stay {', '.join(after['enabled_engines'])}")  # fmt: skip


async def cancel_and_delete(
    mcp: ContractClient, ref: str, args: argparse.Namespace, offered: tuple[str, ...]
) -> None:
    """Cancel the job this run just made, then delete it when the server offers that."""
    record = mcp.record
    try:
        wait_s = min(MAX_WAIT_S, args.wait_limit_s)
        stopped = await mcp.call("cancel_transcription", ref=ref, wait_s=wait_s)
        late = " (it finished before the cancellation reached it)"
        record.check(stopped["status"] in ("cancelled", "complete"),
                     f"cancel_transcription({ref}): {stopped['status']}"
                     f"{late if stopped['status'] == 'complete' else ''}")  # fmt: skip
    except ToolFailed as error:
        if error.code != "conflict":
            raise
        record.check(True, f"cancel_transcription({ref}): error.code conflict, it had finished")
    if "delete_transcription" in offered:
        deleted = await mcp.call("delete_transcription", ref=ref, confirm_ref=ref)
        record.check(deleted["deleted"] == ref, f"delete_transcription({ref}): deleted")
        gone = await mcp.call("get_work_status", ref=ref)  # a success: the gone branch
        record.check(gone["status"] == "not_found",
                     f"get_work_status of the deleted job: status {gone['status']}")  # fmt: skip


async def lifecycle(mcp: ContractClient, args: argparse.Namespace) -> None:
    http = args.transport == "http"
    record = mcp.record
    record.out("\n## Discovery\n")
    await mcp.discover(HTTP_TOOLS if http else TOOLS)
    mode = "dynamic" if mcp.dynamic else "eager"
    how = "through call_tool" if mcp.dynamic else "directly"
    record.check(mode == args.mode, f"the server is in {mode} mode; tools are called {how}")

    record.out("\n## Submit and wait\n")
    info = await mcp.call("describe_backend")
    record.check(info["server"]["transport"] == args.transport,
                 f"describe_backend: backend {info['version']}, default engine "
                 f"{info['default_engine']}, transport {info['server']['transport']}")  # fmt: skip
    files = [args.media, args.broken_media]
    # `resubmit` replaces a job an earlier run left failed or cancelled, so this run's record
    # shows this run's outcome; a complete job is still reused.
    if http:
        jobs = await submit_remote(mcp, files, args.wait_limit_s, resubmit=True)
    else:
        jobs = await submit_local(mcp, files, resubmit=True)
    ref, broken_ref = (job["ref"] for job in jobs)
    done = await wait(mcp, ref, args.wait_limit_s)
    record.check(done["status"] == "complete", f"{ref} is {done['status']}")
    listed = await mcp.call("list_transcriptions", limit=5)
    record.check(len(listed["items"]) <= 5 and listed["total"] >= 1,
                 f"list_transcriptions: {len(listed['items'])} of {listed['total']}, next "
                 f"offset {listed['next_offset']}")  # fmt: skip

    record.out("\n## Link\n")
    if args.link:
        await submit_link(mcp, args.link, args.wait_limit_s)
    else:
        record.out("- no --link given: the link step is skipped")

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

    record.out("\n## Cancel, delete and configure\n")
    await cancel_delete_configure(mcp, args, info)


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
        folders = {"media": args.media.parent, "broken-media": args.broken_media.parent,
                   "output": output}  # fmt: skip
        record = Record(redactor(secrets, folders))
        if args.transport == "http":
            token = os.environ.get("MXT_MCP_TOKEN") or None
            client: Client[Any] = Client(args.url, auth=token, timeout=CALL_TIMEOUT_S)
        else:
            client = Client(stdio_transport(args, output), timeout=CALL_TIMEOUT_S)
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
        except Exception as error:  # anything else still ends in a FAIL line and the Result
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
    parser.add_argument("--url", help="http: the MCP endpoint, e.g. http://127.0.0.1:8331/mcp")
    parser.add_argument("--media", type=Path, required=True, help="a short audio or video file")
    parser.add_argument("--broken-media", type=Path, required=True,
                        help="a file that starts like media but can't be decoded")  # fmt: skip
    parser.add_argument("--link", help="a public media URL for the backend to download "
                        "(the Link step is skipped without it)")  # fmt: skip
    parser.add_argument("--wait-limit-s", type=float, default=900.0,
                        help="how long to wait for each job or upload")  # fmt: skip
    args = parser.parse_args(argv)
    if args.transport == "http" and not args.url:
        parser.error("--transport http needs --url")
    args.media, args.broken_media = args.media.resolve(), args.broken_media.resolve()
    return args


if __name__ == "__main__":
    sys.exit(asyncio.run(run(parse())))
