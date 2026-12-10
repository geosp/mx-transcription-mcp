"""Drive mx-transcription-mcp against a real mx-transcription stack, over stdio and HTTP.

    MX_TRANSCRIPTION_MCP_BACKEND_URL=http://127.0.0.1:8020 \
    MX_TRANSCRIPTION_MCP_BACKEND_API_KEY=...            # from the stack's deploy/.env, never typed here
    MX_TRANSCRIPTION_MCP_BACKEND_ADMIN_KEY=...          # optional: the no-op configure_engines step
    MXT_DEMO_MEDIA=/path/to/media                       # see docs/demos/README.md for the files
    uv run python docs/demos/real_backend_demo.py > docs/demos/real-backend-run.md

The servers run as subprocesses exactly as a client would start them (the kit's default dynamic
discovery: tools are reached through call_tool). The script prints a Markdown record of each step:
the tool, its arguments, the reply's message and selected fields, and checks. Link tokens are
redacted from the record; keys never enter it. The script creates transcriptions on the backend,
and deletes only the cancelled ones it made itself.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx
from fastmcp import Client
from fastmcp.client.transports import StdioTransport
from fastmcp.exceptions import ToolError

ROOT = Path(__file__).resolve().parents[2]
BACKEND = os.environ["MX_TRANSCRIPTION_MCP_BACKEND_URL"].rstrip("/")
KEY = os.environ["MX_TRANSCRIPTION_MCP_BACKEND_API_KEY"]
ADMIN = os.environ.get("MX_TRANSCRIPTION_MCP_BACKEND_ADMIN_KEY", "")
MEDIA = Path(os.environ["MXT_DEMO_MEDIA"]).resolve()
SECRETS = [KEY, *([ADMIN] if ADMIN else [])]
FAILURES: list[str] = []


def redact(text: str) -> str:
    text = re.sub(r"/(uploads|files)/[A-Za-z0-9_-]{20,}", r"/\1/<token>", text)
    for secret in SECRETS:
        text = text.replace(secret, "<secret>")
    return text.replace(str(MEDIA), "<media>")  # the local folder isn't part of the record


def out(line: str = "") -> None:
    print(redact(line), flush=True)


def check(ok: bool, what: str) -> None:
    out(f"- {'PASS' if ok else 'FAIL'}: {what}")
    if not ok:
        FAILURES.append(what)


def show(value: Any, limit: int = 1800) -> str:
    text = json.dumps(value, indent=1, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + "\n…(cut)"


class Agent:
    """Calls tools the way a client using the kit's dynamic discovery does."""

    def __init__(self, client: Client[Any], label: str) -> None:
        self.client, self.label = client, label

    async def call(self, tool: str, quiet: bool = False, **args: Any) -> dict[str, Any]:
        started = time.monotonic()
        result = await self.client.call_tool("call_tool", {"name": tool, "arguments": args})
        data = result.structured_content or {}
        if not quiet:
            shown = {k: v for k, v in args.items()}
            out(
                f"\n`{self.label}` **{tool}**({show(shown, 400)}) in {time.monotonic() - started:.1f} s"
            )
            out("```")
            out(data.get("message", ""))
            out("```")
        return data

    async def fail(self, tool: str, **args: Any) -> str:
        try:
            await self.client.call_tool("call_tool", {"name": tool, "arguments": args})
        except ToolError as exc:
            text = str(exc)
            out(f"\n`{self.label}` **{tool}**({show(args, 400)}) refused:")
            out("```")
            out(text)
            out("```")
            return text
        FAILURES.append(f"{tool} {args} should have failed")
        return ""

    async def wait(self, ref: str, limit_s: float = 900) -> dict[str, Any]:
        started = time.monotonic()
        while True:
            status = await self.call("get_work_status", quiet=True, ref=ref, wait_s=60)
            if status["status"] not in ("queued", "running"):
                out(f"\n`{self.label}` waited for {ref} with get_work_status(wait_s=60): "
                    f"{status['status']} after {time.monotonic() - started:.0f} s")  # fmt: skip
                return status
            if time.monotonic() - started > limit_s:
                FAILURES.append(f"{ref} did not finish")
                return status


