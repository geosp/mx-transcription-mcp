# Tools

mx-transcription-mcp exposes eleven tools. Nine are always registered; `check_upload` exists only
over HTTP; `delete_transcription` and `configure_engines` exist only when the operator turns them
on. Every tool needs a token scope over HTTP. Over stdio the local user is trusted.

| Tool | Scope | Read-only | Destructive | Idempotent | Transport |
|---|---|---|---|---|---|
| `describe_backend` | read | yes | | yes | both |
| `transcribe_media` | write | | no | yes | both |
| `transcribe_url` | write | | no | yes | both |
| `get_work_status` | read | yes | | | both |
| `list_transcriptions` | read | yes | | yes | both |
| `get_transcript` | read | yes | | yes | both |
| `get_artifact` | read | stdio: no (writes a file); HTTP: yes | no | | both |
| `check_upload` | read | yes | | yes | HTTP only |
| `cancel_transcription` | write | | yes | yes | both |
| `delete_transcription` | delete | | yes | no | `MX_TRANSCRIPTION_MCP_ENABLE_DELETE_TOOLS=true` |
| `configure_engines` | admin | | yes | yes | `MX_TRANSCRIPTION_MCP_ENABLE_ADMIN_TOOLS=true` |

Every tool but `transcribe_url` declares `openWorldHint: false`: it reaches one configured
backend, never the open web. `transcribe_url` declares `true`: it hands a link to the backend,
which fetches it from wherever it points.

## How clients find the tools

The server uses mcp-service-kit's default dynamic discovery. A client first sees three tools:
`search_tools`, `call_tool` and `get_instructions`. It searches by task ("transcribe audio file",
"transcribe a video link", "read transcript", "download subtitles") and calls the tool it finds
through `call_tool`. The initialize reply carries short guidance; `get_instructions` returns the
full workflow and file rules. Scopes apply to `call_tool` too: a token without `write` can
neither find nor call `transcribe_media`
(`tests/test_http.py::test_scopes_hold_through_dynamic_call_tool`).

`MCP_TOOL_DISCOVERY=eager` advertises the full list instead, for clients that need it.

## Shared conventions

**Refs.** A transcription is named `transcription:<job id>`, where the job id is mx-transcription's
32-character lowercase hex id. Refs are parsed strictly: anything else is `[invalid]`. They stay
valid across sessions and server restarts because they are the backend's own ids. Workflow ids are
never exposed or accepted.

**Replies.** Each reply has a short `message` for the user and a `next_action` for the agent, beside
the structured fields. The message ends with the next action. Every tool advertises the shape of
its structured fields as an `outputSchema`; [tool-contracts.md](tool-contracts.md) documents them
for programs.

**Waiting.** `wait_s` (0 to 60) follows the job's SSE stream, falls back to polling every 2 s if the
stream fails, and returns within about `wait_s` + 1 s. A wait that runs out is not an error:
`waited_out: true`, with the current status and a next action to wait again. Progress is reported
as MCP progress notifications while waiting.

**Shared visibility.** Everyone using this server shares the one backend key, so every client sees,
and with `write` can cancel, every transcription. The backend has no per-user isolation either.

**Errors.** A refused or failed call is an MCP tool error whose text starts with a category, then
the reason and a next action:

```
[invalid] engine 'faster-whisper' does not support language 'xx'; describe_backend lists its languages
Next action: Fix the request and call again; nothing was changed.
```

| Category | Meaning | Next action |
|---|---|---|
| `invalid` | The request can't work: bad ref, unsupported language or option, path outside the roots, not media | Fix the request; nothing was changed |
| `not_found` | No such transcription (deleted, or a wrong ref) | Check with `list_transcriptions` |
| `not_ready` | The transcript or file isn't there yet, or the job failed or was cancelled | Wait with `get_work_status(ref, wait_s=60)` |
| `conflict` | The job is in the wrong state (cancel after finishing, delete while running) | Read the message |
| `engine_disabled` | The engine is installed but disabled | Pick an enabled engine |
| `engine_unavailable` | The engine isn't answering; nothing was stored | Try later |
| `too_large` | Past the backend's upload limit | Use a smaller file |
| `backend_auth` | The backend refused this server's key | The operator fixes the key |
| `backend_unavailable` | The backend can't be reached or isn't ready; nothing was changed | Try later |
| `backend_incompatible` | A reply doesn't match the pinned contract, or a route is missing | The operator runs a compatible backend |
| `outcome_unknown` | A write got no answer; it may or may not have happened | Check before trying again; `transcribe_media` is safe to call again |

The error result's structured content carries the same category as `error.code`, which is what a
program should read ([tool-contracts.md](tool-contracts.md#errors)).

Backend error codes with a more specific next action: `unsupported_capability`,
`unsupported_media`, `job_terminal`, `job_active`, `idempotency_conflict`, `config_conflict`,
`forbidden`. Backend details are scrubbed of URLs and host:port pairs and cut to 500 characters.

A **job failure** is not a tool error: `get_work_status` returns `status: failed` with the
backend's `error.code` and a next action for each code. `media_invalid` and `media_too_long` say to
fix the file; `media_unavailable` and `media_too_large` are a link the backend couldn't fetch or
that came in too big; `engine_unavailable`, `engine_timeout`, `engine_invalid_response`,
`transcript_invalid`, `workflow_lost` and `internal_error` say how to resubmit with
`transcribe_media(..., resubmit=true)` or `transcribe_url(..., resubmit=true)`, whichever made the
job.

## describe_backend()

Versions, readiness, the default and enabled engines, artifact formats, URL ingestion (its
limits, or `null` when the backend doesn't take links) and upload limits (bytes,
duration, extensions), and for each engine its state, model, health error (scrubbed), and live
capabilities: languages, language detection, word timestamps, segment timestamps, diarization,
translation, progress events, maximum audio length and declared options with their types and
bounds. A `server` block gives this server's transport, file rules, wait cap and transcript limits.
Check it before choosing a language or options.

## transcribe_media(...)

| Argument | Meaning |
|---|---|
| `path` | stdio only: absolute path of an audio or video file inside a configured file root |
| `file_names` | HTTP only: 1 to 10 plain file names the user will upload; returns an upload link |
| `language` | ISO 639-1 code; omit or `auto` to detect |
| `word_timestamps` | Also time each word (the engine must support it) |
| `formats` | From `json`, `txt`, `srt`, `vtt`; default all; `json` is always made |
| `engine` | Engine name; omit for the default |
| `options` | Engine options listed by `describe_backend`, such as `{"beam_size": 5}` |
| `resubmit` | If the same file and settings already failed or were cancelled, submit a new job |
| `wait_s` | 0 to 60 s to wait for the job to finish after submitting |

**Checked before any upload.** The engine must exist, be enabled and be running; the language must
be in its list (or detection supported); word timestamps must be supported; options must be
declared, with the right type and inside their bounds; the file name must have an allowed
extension; the file must be non-empty and under the byte limit. A refusal uploads nothing.

**Idempotent over stdio.** The server hashes the file (SHA-256), then:

1. It looks for an identical job among the newest 200 (`MX_TRANSCRIPTION_MCP_REUSE_SCAN_LIMIT`): same
   source SHA-256, engine, language, word timestamps, formats and options. If it finds one, it
   returns that job without uploading (`reused: true`), unless that job failed or was cancelled
   and `resubmit` is true.
2. Otherwise it streams the file with an `Idempotency-Key` derived from the SHA-256 and the fields
   the backend fingerprints. If the reply is lost (no answer, a 5xx), it sends again with the same
   key, up to three attempts; the backend answers a repeated key with the original job
   (`replayed: true`). After all attempts fail, the error says to call again: the same key applies.
3. `resubmit=true` after a failure uses a key chained to the failed job, so calling it again
   still converges on one new job.

**Over HTTP** the call creates an upload link bound to the request and the file names (see
[Files over HTTP](#files-over-http)); `check_upload` gives the refs.

Replies carry the ref, status, stage, progress, source (name, size, SHA-256, duration, whether it
has video), `reused`, `replayed`, `uploads` (how many times the bytes were sent) and `waited_out`.

## transcribe_url(...)

| Argument | Meaning |
|---|---|
| `url` | an http(s) link the backend will download (a video or audio URL); not a local path and not an upload link |
| `language` | ISO 639-1 code; omit or `auto` to detect |
| `word_timestamps` | Also time each word (the engine must support it) |
| `formats` | From `json`, `txt`, `srt`, `vtt`; default all; `json` is always made |
| `engine` | Engine name; omit for the default |
| `options` | Engine options listed by `describe_backend`, such as `{"beam_size": 5}` |
| `resubmit` | If the same link and settings already failed or were cancelled, submit a new job |
| `wait_s` | 0 to 60 s to wait for the job to finish after submitting |

**The backend fetches the link; this server never opens it.** The link must be http(s), carry no
user name or password, be 2048 characters or fewer, and name a public address: the backend
refuses a literal private, loopback, link-local or reserved host. A link it refuses makes no
job. `transcribe_media` refuses a `path` or `file_names` entry that starts with `http://` or
`https://`, naming this tool.

**Checked before anything is sent.** First whether the backend takes links at all, from its
capabilities: one too old to report `url_ingestion` is `backend_incompatible`, one with links
turned off is `conflict` with the backend code `ingestion_disabled`. Then the engine's live
capabilities, exactly as `transcribe_media` checks them.

**Idempotent.** The key comes from the trimmed link plus the fields the backend fingerprints,
through the same key function a file uses, so a repeat returns the same job and never a second
one: `reused: true` when the reuse scan finds an identical job by its `source.url`, `replayed:
true` when the backend recognises the key after a lost reply. `resubmit=true` after a failure or
a cancellation chains onto a new job, as with a file. The scan matches the link exactly as
given; the same video spelled differently is a second job.

While the download is in flight the job's stage is `downloading` and its source's file fields are
null; a complete URL job has the file name the backend's fetcher gave the download. `get_artifact`
and `get_transcript` work on it like any other job.

**A link is visible to every client of this server**, as file names are: everyone shares one
backend account and sees the same transcriptions. Send only links that are safe to share. A link
never appears in this server's logs.

Replies carry the ref, status, stage, progress, source (its `url`, plus name, size, SHA-256,
duration and whether it has video once the download lands), `reused`, `replayed`,
`resubmitted_after` and `waited_out`. Over HTTP the reply is the same: there is no upload step.

## get_work_status(ref, wait_s=0)

The job's status, stage, progress and source (a URL job's names its link, and its file fields are
null until the download lands); for a finished job, a result summary (language and
its source and probability, duration, segment, word and character counts, model, inference time,
feature presence and backend warnings); for a failed one, the error code, message and next action.
A deleted or unknown job is `status: deleted` or `not_found`, not an error.

## list_transcriptions(status=None, limit=20, offset=0)

Newest first, at most 50 per call, with `next_offset` while more remain. Each item has its ref,
status, file name, size, duration and detected language. A URL job's line names its link, cut to
80 characters.

## get_transcript(ref, ...)

A summary plus one bounded piece of a finished transcript.

| Argument | Meaning | Limits |
|---|---|---|
| `mode` | `segments` (timestamped) or `text` (plain) | |
| `limit` | Segments per reply | 1 to 200; 1 to 50 with `include_words`; default 50 |
| `max_chars` | Transcript characters per reply | 200 to 20,000; default 6,000 |
| `start_seconds`, `end_seconds` | Only segments that overlap this range (the backend's rule: `end > start_s` and `start < end_s`) | `end > start` |
| `offset` | Segments to skip within the range | |
| `include_words` | Word timings, in segments mode | |
| `cursor` | `next_cursor` from the previous reply | |

A cursor keeps the first reply's mode, time range and sizes; other arguments are ignored with it.
Cursors are opaque, bound to their transcription, and checked strictly. In text mode the pieces
join to exactly the backend's transcript text (`tests/test_tools.py::test_text_mode_rebuilds_the_exact_transcript`);
a segment longer than the budget is cut at a space and continues in the next piece. In segments
mode the first segment always fits, then the character budget applies (40 characters per word
timing).

## get_artifact(ref, format, save_as=None, overwrite=False)

`format` is `json` (the canonical transcript), `txt`, `srt` or `vtt`, and must be one the job
produced. Files are never returned inline.

- **stdio**: saves into `MX_TRANSCRIPTION_MCP_OUTPUT_DIR` as `<name>-<id8>.<format>`, or `save_as`
  (a relative name inside the output folder). The download is checked against the backend's listed
  size and SHA-256 before it is kept, and is placed without replacing an existing file unless
  `overwrite=true`. Returns the path.
- **HTTP**: returns a short-lived download link (`save_as` and `overwrite` are refused). The link
  streams from the backend and passes `Range` through.

## check_upload(upload_id, wait_s=0) (HTTP only)

What arrived through an upload link and the ref each file started, or why it failed. It waits up
to `wait_s` for files still to come. An upload whose reply from the backend was lost is settled here
from the bytes' SHA-256: if a job with that hash and request exists, its ref is returned
(`settled: true`). Only the client that made the link can read it.

## cancel_transcription(ref, wait_s=0)

Asks the backend to stop a queued or running job, and optionally waits until it has. Cancellation
is best effort on the backend: a job may still finish, which the reply says plainly. A finished job
is `[conflict]` with "nothing to do".

## delete_transcription(ref, confirm_ref)

Off by default. Deletes a finished transcription and all its files, for every client. `confirm_ref`
must repeat the ref exactly, after the user agreed; a running job is `[conflict]`: cancel it first.

## configure_engines(enabled_engines=None, default_engine=None)

Off by default, and needs `MX_TRANSCRIPTION_MCP_BACKEND_ADMIN_KEY`. Replaces the enabled list
and/or the default engine for everyone, and returns the configuration before and after. Unknown
engines are refused before the call. The admin key is sent only on this request.

## Files over stdio

- Inputs: absolute paths inside `MX_TRANSCRIPTION_MCP_FILE_ROOTS` only. `..`, relative paths and
  symlinks that leave a root are refused. With no roots configured, no path is read.
- Uploads stream from disk in 256 KiB reads with the form fields first, as the backend requires;
  the file is never held in memory.
- Outputs: only under `MX_TRANSCRIPTION_MCP_OUTPUT_DIR`, never replacing a file without `overwrite`.

## Files over HTTP

The server never reads a client's path. `transcribe_media(file_names=[...])` returns:

- `upload_url`: a page for the user's browser, and the `PUT <upload_url>/<name>` target;
- `curl`: one ready command per file (`curl -T <name> <upload_url>/`);
- `upload_id`, for `check_upload`.

A link takes only the names it was made for, each once, until it expires
(`MX_TRANSCRIPTION_MCP_UPLOAD_LINK_TTL_S`, 900 s by default). Bytes stream straight into the
backend submission; the server counts them and stops past the backend's limit (413). Each client
may hold 5 open links, the server 20. Link tokens are 32 random bytes, kept only as SHA-256 hashes
in memory, and never logged (the access log is off). Download links work the same way, for
`MX_TRANSCRIPTION_MCP_DOWNLOAD_LINK_TTL_S`.

**Idempotency over HTTP depends on spooling.**

- **Streamed (the default).** The upload's hash is known only once it has streamed through, so the
  Idempotency-Key is derived from the link, the file name and the request. A lost reply is settled
  by `check_upload`, and a used name can't be uploaded again. But a new link and a new upload of
  the same file make a new job.
- **Spooled** (`MX_TRANSCRIPTION_MCP_SPOOL_UPLOADS=true`). The server saves the upload to a private
  temporary file, hashes it, and then handles it like a local file over stdio: an identical recent
  job is returned without sending the file to the backend (`reused: true` in `check_upload`),
  otherwise the key comes from the bytes and the request, so the same file through any link is one
  job. A lost reply is resent from the file; `resubmit=true` on `transcribe_media` carries over to
  the link. If the upload fails before the backend is reached (too large, interrupted, the server's
  disk), the name stays open on the same link. The file is deleted when the request ends.