async def listing(job_id: str) -> dict[str, dict[str, Any]]:
    async with httpx.AsyncClient(base_url=BACKEND, headers={"Authorization": f"Bearer {KEY}"}) as h:
        reply = await h.get(f"/api/v1/transcriptions/{job_id}/artifacts")
        reply.raise_for_status()
        return {a["format"]: a for a in reply.json()}


async def transcript_text(job_id: str) -> str:
    async with httpx.AsyncClient(base_url=BACKEND, headers={"Authorization": f"Bearer {KEY}"}) as h:
        reply = await h.get(f"/api/v1/transcriptions/{job_id}/transcript")
        reply.raise_for_status()
        return str(reply.json()["text"])


def server_env(**extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("MCP_")}
    env.update(FASTMCP_SHOW_SERVER_BANNER="false", **extra)
    return env


async def stdio_part(output_dir: Path) -> dict[str, str]:
    out("\n## stdio\n")
    out(f"Server: `mx-transcription-mcp --mode stdio`, file roots = the media folder, "
        f"backend {BACKEND}.")  # fmt: skip
    env = server_env(
        MX_TRANSCRIPTION_MCP_FILE_ROOTS=str(MEDIA),
        MX_TRANSCRIPTION_MCP_OUTPUT_DIR=str(output_dir),
        MX_TRANSCRIPTION_MCP_ENABLE_DELETE_TOOLS="true",
        MX_TRANSCRIPTION_MCP_ENABLE_ADMIN_TOOLS="true" if ADMIN else "false",
    )
    transport = StdioTransport("uv", ["run", "--quiet", "mx-transcription-mcp"], env=env,
                               cwd=str(ROOT))  # fmt: skip
    refs: dict[str, str] = {}
    async with Client(transport) as client:
        listed = {t.name for t in await client.list_tools()}
        out(f"\nAdvertised tools (dynamic discovery): {sorted(listed)}")
        agent = Agent(client, "stdio")

        out("\n### 1. describe_backend\n")
        info = await agent.call("describe_backend")
        fw = next(e for e in info["engines"] if e["name"] == "faster-whisper")
        out("```json\n" + show({k: fw[k] for k in ("name", "state", "model", "model_version",
                                                    "capabilities_source")}) + "\n```")  # fmt: skip
        caps = fw["capabilities"]
        out(f"languages: {len(caps['languages'])}, detection {caps['language_detection']}, "
            f"word timestamps {caps['word_timestamps']}, options {sorted(caps['options'])}")  # fmt: skip
        check(fw["state"] == "running", "the engine is running and its live capabilities are shown")

        out("\n### 2. transcribe_media, language detection, wait, repeat\n")
        path = str(MEDIA / "lighthouse.mp3")
        first = await agent.call("transcribe_media", path=path, wait_s=60)
        ref = first["ref"]
        refs["lighthouse"] = ref
        done = await agent.wait(ref) if first["status"] in ("queued", "running") else first
        result = done.get("result", {})
        out(f"language {result.get('language')} ({result.get('language_source')}, p="
            f"{result.get('language_probability')}), {result.get('segment_count')} segments, "
            f"{result.get('duration_seconds')} s, inference {result.get('inference_seconds')} s")  # fmt: skip
        check(done["status"] == "complete" and result.get("language") == "en",
              "detected English and completed")  # fmt: skip
        again = await agent.call("transcribe_media", path=path)
        check(again["ref"] == ref and again["reused"] and again["uploads"] == 0,
              "the same call returned the same job without uploading again")  # fmt: skip

        out("\n### 3. explicit language with word timestamps\n")
        es = await agent.call("transcribe_media", path=str(MEDIA / "mercado.wav"), language="es",
                              word_timestamps=True, wait_s=60)  # fmt: skip
        refs["mercado"] = es["ref"]
        es_done = await agent.wait(es["ref"]) if es["status"] in ("queued", "running") else es
        check(es_done["status"] == "complete", "the Spanish file completed")
        words = await agent.call("get_transcript", ref=es["ref"], include_words=True, limit=2)
        seg = words["segments"][0]
        out("```json\n" + show(seg, 900) + "\n```")
        check(bool(seg.get("words")) and words["summary"]["language_source"] == "requested",
              "segments carry word timings and the requested language")  # fmt: skip

        out("\n### 4. a video file (MP4)\n")
        video = await agent.call("transcribe_media", path=str(MEDIA / "mercado.mp4"), wait_s=60)
        refs["mp4"] = video["ref"]
        v_done = (
            await agent.wait(video["ref"]) if video["status"] in ("queued", "running") else video
        )
        check(v_done["status"] == "complete" and v_done["source"].get("has_video") is True,
              "the MP4 completed and the backend saw its video stream")  # fmt: skip

        out("\n### 5. get_transcript in bounded pieces, and a time range\n")
        piece = await agent.call("get_transcript", ref=ref, mode="text", max_chars=400)
        pieces, calls = [piece["text"]], 1
        while piece.get("next_cursor"):
            piece = await agent.call("get_transcript", quiet=True, ref=ref,
                                     cursor=piece["next_cursor"])  # fmt: skip
            pieces.append(piece["text"])
            calls += 1
            check(piece["chars"] <= 400, f"piece {calls} holds {piece['chars']} <= 400 characters")
        whole = await transcript_text(ref.split(":", 1)[1])
        check("".join(pieces) == whole,
              f"{calls} text pieces rebuild the backend's transcript text exactly "
              f"({len(whole)} characters)")  # fmt: skip
        seg_page = await agent.call("get_transcript", ref=ref, limit=4)
        check(seg_page["returned"] == 4 and bool(seg_page.get("next_cursor")),
              "segments come 4 at a time with a cursor")  # fmt: skip
        ranged = await agent.call("get_transcript", ref=ref, start_seconds=20, end_seconds=35)
        spans = [(s["start_seconds"], s["end_seconds"]) for s in ranged["segments"]]
        out(f"segments overlapping 20-35 s: {spans}")
        check(bool(spans) and all(e > 20 and s < 35 for s, e in spans),
              "every segment returned overlaps the range")  # fmt: skip

        out("\n### 6. get_artifact SRT and VTT (saved files)\n")
        listed_artifacts = await listing(ref.split(":", 1)[1])
        for fmt in ("srt", "vtt"):
            saved = await agent.call("get_artifact", ref=ref, format=fmt, overwrite=True)
            data = Path(saved["path"]).read_bytes()
            backend = listed_artifacts[fmt]
            check(len(data) == backend["size_bytes"] == saved["size_bytes"]
                  and hashlib.sha256(data).hexdigest() == backend["sha256"] == saved["sha256"],
                  f"{fmt}: the saved file's size and SHA-256 match the backend's listing")  # fmt: skip
        refused = await agent.fail("get_artifact", ref=ref, format="srt")
        check(refused.startswith("[invalid]") and "overwrite" in refused,
              "an existing file is not overwritten without overwrite=true")  # fmt: skip

        out("\n### 7. cancellation\n")
        out("A 43-minute file, cancelled once the engine is transcribing.")
        long = await agent.call("transcribe_media", path=str(MEDIA / "verylong.mp3"))
        for _ in range(240):
            state = await agent.call("get_work_status", quiet=True, ref=long["ref"])
            if state["status"] != "queued" and (
                state.get("stage") != "preparing" and state.get("progress", 0) >= 0.12
            ):
                break
            await asyncio.sleep(0.5)
        out(f"\nbefore cancelling: {state['status']}, {state.get('stage')}, "
            f"{state.get('progress', 0):.0%}")  # fmt: skip
        cancelled = await agent.call("cancel_transcription", ref=long["ref"], wait_s=60)
        check(cancelled["status"] == "cancelled", "the running job was cancelled")
        not_ready = await agent.fail("get_transcript", ref=long["ref"])
        check(not_ready.startswith("[not_ready]"), "a cancelled job has no transcript: not_ready")
        deleted = await agent.call("delete_transcription", ref=long["ref"],
                                   confirm_ref=long["ref"])  # fmt: skip
        check(deleted["deleted"] == long["ref"], "the demo's cancelled job was deleted")
        out("\nA cancel sent right after submitting, while the job is still queued "
            "(mx-transcription#1, fixed in 8c229eb). resubmit=true, so an earlier cancelled job "
            "for the same file isn't returned instead.")  # fmt: skip
        early = await agent.call("transcribe_media", path=str(MEDIA / "long.mp3"), resubmit=True)
        check(not early["reused"], "a new job was submitted")
        raced = await agent.call("cancel_transcription", ref=early["ref"], wait_s=60)
        check(raced["status"] == "cancelled", "a job cancelled while queued ends cancelled")
        await agent.call("delete_transcription", quiet=True, ref=early["ref"],
                         confirm_ref=early["ref"])  # fmt: skip

        out("\n### 8. failures\n")
        media = await agent.fail("transcribe_media", path=str(MEDIA / "notes.mp3"))
        check(media.startswith("[invalid]") and "Next action" in media,
              "a non-media file is refused by the backend as invalid, with a next action")  # fmt: skip
        lang = await agent.fail("transcribe_media", path=path, language="xx")
        check(lang.startswith("[invalid]") and "nothing was changed" in lang,
              "an unsupported language is refused before any upload")  # fmt: skip
        option = await agent.fail("transcribe_media", path=path, options={"beam_size": 99})
        check(option.startswith("[invalid]"), "an out-of-range engine option is refused")
        outside = await agent.fail("transcribe_media", path="/etc/hostname")
        check(outside.startswith("[invalid]"), "a path outside the file roots is refused")

        if ADMIN:
            out("\n### 9. configure_engines (a no-op patch)\n")
            configured = await agent.call("configure_engines", default_engine="faster-whisper")
            check(
                configured["after"] == configured["before"], "the admin key works; nothing changed"
            )

    out("\n### 10. the backend's own replay\n")
    env = server_env(MX_TRANSCRIPTION_MCP_FILE_ROOTS=str(MEDIA),
                     MX_TRANSCRIPTION_MCP_OUTPUT_DIR=str(output_dir),
                     MX_TRANSCRIPTION_MCP_REUSE_SCAN_LIMIT="0")  # fmt: skip
    out(
        "A second stdio server with MX_TRANSCRIPTION_MCP_REUSE_SCAN_LIMIT=0 (no list scan), so "
        "the same call reaches the backend, which answers it from the Idempotency-Key."
    )
    transport = StdioTransport("uv", ["run", "--quiet", "mx-transcription-mcp"], env=env,
                               cwd=str(ROOT))  # fmt: skip
    async with Client(transport) as client:
        agent = Agent(client, "stdio, no scan")
        replay = await agent.call("transcribe_media", path=str(MEDIA / "lighthouse.mp3"))
        check(replay["ref"] == refs["lighthouse"] and replay["replayed"],
              "the backend replayed the original job for the same key")  # fmt: skip
    return refs


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


async def http_part(work: Path) -> None:
    out("\n## Streamable HTTP\n")
    from mx_transcription_mcp.auth import hash_token

    tokens = {"owner": secrets.token_urlsafe(24), "reader": secrets.token_urlsafe(24)}
    SECRETS.extend(tokens.values())
    (work / "tokens.json").write_text(json.dumps([
        {"name": "demo-owner", "sha256": hash_token(tokens["owner"]), "scopes": ["read", "write"]},
        {"name": "demo-reader", "sha256": hash_token(tokens["reader"]), "scopes": ["read"]},
    ]))  # fmt: skip
    port = free_port()
    url = f"http://127.0.0.1:{port}"
    env = server_env(MX_TRANSCRIPTION_MCP_TOKENS_FILE=str(work / "tokens.json"),
                     MX_TRANSCRIPTION_MCP_PUBLIC_BASE_URL=url)  # fmt: skip
    out("Server: `mx-transcription-mcp --mode http --port <free port>` on 127.0.0.1, a token file "
        "with an owner (read, write) and a reader (read).")  # fmt: skip
    log = (work / "http.log").open("w")
    process = subprocess.Popen(
        ["uv", "run", "--quiet", "mx-transcription-mcp", "--mode", "http", "--port", str(port)],
        cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
    )  # fmt: skip
    try:
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.2)
        async with Client(f"{url}/mcp", auth=tokens["owner"]) as client:
            agent = Agent(client, "http")
            out("\n### 1. describe_backend\n")
            info = await agent.call("describe_backend")
            check(info["server"]["transport"] == "http", "the HTTP server describes itself")

            out("\n### 2. an upload link, curl, check_upload (a WebM video)\n")
            link = await agent.call("transcribe_media", file_names=["lighthouse.webm"])
            upload = subprocess.run(
                ["curl", "-sS", "-T", str(MEDIA / "lighthouse.webm"), link["upload_url"] + "/"],
                capture_output=True, text=True, timeout=300,
            )  # fmt: skip
            out(f"curl -T lighthouse.webm <upload_url>/ -> {redact(upload.stdout.strip())}")
            status = await agent.call("check_upload", upload_id=link["upload_id"], wait_s=10)
            ref = status["results"]["lighthouse.webm"]["ref"]
            done = await agent.wait(ref)
            check(done["status"] == "complete" and done["source"].get("has_video") is True,
                  "the WebM uploaded through the link completed")  # fmt: skip
            again = await agent.call("check_upload", upload_id=link["upload_id"])
            check(again["results"]["lighthouse.webm"]["ref"] == ref,
                  "check_upload again returns the same job")  # fmt: skip
            reused = subprocess.run(
                ["curl", "-sS", "-o", "/dev/null", "-w", "%{http_code}", "-T",
                 str(MEDIA / "lighthouse.webm"), link["upload_url"] + "/"],
                capture_output=True, text=True, timeout=300,
            )  # fmt: skip
            check(reused.stdout == "404", "the used link takes no second upload (404)")

            out("\n### 3. get_transcript over HTTP\n")
            ranged = await agent.call("get_transcript", ref=ref, start_seconds=10, end_seconds=20)
            check(bool(ranged["segments"]), "a time-range read over HTTP")

            out("\n### 4. get_artifact SRT and VTT (download links)\n")
            listed_artifacts = await listing(ref.split(":", 1)[1])
            for fmt in ("srt", "vtt"):
                linked = await agent.call("get_artifact", ref=ref, format=fmt)
                body = httpx.get(linked["download_url"], timeout=60).content
                backend = listed_artifacts[fmt]
                check(len(body) == backend["size_bytes"] == linked["size_bytes"]
                      and hashlib.sha256(body).hexdigest() == backend["sha256"] == linked["sha256"],
                      f"{fmt}: the download's size and SHA-256 match the backend's listing")  # fmt: skip
                ranged_get = httpx.get(linked["download_url"], headers={"Range": "bytes=0-15"})
                check(ranged_get.status_code == 206 and ranged_get.content == body[:16],
                      f"{fmt}: a Range request returns 206 and the first 16 bytes")  # fmt: skip

            out("\n### 5. failures over HTTP\n")
            local = await agent.fail("transcribe_media", path=str(MEDIA / "lighthouse.mp3"))
            check(local.startswith("[invalid]") and "remote" in local,
                  "a local path is refused over HTTP")  # fmt: skip
            bad = await agent.call("transcribe_media", file_names=["notes.mp3"])
            put = httpx.put(bad["upload_url"] + "/notes.mp3",
                            content=(MEDIA / "notes.mp3").read_bytes(), timeout=60)  # fmt: skip
            out(f"PUT notes.mp3 -> {put.status_code} {put.text}")
            failed = await agent.call("check_upload", upload_id=bad["upload_id"])
            result = failed["results"]["notes.mp3"]
            check(result.get("code") == "unsupported_media" and "new link" in failed["next_action"],
                  "a non-media upload is reported with its code and a next action")  # fmt: skip
        async with Client(f"{url}/mcp", auth=tokens["reader"]) as client:
            names = {t.name for t in await client.list_tools()}
            refused = await Agent(client, "http reader").fail(
                "transcribe_media", file_names=["a.mp3"]
            )
            check(bool(refused), "a read-only token cannot submit")
            out(f"reader's advertised tools: {sorted(names)}")
    finally:
        process.terminate()
        process.wait(timeout=10)
        log.close()
    server_log = (work / "http.log").read_text()
    check(not any(s in server_log for s in SECRETS) and "/uploads/" not in server_log
          and "/files/" not in server_log,
          "the HTTP server's log holds no key, token or link")  # fmt: skip


async def main() -> int:
    out("# Real-backend run")
    out(f"\nBackend {BACKEND}; media from MXT_DEMO_MEDIA (synthetic speech, see README.md).")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        await stdio_part(work / "out")
        await http_part(work)
    out("\n## Result\n")
    out(f"{len(FAILURES)} failed check(s)." + "".join(f"\n- {f}" for f in FAILURES))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
