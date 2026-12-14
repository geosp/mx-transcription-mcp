# Tool contracts

This page is for programs that call mx-transcription-mcp's tools without an LLM reading the
replies, such as mx-knowledge's adapter. It says what such a program can rely on: tool names,
input and output schemas, reply shapes, error codes, links and cursors. People and agents should
read [tools.md](tools.md) instead.

It applies to release `0.2.0` and later `0.2.x` releases. The server is built on
mcp-service-kit `v0.4.0`, and the page follows that kit's
[tool contract](https://github.com/geosp/mcp-service-kit/blob/v0.4.0/docs/CONTRACT.md). The
[reply reference](#reply-reference) at the end is generated from the code
(`scripts/gen_contract_docs.py`), and a test fails when it falls out of date.

## In short

- Find each tool by its exact name, call it the way the server's discovery mode serves it, and
  keep the `outputSchema` it advertises.
- Check `isError` first. Read `structuredContent.error.code` only on an error result.
- A success's `structuredContent` validates against the tool's `outputSchema`. It always holds
  `message` and `next_action`.
- An error from a tool carries a code: its category, or `server_error`. A failure that never
  reached the tool (unknown tool, invalid arguments, a hidden tool) has no code.
- On `output_validation_failed`, don't retry: the tool already ran.
- Never parse a text block. The text is for people and models, and its wording can change in any
  release.
- `serverInfo.version` names the release.

A tested client that does all of this is
[contract_client.py](demos/2026-12-12-typed-contract-client/contract_client.py).
`tests/test_contract_client.py` runs it over stdio and HTTP, in both discovery modes.

## Finding and calling a tool

The server's tools are listed in [tools.md](tools.md). `check_upload` exists only over HTTP.
`delete_transcription` and `configure_engines` exist only when the operator turns them on, and
`describe_backend`'s `server.delete_tool` and `server.admin_tool` say whether they are.

**Discovery mode.** The server ships in dynamic mode: `tools/list` shows only `search_tools`,
`call_tool` and `get_instructions`. With `MCP_TOOL_DISCOVERY=eager`, `tools/list` shows every
tool the caller may use. Tell the modes apart by whether `tools/list` holds `search_tools`; no
service tool may take that name.

**Finding a tool.** In eager mode, take its entry from `tools/list`. In dynamic mode, call
`search_tools` with the tool's exact name: that tool is the first hit, even when the search
returns one result. A tool's search entry equals its eager `tools/list` entry, `outputSchema`
included.

**Calling it.** In eager mode, call the tool by its own name. In dynamic mode, call
`call_tool` with `{"name": <tool>, "arguments": {...}}`. Both paths return the same `content`,
`structuredContent`, `isError` and `_meta`. Read the wire result (`call_tool_mcp` in the FastMCP
client): helpers that parse results differ between the two paths.

**Access.** Over HTTP each tool needs its token scope (`read`, `write`, `delete` or `admin`). A
tool the token can't use is hidden: a search for its name doesn't return it, and `call_tool` and
a direct call refuse it. `--no-auth` serves only the read tools, on loopback. Over stdio the
local user is trusted and every enabled tool is available.

## Reading a success

`isError` is false, and `structuredContent` validates against the tool's `outputSchema`. The
server checks every success against that schema before sending it (the kit's validator), and a
reply that breaks it is sent as an error instead. Validate anyway: it is how a client notices a
server it wasn't built for.

- **Every success** carries `message`, the reply as a person reads it, which equals the text
  block, and `next_action`, the call to make next. Both are prose for an agent: show them, don't
  parse them.
- **Key presence.** A key the [reply reference](#reply-reference) marks required is always
  there. Any other key is absent, never `null`, when it doesn't apply, and the branch clauses
  under a table say which keys each branch requires or forbids. Only a key whose type includes
  `null` can be `null` (`next_offset` on the last page, say).
- **Branches.** `transcribe_media` and `get_artifact` advertise the shape of their transport:
  a job or a saved file over stdio, a link over HTTP. Three replies change shape per call:
  `get_work_status` by `status` (a gone job carries only `ref`, `status`, `waited_out` and
  `checked_at`), `get_transcript` by `mode`, and each file of `check_upload` by its `status`. The
  schema's `if`/`then` clauses require each branch's keys and forbid the others'; the
  [reply reference](#reply-reference) lists them under each table. Use a Draft 2020-12
  validator: `jsonschema.validators.validator_for(schema)` picks it for these schemas.
- **Open schemas.** No schema sets `additionalProperties: false`, so a later release can add an
  optional key without breaking a client that validates against today's schema.
- **Open vocabularies.** `stage`, a job's `error.code` and the readiness values are plain
  strings whose descriptions name the values known today. Accept values you don't know. The
  enumerated sets (job `status`, engine `state`, upload `status` and others) are ones the server
  enforces.
- **Numbers** copied from the backend keep their JSON type: `60` stays an integer, and a schema
  types them as `integer | number`.

## Errors

A failure inside a tool returns an error result whose `structuredContent` is the error
envelope. Its `message` is the text block:

<!-- error result -->
```json
{
  "isError": true,
  "content": [{"type": "text", "text": "[conflict] transcription 8c3052e56a184b7a9b28b13dd55b8c2c is running\nNext action: It is still running: cancel it with cancel_transcription, wait until get_work_status shows it cancelled, then delete it."}],
  "structuredContent": {
    "error": {
      "code": "conflict",
      "message": "[conflict] transcription 8c3052e56a184b7a9b28b13dd55b8c2c is running\nNext action: It is still running: cancel it with cancel_transcription, wait until get_work_status shows it cancelled, then delete it.",
      "details": {
        "next_action": "It is still running: cancel it with cancel_transcription, wait until get_work_status shows it cancelled, then delete it.",
        "backend_code": "job_active"
      }
    }
  }
}
```

- `code` is a category or `server_error`. The [error codes](#error-codes) table lists them, with
  the backend codes each one covers and its default next action.
- `details.next_action` is always there. `details.backend_code` is there when the backend gave a
  code of its own. It is finer than the category, and new backend versions add values.
- `server_error` means an unexpected fault in the server. Its text is `<tool> failed (<error
  class>)` and never holds the exception's message. After `transcribe_media` or
  `cancel_transcription`, check `get_work_status` or `list_transcriptions` before you retry.

**Check `isError` before `error`.** A failed or cancelled transcription is a success: its reply
has `status: failed` (or `cancelled`) and the job's own `error` (`{code, message}`), with
`isError: false`. That code comes from the backend's failure vocabulary (`media_invalid`,
`engine_timeout`, …), and `engine_unavailable` is both a category and a job failure code. Only
`isError` tells the two apart. The [example replies](#example-replies) show a failed job.

**Failures with no code.** These never reach a tool, so their result has a text block and no
`structuredContent`. Branch on the missing code, not the text: the text comes from the
framework, and for an unknown tool it differs between direct and proxied calls.

- arguments that break the tool's `inputSchema` (`list_transcriptions(limit=201)`);
- an unknown tool name, and a tool hidden from the caller (it reads as unknown; a proxied call
  prefixes the text with `Error calling tool 'call_tool':`);
- over HTTP, a missing or wrong bearer token, which is refused with HTTP 401 before any MCP
  result, so it surfaces as a transport error.

### `output_validation_failed`

The kit sends this error when a tool's success breaks the tool's own schema: a server bug, never
a problem with the request. The tool already ran, so whatever it did happened (a submission, for
example). The reply it tried to send is in `details.structured_content`, and there is no
`details.next_action`. Shortened, it looks like this:

<!-- error result -->
```json
{
  "isError": true,
  "content": [{"type": "text", "text": "Tool 'get_transcript' returned structured content that breaks its outputSchema at $: …"}],
  "structuredContent": {
    "error": {
      "code": "output_validation_failed",
      "message": "Tool 'get_transcript' returned structured content that breaks its outputSchema at $: …",
      "details": {"structured_content": {"mode": "text", "text": "hi", "segments": []}}
    }
  }
}
```

Don't call the tool again. Keep the rejected reply, take what you need from it (a `ref`, say),
and report it to the operator. If the reply is lost, `list_transcriptions` and `get_work_status`
show what a submission did. A reply that a reply model refuses before it is sent arrives as
`server_error` instead; the server logs the model and the refused keys.

## Files: uploads, artifacts and links

**stdio.** `transcribe_media(path=...)` reads a file inside the operator's file roots.
`get_artifact` saves the file under the server's output folder and replies with its `path`,
`size_bytes`, `sha256` and `verified: true` (the saved bytes matched). The client runs on the
same machine, so it can read `path`. `save_as` names the file, and an existing file is replaced
only with `overwrite: true`.

**HTTP.** The server never reads a client's path.

1. `transcribe_media(file_names=[...])` returns an `upload_url`, an `upload_id`, one `curl`
   command per file, and when the link expires (`expires_in_s`, `expires_at`). The operator sets
   the lifetime (`MX_TRANSCRIPTION_MCP_UPLOAD_LINK_TTL_S`).
2. Send each file with `PUT <upload_url>/<file name>`, or `curl -T <file> <upload_url>/`. A link
   takes only the names it was made for, each once.
3. Call `check_upload(upload_id, wait_s=...)` until `status` is no longer `waiting`,
   `receiving` or `partial`. Each file's result is `done`, with its `ref`, or `failed`, with its
   `category`, its `detail` and, when the backend gave one, its `code`.

A new link and a new upload of the same file make a new transcription (unless the operator turns
on spooled uploads, which match files by their bytes). Before uploading again after a lost
`check_upload` result, look for the job with `list_transcriptions`.

`get_artifact` over HTTP returns a `download_url` that needs no token and expires
(`expires_in_s`; the operator sets the lifetime with `MX_TRANSCRIPTION_MCP_DOWNLOAD_LINK_TTL_S`).
It serves `Range` requests. Compare the bytes with
`size_bytes` and `sha256`. Links live in the server's memory: a restart ends the open ones, and a
new call makes a new link.

## Links

Here a *link* is a media URL `transcribe_url` hands to the backend, which fetches it; this
server never opens it. Don't confuse these with the upload and download links above, which the
server does make and serve.

- A URL job's `source` carries its `url`. Until the download lands, `filename`, `content_type`,
  `size_bytes` and `sha256` are `null`, the stage is `downloading` and `duration_seconds` and
  `has_video` are `null`; a complete URL job has the file name its fetcher gave the download.
  A file job has no `url` key at all. Read them as the schema says (`string | null`), never as
  "a job always has a file name".
- Calling `transcribe_url` again with the same link and settings returns the same job
  (`reused` or `replayed`), never a second one, as with a file. The reuse scan matches the
  link exactly as given; a different spelling is a different job.
- A URL job fails with the backend codes `media_unavailable` (the link could not be fetched)
  or `media_too_large`; the failure's `details.next_action` is worded for a link and names
  `transcribe_url` for a retry. A backend without URL ingestion, or with it turned off, is
  refused before anything is sent (`backend_incompatible`, or `conflict` with the backend code
  `ingestion_disabled`).
- Everyone using the server sees every transcription, so a link shown by `list_transcriptions`
  or a job reply is visible to every client of it.

## Cursors and bounds

`get_transcript` returns one bounded piece and, while more is left, `next_cursor`. Pass it as
`cursor` for the next piece; it is absent on the last one. Each tool's `inputSchema` gives the
range and default of its size arguments (`limit`, `max_chars`, `wait_s`); [tools.md](tools.md)
lists them too.

- Segments mode: at most `limit` segments per piece. `max_chars` caps the piece as well, with
  word timings counted when `include_words` is set, so a piece can hold fewer than `limit`
  segments before the end. It always holds at least one, even one longer than `max_chars`.
  `offset` and `returned` say where the piece starts and how many came.
- Text mode: at most `max_chars` characters per piece. A piece can stop inside a segment.
  `char_start` and `char_end` place it in the transcript text, so the pieces join to exactly
  that text. An empty piece (a time range with no speech) has those fields and its times
  `null`.
- A cursor keeps the first piece's mode, time range and sizes. Treat it as opaque and pass it
  back unchanged. It isn't signed: another transcription's cursor, or one that doesn't decode,
  is refused as `invalid`, but an edited cursor for the same transcription is read as it says.

`list_transcriptions` pages newest first: `limit` jobs from `offset`, with `next_offset` `null`
on the last page.

`wait_s` waits up to that many seconds. On the tools that follow a job (`get_work_status`,
`cancel_transcription`, and `transcribe_media` over stdio), a wait that runs out is a success
with `waited_out: true`: call again to keep waiting. `check_upload` waits for the upload instead
and has no `waited_out`: its `status` is still `waiting`, `receiving` or `partial` when the wait
runs out. Over HTTP, `transcribe_media` returns its upload link at once.

## Versioning

`serverInfo.version` is the release, and the release is the git tag `v<version>`. While the
version is below 1.0, these rules apply:

- **A patch release (`0.2.x`)** adds or fixes: a new tool, a new optional output key, or a fix.
  A fix may loosen a schema so the server stops refusing a real reply; its release notes name
  the schema.
- **A minor release (`0.3.0`)** may break: a removed or renamed tool or key, a tightened type, a
  new required argument, or a new value in an enumerated set.

When you connect, compare the schemas of the tools you call with the copies you were built
against. A schema that only adds optional keys is compatible. Review any other difference
against the release notes before you accept it, and never adapt to it silently.

## Upgrading

### From the untyped server

The server had no release before `0.2.0`; its untagged builds report `0.1.0`. For a client:

- **Unchanged:** tool names and arguments, every success's keys and text (`message` and
  `next_action` included), the text of the errors a tool reports, links and cursors. Values are
  unchanged too, except in the transcription's result summary: a value of an unexpected type is
  left out, and an engine that isn't a string is replaced by the job's own. An agent sees no
  difference.
- **New:** every tool advertises an `outputSchema`, and an error from a tool carries the error
  envelope beside its text.
- **Changed:** a success that breaks its schema now arrives as an error
  (`output_validation_failed`, or `server_error` when a reply model refuses it) instead of a
  success. An unexpected fault while building a reply used to send the exception's message; it
  is now `server_error` without it.
- **Breaking for clients that validate,** though nothing was removed: a client library that
  checks results against `outputSchema` starts doing so now. A client that read the
  `[category]` prefix of the text should read `error.code` instead.

### From mcp-service-kit 0.3

This is for whoever builds the server, and it was done for `0.2.0`. Kit 0.4.0 validates typed
replies and lists an exactly named tool first in `search_tools`. It requires
`fastmcp>=4.1.3,<4.3`; this server pins `fastmcp>=4.2.6,<4.3`. Neither of the kit's upgrade steps had
anything to do here: the suite passed unchanged in eager mode before any tool had a schema, and
the server has no response cache to flush.

## Fix-forward and rollback

A real reply that breaks its schema shows up as `output_validation_failed` or `server_error` on
a call that should have worked. Report it with the rejected reply. The fix goes forward in a
`0.2.x` patch that loosens the reply model. The server stores nothing, so a redeploy loses
nothing but open links: redeploy the HTTP server when no upload is in flight.

Rollback: until a client depends on `0.2.0`, revert the change. After that, pin the last good
`0.2.x`. No untyped release exists to go back to.

## Example replies

Real replies from the test suite's fake backend, with times, ids and hosts replaced. Long lists
are cut, so some arrays are shorter than a live reply's. A test checks that each one validates
against its tool's schema and reply model.

<details><summary>describe_backend · stdio</summary>

<!-- reply: DescribeBackendReply -->
```json
{
  "api_version": "v1",
  "artifact_formats": ["json", "txt", "srt", "vtt"],
  "default_engine": "faster-whisper",
  "enabled_engines": ["faster-whisper", "english-only"],
  "engines": [
    {
      "capabilities": {
        "language_detection": true,
        "languages": ["de", "en", "es"],
        "max_audio_seconds": null,
        "options": {
          "beam_size": {
            "description": "Beam width.",
            "maximum": 10.0,
            "minimum": 1.0,
            "type": "integer"
          },
          "initial_prompt": {
            "description": "Context text.",
            "max_length": 1000,
            "type": "string"
          },
          "temperature": {
            "description": "Temp.",
            "maximum": 1.0,
            "minimum": 0.0,
            "type": "number"
          },
          "vad_filter": {
            "description": "Skip non-speech.",
            "type": "boolean"
          }
        },
        "progress_events": true,
        "segment_timestamps": true,
        "speaker_diarization": false,
        "translation": false,
        "word_timestamps": true
      },
      "capabilities_source": "engine",
      "default": true,
      "description": "faster-whisper (fake)",
      "enabled": true,
      "health_error": null,
      "model": "base",
      "model_version": "rev-1",
      "name": "faster-whisper",
      "state": "running"
    }
  ],
  "message": "mx-transcription 0.1.0 (API v1, transcript schema 1.0), ready.\nDefault engine faster-whisper; running: english-only, faster-whisper.\nUploads up to 52428800 bytes and 21600 s of media.\nNext action: Call transcribe_media with a file and, if needed, a language the engine supports.",
  "next_action": "Call transcribe_media with a file and, if needed, a language the engine supports.",
  "ready": {
    "checks": {
      "database": "ok",
      "storage": "ok",
      "temporal": "ok"
    },
    "status": "ready"
  },
  "server": {
    "admin_tool": true,
    "delete_tool": true,
    "files": "local paths inside 1 configured root folder(s); artifacts saved under the output folder",
    "max_wait_s": 60,
    "shared_visibility": "every client of this server shares one backend key and sees every transcription",
    "transcript_limits": {
      "default_chars_per_reply": 6000,
      "max_chars_per_reply": 20000,
      "max_segments_per_reply": 200
    },
    "transport": "stdio"
  },
  "transcript_schema_version": "1.0",
  "upload": {
    "extensions": [".wav", ".mp3", ".flac", ".ogg"],
    "max_bytes": 52428800,
    "max_duration_seconds": 21600.0
  },
  "version": "0.1.0"
}
```

</details>

<details><summary>transcribe_media · stdio: a new job</summary>

<!-- reply: TranscribeMediaLocalReply -->
```json
{
  "cancel_requested": false,
  "created_at": "2026-12-12T10:00:00Z",
  "engine": "faster-whisper",
  "formats": ["json", "txt", "srt", "vtt"],
  "language": "es",
  "message": "transcription:00000000000000000000000000000001: a new transcription, queued (queued, 0%).\nNext action: Wait for it with get_work_status(ref='transcription:00000000000000000000000000000001', wait_s=60).",
  "next_action": "Wait for it with get_work_status(ref='transcription:00000000000000000000000000000001', wait_s=60).",
  "progress": 0.0,
  "ref": "transcription:00000000000000000000000000000001",
  "replayed": false,
  "reused": false,
  "source": {
    "duration_seconds": null,
    "filename": "talk.mp3",
    "has_video": null,
    "sha256": "1530fa6130b24a3ae0abc24b13e5a1398377f3fdac3182d303f0330cd119503b",
    "size_bytes": 778
  },
  "stage": "queued",
  "status": "queued",
  "updated_at": "2026-12-12T10:00:00Z",
  "uploads": 1,
  "waited_out": false,
  "word_timestamps": false
}
```

</details>

<details><summary>transcribe_url · stdio and HTTP: a new link job</summary>

<!-- reply: TranscribeUrlReply -->
```json
{
  "cancel_requested": false,
  "created_at": "2026-12-14T10:00:00Z",
  "engine": "faster-whisper",
  "formats": ["json", "txt", "srt", "vtt"],
  "language": "auto",
  "message": "transcription:00000000000000000000000000000001: a new transcription, running (downloading, 20%).\nNext action: Wait for it with get_work_status(ref='transcription:00000000000000000000000000000001', wait_s=60).",
  "next_action": "Wait for it with get_work_status(ref='transcription:00000000000000000000000000000001', wait_s=60).",
  "progress": 0.2,
  "ref": "transcription:00000000000000000000000000000001",
  "replayed": false,
  "reused": false,
  "source": {
    "duration_seconds": null,
    "filename": null,
    "has_video": null,
    "sha256": null,
    "size_bytes": null,
    "url": "https://example.org/talk.mp3"
  },
  "stage": "downloading",
  "status": "running",
  "updated_at": "2026-12-14T10:00:00Z",
  "waited_out": false,
  "word_timestamps": false
}
```

</details>

<details><summary>transcribe_media · HTTP: an upload link</summary>

<!-- reply: TranscribeMediaLinkReply -->
```json
{
  "curl": ["curl -T talk.mp3 https://mxt.example.org/uploads/<token>/"],
  "expires_at": "2026-12-12T10:00:00Z",
  "expires_in_s": 900,
  "file_names": ["talk.mp3"],
  "max_bytes": 52428800,
  "message": "Upload talk.mp3 at https://mxt.example.org/uploads/<token> (a browser page) within 15 min, or with curl:\ncurl -T talk.mp3 https://mxt.example.org/uploads/<token>/\nEngine faster-whisper, language es, formats json, srt.\nNext action: Give the user the link or the curl command; it needs no token, so share it with care. Then call check_upload(upload_id='3f9c2a7b1d4e8f60', wait_s=60).",
  "next_action": "Give the user the link or the curl command; it needs no token, so share it with care. Then call check_upload(upload_id='3f9c2a7b1d4e8f60', wait_s=60).",
  "request": {
    "engine": "faster-whisper",
    "formats": ["json", "srt"],
    "language": "es",
    "options": {},
    "word_timestamps": false
  },
  "upload_id": "3f9c2a7b1d4e8f60",
  "upload_url": "https://mxt.example.org/uploads/<token>"
}
```

</details>

<details><summary>check_upload · HTTP: one file done, one failed</summary>

<!-- reply: CheckUploadReply -->
```json
{
  "message": "Upload 8a1e5c0d97b3f246: partly_failed.\na.mp3: done transcription:00000000000000000000000000000002\nb.wav: failed file is not a supported audio or video format\nNext action: Read the failures; call transcribe_media for a new link for those. Follow each with get_work_status(ref='transcription:00000000000000000000000000000002', wait_s=60).",
  "next_action": "Read the failures; call transcribe_media for a new link for those. Follow each with get_work_status(ref='transcription:00000000000000000000000000000002', wait_s=60).",
  "results": {
    "a.mp3": {
      "job_status": "queued",
      "ref": "transcription:00000000000000000000000000000002",
      "replayed": false,
      "size_bytes": 267,
      "status": "done"
    },
    "b.wav": {
      "category": "invalid",
      "code": "unsupported_media",
      "detail": "file is not a supported audio or video format",
      "status": "failed"
    }
  },
  "status": "partly_failed",
  "upload_id": "8a1e5c0d97b3f246",
  "waiting_for": []
}
```

</details>

<details><summary>get_work_status: a failed job (a success)</summary>

<!-- reply: GetWorkStatusReply -->
```json
{
  "cancel_requested": false,
  "checked_at": "2026-12-12T10:00:00Z",
  "completed_at": "2026-12-12T10:00:00Z",
  "created_at": "2026-12-12T10:00:00Z",
  "engine": "faster-whisper",
  "error": {
    "code": "media_invalid",
    "message": "media_invalid happened"
  },
  "formats": ["json", "txt", "srt", "vtt"],
  "language": "auto",
  "message": "transcription:00000000000000000000000000000011: failed. Error media_invalid: media_invalid happened.\nNext action: The file isn't readable audio or video. Check that it plays, or convert it, then submit the fixed file; resubmitting the same bytes fails the same way.",
  "next_action": "The file isn't readable audio or video. Check that it plays, or convert it, then submit the fixed file; resubmitting the same bytes fails the same way.",
  "progress": 0.0,
  "ref": "transcription:00000000000000000000000000000011",
  "source": {
    "duration_seconds": null,
    "filename": "talk.mp3",
    "has_video": null,
    "sha256": "18d4e30c91891364971da187b832c132194de877fb9011576799d63fccf89e6b",
    "size_bytes": 282
  },
  "stage": "done",
  "status": "failed",
  "updated_at": "2026-12-12T10:00:00Z",
  "waited_out": false,
  "word_timestamps": false
}
```

</details>

<details><summary>get_work_status: a gone job</summary>

<!-- reply: GetWorkStatusReply -->
```json
{
  "checked_at": "2026-12-12T10:00:00Z",
  "message": "transcription:ffffffffffffffffffffffffffffffff: not_found.\nNext action: The backend has no such transcription: it was deleted, or the ref is wrong. list_transcriptions shows the ones it has.",
  "next_action": "The backend has no such transcription: it was deleted, or the ref is wrong. list_transcriptions shows the ones it has.",
  "ref": "transcription:ffffffffffffffffffffffffffffffff",
  "status": "not_found",
  "waited_out": false
}
```

</details>

<details><summary>list_transcriptions: a first page</summary>

<!-- reply: ListTranscriptionsReply -->
```json
{
  "items": [
    {
      "created_at": "2026-12-12T10:00:00Z",
      "engine": "faster-whisper",
      "language": "auto",
      "progress": 0.0,
      "ref": "transcription:00000000000000000000000000000023",
      "source": {
        "duration_seconds": null,
        "filename": "talk.mp3",
        "size_bytes": 282
      },
      "stage": "done",
      "status": "cancelled"
    },
    {
      "created_at": "2026-12-12T10:00:00Z",
      "engine": "faster-whisper",
      "error": {
        "code": "internal_error",
        "message": "internal_error happened"
      },
      "language": "auto",
      "progress": 0.0,
      "ref": "transcription:00000000000000000000000000000021",
      "source": {
        "duration_seconds": null,
        "filename": "talk.mp3",
        "size_bytes": 282
      },
      "stage": "done",
      "status": "failed"
    }
  ],
  "limit": 2,
  "message": "2 of 19 transcription(s).\ntranscription:00000000000000000000000000000023: cancelled (talk.mp3)\ntranscription:00000000000000000000000000000021: failed (talk.mp3)\nNext action: Call list_transcriptions(offset=2) for more.",
  "next_action": "Call list_transcriptions(offset=2) for more.",
  "next_offset": 2,
  "offset": 0,
  "total": 19
}
```

</details>

<details><summary>get_transcript: a middle text piece</summary>

<!-- reply: GetTranscriptReply -->
```json
{
  "char_end": 399,
  "char_start": 199,
  "chars": 200,
  "end_seconds": 49.5,
  "max_chars": 200,
  "message": "transcription:0000000000000000000000000000000d: language en, 60.0 s, 12 segments, 96 words.\n200 characters of text (20.0-49.5 s) are in `text`.\nNext action: For the next piece call get_transcript(ref='transcription:0000000000000000000000000000000d', cursor='eyJqIjoiMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMGQiLCJtIjoidGV4dCIsIm8iOjksImsiOjMsImMiOjIwMH0').",
  "mode": "text",
  "next_action": "For the next piece call get_transcript(ref='transcription:0000000000000000000000000000000d', cursor='eyJqIjoiMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMGQiLCJtIjoidGV4dCIsIm8iOjksImsiOjMsImMiOjIwMH0').",
  "next_cursor": "eyJqIjoiMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMGQiLCJtIjoidGV4dCIsIm8iOjksImsiOjMsImMiOjIwMH0",
  "start_seconds": 20.0,
  "summary": {
    "character_count": 530,
    "duration_seconds": 60.0,
    "engine": "faster-whisper",
    "features": {
      "segment_timestamps": "present",
      "speaker_labels": "unsupported",
      "word_timestamps": "not_requested"
    },
    "inference_seconds": 1.5,
    "language": "en",
    "language_probability": 0.98,
    "language_source": "detected",
    "model": "base",
    "model_version": "rev-1",
    "ref": "transcription:0000000000000000000000000000000d",
    "segment_count": 12,
    "source": {
      "duration_seconds": 60.0,
      "filename": "talk.mp3",
      "has_video": false
    },
    "warning_count": 1,
    "warnings": ["the final segment ends 0.4 s after the audio"],
    "word_count": 96
  },
  "text": " 5 of the recording. This is sentence number 6 of the recording. This is sentence number 7 of the recording. This is sentence number 8 of the recording. This is sentence number 9 of the recording. Thi",
  "total_segments": 12
}
```

</details>

<details><summary>get_artifact · stdio: a saved file</summary>

<!-- reply: GetArtifactSavedReply -->
```json
{
  "content_type": "application/x-subrip; charset=utf-8",
  "format": "srt",
  "message": "Saved srt of transcription:00000000000000000000000000000005 to /srv/transcripts/talk-00000000.srt (930 bytes, SHA-256 verified).\nNext action: Give the user the path.",
  "next_action": "Give the user the path.",
  "path": "/srv/transcripts/talk-00000000.srt",
  "ref": "transcription:00000000000000000000000000000005",
  "sha256": "9e6ab31e2c0ce2892e96621b83726b23ec384eca7ad2cff2d3a6344e2101f759",
  "size_bytes": 930,
  "verified": true
}
```

</details>

<details><summary>get_artifact · HTTP: a download link</summary>

<!-- reply: GetArtifactLinkReply -->
```json
{
  "content_type": "application/x-subrip; charset=utf-8",
  "download_url": "https://mxt.example.org/files/<token>/talk-00000000.srt",
  "expires_at": "2026-12-12T10:00:00Z",
  "expires_in_s": 900,
  "filename": "talk-00000000.srt",
  "format": "srt",
  "message": "Download talk-00000000.srt (930 bytes): https://mxt.example.org/files/<token>/talk-00000000.srt (valid for 15 min).\nNext action: Give the user the link; it needs no token, so share it with care.",
  "next_action": "Give the user the link; it needs no token, so share it with care.",
  "ref": "transcription:00000000000000000000000000000001",
  "sha256": "9e6ab31e2c0ce2892e96621b83726b23ec384eca7ad2cff2d3a6344e2101f759",
  "size_bytes": 930
}
```

</details>

<details><summary>cancel_transcription: cancelled while queued</summary>

<!-- reply: CancelTranscriptionReply -->
```json
{
  "cancel_requested": true,
  "completed_at": "2026-12-12T10:00:00Z",
  "created_at": "2026-12-12T10:00:00Z",
  "engine": "faster-whisper",
  "formats": ["json", "txt", "srt", "vtt"],
  "language": "auto",
  "message": "transcription:00000000000000000000000000000029 is cancelled.\nNext action: The transcription was cancelled. To transcribe it anyway, call transcribe_media again with the same file and settings and resubmit=true; it submits a new job and leaves transcription:00000000000000000000000000000029 as it is.",
  "next_action": "The transcription was cancelled. To transcribe it anyway, call transcribe_media again with the same file and settings and resubmit=true; it submits a new job and leaves transcription:00000000000000000000000000000029 as it is.",
  "progress": 0.0,
  "ref": "transcription:00000000000000000000000000000029",
  "source": {
    "duration_seconds": null,
    "filename": "talk.mp3",
    "has_video": null,
    "sha256": "b72c3bb51e930c7eba1e0e23a6cdd70ac06a4ffa98157d1abf0739121f5d9ef6",
    "size_bytes": 282
  },
  "stage": "done",
  "status": "cancelled",
  "updated_at": "2026-12-12T10:00:00Z",
  "waited_out": false,
  "word_timestamps": false
}
```

</details>

<details><summary>delete_transcription</summary>

<!-- reply: DeleteTranscriptionReply -->
```json
{
  "deleted": "transcription:0000000000000000000000000000002d",
  "message": "Deleted transcription:0000000000000000000000000000002d.\nNext action: Nothing more to do.",
  "next_action": "Nothing more to do."
}
```

</details>

<details><summary>configure_engines</summary>

<!-- reply: ConfigureEnginesReply -->
```json
{
  "after": {
    "default_engine": "faster-whisper",
    "enabled_engines": ["faster-whisper"],
    "states": {
      "english-only": "disabled",
      "faster-whisper": "running"
    }
  },
  "before": {
    "default_engine": "faster-whisper",
    "enabled_engines": ["faster-whisper", "english-only"],
    "states": {
      "english-only": "running",
      "faster-whisper": "running"
    }
  },
  "message": "Enabled: faster-whisper. Default: faster-whisper.\nNext action: Check engine state with describe_backend.",
  "next_action": "Check engine state with describe_backend."
}
```

</details>

<!-- BEGIN GENERATED by scripts/gen_contract_docs.py: edit the models, then run it -->

## Reply reference

### `describe_backend` · stdio and HTTP

`DescribeBackendReply`: The backend's versions, readiness, engines and limits, and this server's settings.

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `message` | string | yes | The reply as a person reads it, ending with 'Next action: …'; the same text as the reply's text block |
| `next_action` | string | yes | What to do next |
| `version` | string | yes | The backend's version |
| `api_version` | string | yes | The backend's API version |
| `transcript_schema_version` | string | yes | The transcript format's version |
| `ready` | object | yes | The backend's readiness |
| `ready.status` | string | yes | The backend's readiness status, or unknown when it couldn't be read |
| `ready.checks` | object of string, by name | yes | Each dependency's state; empty when unknown |
| `default_engine` | string | yes | The engine used when none is named |
| `enabled_engines` | array of string | yes | The engines a submission may name |
| `artifact_formats` | array of string | yes | The formats get_artifact can return |
| `upload` | object | yes | The upload limits |
| `upload.max_bytes` | integer | yes | The largest upload, in bytes |
| `upload.max_duration_seconds` | integer \| number | yes | The longest media, in seconds |
| `upload.extensions` | array of string | yes | The file extensions it accepts |
| `url_ingestion` | object \| null | no | What the backend accepts as a link (null on one that can't take links at all) |
| `url_ingestion.enabled` | boolean | yes | Whether transcribe_url can submit links |
| `url_ingestion.max_bytes` | integer | yes | The largest file the backend will download |
| `url_ingestion.max_duration_seconds` | integer \| number | yes | The longest link media, in seconds |
| `engines` | array of object | yes | Every installed engine |
| `engines[].name` | string | yes | The engine's name, which transcribe_media's engine takes |
| `engines[].state` | `"disabled"` \| `"running"` \| `"unavailable"` | yes | disabled, running or unavailable |
| `engines[].enabled` | boolean | yes | Whether the operator enabled it |
| `engines[].default` | boolean | yes | Whether it is the default engine |
| `engines[].description` | string | yes | What the engine is |
| `engines[].model` | string \| null | yes | Its model, when it reports one |
| `engines[].model_version` | string \| null | yes | The model's version, when it reports one |
| `engines[].health_error` | string \| null | yes | Why its health check fails, when it does |
| `engines[].capabilities_source` | `"engine"` \| `"declared"` | yes | engine (reported by the engine) or declared (configured by the operator) |
| `engines[].capabilities` | object | yes | What it can do |
| `engines[].capabilities.languages` | array of string | yes | The language codes it supports |
| `engines[].capabilities.language_detection` | boolean | yes | Whether it can detect the language |
| `engines[].capabilities.word_timestamps` | boolean | yes | Whether it can time each word |
| `engines[].capabilities.segment_timestamps` | boolean | yes | Whether it times each segment |
| `engines[].capabilities.speaker_diarization` | boolean | yes | Whether it labels speakers |
| `engines[].capabilities.translation` | boolean | yes | Whether it can translate |
| `engines[].capabilities.progress_events` | boolean | yes | Whether it reports progress while it runs |
| `engines[].capabilities.max_audio_seconds` | integer \| number \| null | yes | The longest media it takes, in seconds; null for no own limit |
| `engines[].capabilities.options` | object of object, by name | yes | The options transcribe_media's options may set, by name |
| `engines[].capabilities.options.<name>.type` | `"integer"` \| `"number"` \| `"boolean"` \| `"string"` | yes | integer, number, boolean or string |
| `engines[].capabilities.options.<name>.description` | string | no | What the option does |
| `engines[].capabilities.options.<name>.minimum` | integer \| number | no | The smallest value allowed |
| `engines[].capabilities.options.<name>.maximum` | integer \| number | no | The largest value allowed |
| `engines[].capabilities.options.<name>.max_length` | integer | no | The longest string allowed |
| `server` | object | yes | This server's settings |
| `server.transport` | `"stdio"` \| `"http"` | yes | stdio (local) or http (remote) |
| `server.files` | string | yes | How files reach the backend and come back |
| `server.max_wait_s` | integer | yes | The longest wait_s any tool takes |
| `server.transcript_limits` | object | yes | The bounds of a transcript piece |
| `server.transcript_limits.max_segments_per_reply` | integer | yes | The most segments in one reply |
| `server.transcript_limits.default_chars_per_reply` | integer | yes | Characters per reply unless asked |
| `server.transcript_limits.max_chars_per_reply` | integer | yes | The most characters in one reply |
| `server.delete_tool` | boolean | yes | Whether delete_transcription is offered |
| `server.admin_tool` | boolean | yes | Whether configure_engines is offered |
| `server.shared_visibility` | string | yes | Who sees which transcriptions |

### `transcribe_media` · stdio

`TranscribeMediaLocalReply`: The transcription a local file started, or the identical one it already has.

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `message` | string | yes | The reply as a person reads it, ending with 'Next action: …'; the same text as the reply's text block |
| `next_action` | string | yes | What to do next |
| `ref` | string | yes | the transcription's ref, transcription:&lt;id&gt;, which the other tools take |
| `status` | `"queued"` \| `"running"` \| `"complete"` \| `"failed"` \| `"cancelled"` | yes | queued, running, complete, failed or cancelled |
| `stage` | string | yes | The step it is at; the backend documents queued, downloading, preparing, transcribing, finalizing and done |
| `progress` | integer \| number | yes | The share done, 0-1 |
| `engine` | string | yes | The engine it runs on |
| `language` | string | yes | The requested language code, or auto to detect it |
| `created_at` | string | yes | When it was submitted, an ISO 8601 time in UTC |
| `error` | object | no | Why it failed, when it did |
| `error.code` | string | yes | The backend's failure code: media_invalid, media_too_long, media_unavailable, media_too_large, engine_rejected, engine_unavailable, engine_timeout, engine_invalid_response, transcript_invalid, workflow_lost or internal_error (open: a newer backend may add codes) |
| `error.message` | string | yes | The backend's explanation |
| `source` | object | yes | The job's source: an uploaded file, or a link |
| `source.filename` | string \| null | yes | The file's name as uploaded; null for a link whose download hasn't landed |
| `source.size_bytes` | integer \| null | yes | Its size in bytes; null for a link whose download hasn't landed |
| `source.duration_seconds` | integer \| number \| null | yes | The media's length in seconds; null until the backend has measured it |
| `source.url` | string | no | The link the job was made from; absent for an uploaded file |
| `source.sha256` | string \| null | yes | SHA-256 of the file's bytes; null for a link whose download hasn't landed |
| `source.has_video` | boolean \| null | yes | Whether the file has video; null until known |
| `word_timestamps` | boolean | yes | Whether each word is timed |
| `formats` | array of string | yes | The artifact formats it produces |
| `options` | object | no | The engine options it was given |
| `progress_detail` | object | no | Seconds of media done and in all, when the backend reports them |
| `progress_detail.processed_seconds` | integer \| number | no | Seconds of media done |
| `progress_detail.total_seconds` | integer \| number | no | Seconds of media in all |
| `cancel_requested` | boolean | yes | Whether a cancellation was asked for |
| `updated_at` | string | yes | When it last changed, an ISO 8601 time in UTC |
| `completed_at` | string | no | When it reached a final status, an ISO 8601 time in UTC |
| `result` | object | no | The transcript's summary, once complete (a backend may omit it) |
| `result.language` | string | no | The transcript's language code |
| `result.language_source` | string | no | How the language was chosen, e.g. requested or detected |
| `result.language_probability` | integer \| number | no | The detector's confidence, 0-1, when it detected the language |
| `result.duration_seconds` | integer \| number | no | The audio's length in seconds |
| `result.segment_count` | integer | no | Segments in the transcript |
| `result.word_count` | integer | no | Words in the transcript |
| `result.character_count` | integer | no | Characters in the transcript |
| `result.model` | string | no | The engine's model |
| `result.model_version` | string | no | The model's version |
| `result.inference_seconds` | integer \| number | no | Seconds the engine spent transcribing |
| `result.warnings` | array of string | no | The backend's first 5 warnings, when it gave any |
| `result.features` | object | no | What the transcript holds, as the backend reports it, e.g. {"word_timestamps": "present"} |
| `result.engine` | string | yes | The engine that transcribed it |
| `result.warning_count` | integer | yes | How many warnings the backend gave |
| `reused` | boolean | yes | An identical earlier transcription was returned |
| `replayed` | boolean | yes | The backend recognised the request and returned the original |
| `uploads` | integer | yes | How many times the file was sent |
| `waited_out` | boolean | yes | wait_s ran out before a final status |
| `resubmitted_after` | string | no | The failed or cancelled transcription this one replaces |
| `warnings` | array of string | no | What went wrong on the way, e.g. the file changed while uploading |

### `transcribe_media` · HTTP

`TranscribeMediaLinkReply`: An upload link for the user's files; check_upload reports what each one started.

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `message` | string | yes | The reply as a person reads it, ending with 'Next action: …'; the same text as the reply's text block |
| `next_action` | string | yes | What to do next |
| `upload_url` | string | yes | The upload page; it needs no token, so share it with care |
| `upload_id` | string | yes | The id check_upload takes |
| `file_names` | array of string | yes | The files the link accepts |
| `expires_in_s` | integer | yes | Seconds until the link expires |
| `expires_at` | string | yes | When the link expires, an ISO 8601 time in UTC |
| `max_bytes` | integer | yes | The largest file the backend accepts, in bytes |
| `curl` | array of string | yes | A curl command per file, for a shell |
| `request` | object | yes | The settings each file is submitted with |
| `request.engine` | string | yes | The engine |
| `request.language` | string \| null | yes | The language code; null to detect it |
| `request.word_timestamps` | boolean | yes | Whether each word is timed |
| `request.formats` | array of string | yes | The artifact formats |
| `request.options` | object | yes | The engine options |

### `check_upload` · HTTP

`CheckUploadReply`: What arrived through an upload link and what each file started.

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `message` | string | yes | The reply as a person reads it, ending with 'Next action: …'; the same text as the reply's text block |
| `next_action` | string | yes | What to do next |
| `upload_id` | string | yes | The upload's id |
| `status` | `"waiting"` \| `"receiving"` \| `"partial"` \| `"done"` \| `"failed"` \| `"partly_failed"` \| `"expired"` \| `"partly_expired"` | yes | waiting, receiving, partial, done, failed, partly_failed, expired or partly_expired |
| `results` | object of object, by name | yes | Each arrived file's result, by name |
| `results.<name>.status` | `"done"` \| `"failed"` | yes | done or failed |
| `results.<name>.ref` | string | no | Done: the transcription's ref, transcription:&lt;id&gt;, which the other tools take |
| `results.<name>.job_status` | `"queued"` \| `"running"` \| `"complete"` \| `"failed"` \| `"cancelled"` | no | Done: the transcription's status |
| `results.<name>.replayed` | boolean | no | Done: the backend recognised the request and returned the original |
| `results.<name>.reused` | boolean | no | Done: an identical earlier transcription was returned |
| `results.<name>.uploads` | integer | no | Done: how many times the file was sent |
| `results.<name>.resubmitted_after` | string | no | Done: the failed or cancelled transcription this one replaces |
| `results.<name>.settled` | boolean | no | Done: found by its bytes after the upload's outcome was unknown |
| `results.<name>.size_bytes` | integer | no | The bytes received |
| `results.<name>.category` | `"invalid"` \| `"not_found"` \| `"not_ready"` \| `"conflict"` \| `"engine_disabled"` \| `"engine_unavailable"` \| `"too_large"` \| `"backend_auth"` \| `"backend_unavailable"` \| `"backend_incompatible"` \| `"outcome_unknown"` | no | Failed: the failure's category |
| `results.<name>.detail` | string | no | Failed: what went wrong |
| `results.<name>.code` | string | no | Failed: the backend's error code, when it gave one |
| `results.<name>.sha256` | string | no | Failed with outcome_unknown: SHA-256 of the bytes, to settle it later |
| `waiting_for` | array of string | yes | The files not uploaded yet |

Branches, checked against the advertised schema:

- When `results.<name>.status` is `"done"`: requires `ref`, `job_status`; forbids `category`, `detail`, `code`, `sha256`.
- When `results.<name>.status` is `"failed"`: requires `category`, `detail`; forbids `ref`, `job_status`, `replayed`, `reused`, `uploads`, `resubmitted_after`, `settled`.

### `transcribe_url` · stdio and HTTP

`TranscribeUrlReply`: The transcription a link started, or the identical one it already has.

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `message` | string | yes | The reply as a person reads it, ending with 'Next action: …'; the same text as the reply's text block |
| `next_action` | string | yes | What to do next |
| `ref` | string | yes | the transcription's ref, transcription:&lt;id&gt;, which the other tools take |
| `status` | `"queued"` \| `"running"` \| `"complete"` \| `"failed"` \| `"cancelled"` | yes | queued, running, complete, failed or cancelled |
| `stage` | string | yes | The step it is at; the backend documents queued, downloading, preparing, transcribing, finalizing and done |
| `progress` | integer \| number | yes | The share done, 0-1 |
| `engine` | string | yes | The engine it runs on |
| `language` | string | yes | The requested language code, or auto to detect it |
| `created_at` | string | yes | When it was submitted, an ISO 8601 time in UTC |
| `error` | object | no | Why it failed, when it did |
| `error.code` | string | yes | The backend's failure code: media_invalid, media_too_long, media_unavailable, media_too_large, engine_rejected, engine_unavailable, engine_timeout, engine_invalid_response, transcript_invalid, workflow_lost or internal_error (open: a newer backend may add codes) |
| `error.message` | string | yes | The backend's explanation |
| `source` | object | yes | The job's source: an uploaded file, or a link |
| `source.filename` | string \| null | yes | The file's name as uploaded; null for a link whose download hasn't landed |
| `source.size_bytes` | integer \| null | yes | Its size in bytes; null for a link whose download hasn't landed |
| `source.duration_seconds` | integer \| number \| null | yes | The media's length in seconds; null until the backend has measured it |
| `source.url` | string | no | The link the job was made from; absent for an uploaded file |
| `source.sha256` | string \| null | yes | SHA-256 of the file's bytes; null for a link whose download hasn't landed |
| `source.has_video` | boolean \| null | yes | Whether the file has video; null until known |
| `word_timestamps` | boolean | yes | Whether each word is timed |
| `formats` | array of string | yes | The artifact formats it produces |
| `options` | object | no | The engine options it was given |
| `progress_detail` | object | no | Seconds of media done and in all, when the backend reports them |
| `progress_detail.processed_seconds` | integer \| number | no | Seconds of media done |
| `progress_detail.total_seconds` | integer \| number | no | Seconds of media in all |
| `cancel_requested` | boolean | yes | Whether a cancellation was asked for |
| `updated_at` | string | yes | When it last changed, an ISO 8601 time in UTC |
| `completed_at` | string | no | When it reached a final status, an ISO 8601 time in UTC |
| `result` | object | no | The transcript's summary, once complete (a backend may omit it) |
| `result.language` | string | no | The transcript's language code |
| `result.language_source` | string | no | How the language was chosen, e.g. requested or detected |
| `result.language_probability` | integer \| number | no | The detector's confidence, 0-1, when it detected the language |
| `result.duration_seconds` | integer \| number | no | The audio's length in seconds |
| `result.segment_count` | integer | no | Segments in the transcript |
| `result.word_count` | integer | no | Words in the transcript |
| `result.character_count` | integer | no | Characters in the transcript |
| `result.model` | string | no | The engine's model |
| `result.model_version` | string | no | The model's version |
| `result.inference_seconds` | integer \| number | no | Seconds the engine spent transcribing |
| `result.warnings` | array of string | no | The backend's first 5 warnings, when it gave any |
| `result.features` | object | no | What the transcript holds, as the backend reports it, e.g. {"word_timestamps": "present"} |
| `result.engine` | string | yes | The engine that transcribed it |
| `result.warning_count` | integer | yes | How many warnings the backend gave |
| `reused` | boolean | yes | An identical earlier link transcription was returned |
| `replayed` | boolean | yes | The backend recognised the request and returned the original |
| `waited_out` | boolean | yes | wait_s ran out before a final status |
| `resubmitted_after` | string | no | The failed or cancelled transcription this one replaces |

### `get_work_status` · stdio and HTTP

`GetWorkStatusReply`: A transcription's state, or that the backend no longer has it. A not_found or deleted reply carries only ref, status, waited_out and checked_at.

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `message` | string | yes | The reply as a person reads it, ending with 'Next action: …'; the same text as the reply's text block |
| `next_action` | string | yes | What to do next |
| `ref` | string | yes | the transcription's ref, transcription:&lt;id&gt;, which the other tools take |
| `status` | `"queued"` \| `"running"` \| `"complete"` \| `"failed"` \| `"cancelled"` \| `"not_found"` \| `"deleted"` | yes | queued, running, complete, failed or cancelled; not_found when the backend has no such transcription, deleted when it was deleted while waiting |
| `waited_out` | boolean | yes | wait_s ran out before a final status |
| `checked_at` | string | yes | When the state was read, an ISO 8601 time in UTC |
| `stage` | string | no | The step it is at; the backend documents queued, downloading, preparing, transcribing, finalizing and done |
| `progress` | integer \| number | no | The share done, 0-1 |
| `engine` | string | no | The engine it runs on |
| `language` | string | no | The requested language code, or auto to detect it |
| `created_at` | string | no | When it was submitted, an ISO 8601 time in UTC |
| `error` | object | no | Why it failed, when it did |
| `error.code` | string | yes | The backend's failure code: media_invalid, media_too_long, media_unavailable, media_too_large, engine_rejected, engine_unavailable, engine_timeout, engine_invalid_response, transcript_invalid, workflow_lost or internal_error (open: a newer backend may add codes) |
| `error.message` | string | yes | The backend's explanation |
| `source` | object | no | The job's source: an uploaded file, or a link |
| `source.filename` | string \| null | yes | The file's name as uploaded; null for a link whose download hasn't landed |
| `source.size_bytes` | integer \| null | yes | Its size in bytes; null for a link whose download hasn't landed |
| `source.duration_seconds` | integer \| number \| null | yes | The media's length in seconds; null until the backend has measured it |
| `source.url` | string | no | The link the job was made from; absent for an uploaded file |
| `source.sha256` | string \| null | yes | SHA-256 of the file's bytes; null for a link whose download hasn't landed |
| `source.has_video` | boolean \| null | yes | Whether the file has video; null until known |
| `word_timestamps` | boolean | no | Whether each word is timed |
| `formats` | array of string | no | The artifact formats it produces |
| `options` | object | no | The engine options it was given |
| `progress_detail` | object | no | Seconds of media done and in all, when the backend reports them |
| `progress_detail.processed_seconds` | integer \| number | no | Seconds of media done |
| `progress_detail.total_seconds` | integer \| number | no | Seconds of media in all |
| `cancel_requested` | boolean | no | Whether a cancellation was asked for |
| `updated_at` | string | no | When it last changed, an ISO 8601 time in UTC |
| `completed_at` | string | no | When it reached a final status, an ISO 8601 time in UTC |
| `result` | object | no | The transcript's summary, once complete (a backend may omit it) |
| `result.language` | string | no | The transcript's language code |
| `result.language_source` | string | no | How the language was chosen, e.g. requested or detected |
| `result.language_probability` | integer \| number | no | The detector's confidence, 0-1, when it detected the language |
| `result.duration_seconds` | integer \| number | no | The audio's length in seconds |
| `result.segment_count` | integer | no | Segments in the transcript |
| `result.word_count` | integer | no | Words in the transcript |
| `result.character_count` | integer | no | Characters in the transcript |
| `result.model` | string | no | The engine's model |
| `result.model_version` | string | no | The model's version |
| `result.inference_seconds` | integer \| number | no | Seconds the engine spent transcribing |
| `result.warnings` | array of string | no | The backend's first 5 warnings, when it gave any |
| `result.features` | object | no | What the transcript holds, as the backend reports it, e.g. {"word_timestamps": "present"} |
| `result.engine` | string | yes | The engine that transcribed it |
| `result.warning_count` | integer | yes | How many warnings the backend gave |

Branches, checked against the advertised schema:

- When `status` is `"queued"`, `"running"`, `"complete"`, `"failed"` or `"cancelled"`: requires `stage`, `progress`, `engine`, `language`, `created_at`, `source`, `word_timestamps`, `formats`, `cancel_requested`, `updated_at`.
- When `status` is `"not_found"` or `"deleted"`: forbids `stage`, `progress`, `engine`, `language`, `created_at`, `error`, `source`, `word_timestamps`, `formats`, `options`, `progress_detail`, `cancel_requested`, `updated_at`, `completed_at`, `result`.

### `list_transcriptions` · stdio and HTTP

`ListTranscriptionsReply`: One page of the backend's transcriptions, newest first.

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `message` | string | yes | The reply as a person reads it, ending with 'Next action: …'; the same text as the reply's text block |
| `next_action` | string | yes | What to do next |
| `total` | integer | yes | How many there are in all |
| `offset` | integer | yes | Where this page starts |
| `limit` | integer | yes | The page size |
| `next_offset` | integer \| null | yes | The offset of the next page; null at the end |
| `items` | array of object | yes | The transcriptions on this page |
| `items[].ref` | string | yes | the transcription's ref, transcription:&lt;id&gt;, which the other tools take |
| `items[].status` | `"queued"` \| `"running"` \| `"complete"` \| `"failed"` \| `"cancelled"` | yes | queued, running, complete, failed or cancelled |
| `items[].stage` | string | yes | The step it is at; the backend documents queued, downloading, preparing, transcribing, finalizing and done |
| `items[].progress` | integer \| number | yes | The share done, 0-1 |
| `items[].engine` | string | yes | The engine it runs on |
| `items[].language` | string | yes | The requested language code, or auto to detect it |
| `items[].created_at` | string | yes | When it was submitted, an ISO 8601 time in UTC |
| `items[].error` | object | no | Why it failed, when it did |
| `items[].error.code` | string | yes | The backend's failure code: media_invalid, media_too_long, media_unavailable, media_too_large, engine_rejected, engine_unavailable, engine_timeout, engine_invalid_response, transcript_invalid, workflow_lost or internal_error (open: a newer backend may add codes) |
| `items[].error.message` | string | yes | The backend's explanation |
| `items[].source` | object | yes | The job's source: an uploaded file, or a link |
| `items[].source.filename` | string \| null | yes | The file's name as uploaded; null for a link whose download hasn't landed |
| `items[].source.size_bytes` | integer \| null | yes | Its size in bytes; null for a link whose download hasn't landed |
| `items[].source.duration_seconds` | integer \| number \| null | yes | The media's length in seconds; null until the backend has measured it |
| `items[].source.url` | string | no | The link the job was made from; absent for an uploaded file |
| `items[].detected_language` | string | no | The transcript's language, once it has one |

### `get_transcript` · stdio and HTTP

`GetTranscriptReply`: A summary plus one bounded piece of the transcript, and a cursor while more is left. Mode segments carries offset, returned and segments; mode text carries text, char_start, char_end, start_seconds and end_seconds.

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `message` | string | yes | The reply as a person reads it, ending with 'Next action: …'; the same text as the reply's text block |
| `next_action` | string | yes | What to do next |
| `summary` | object | yes | The transcription's summary |
| `summary.language` | string | no | The transcript's language code |
| `summary.language_source` | string | no | How the language was chosen, e.g. requested or detected |
| `summary.language_probability` | integer \| number | no | The detector's confidence, 0-1, when it detected the language |
| `summary.duration_seconds` | integer \| number | no | The audio's length in seconds |
| `summary.segment_count` | integer | no | Segments in the transcript |
| `summary.word_count` | integer | no | Words in the transcript |
| `summary.character_count` | integer | no | Characters in the transcript |
| `summary.model` | string | no | The engine's model |
| `summary.model_version` | string | no | The model's version |
| `summary.inference_seconds` | integer \| number | no | Seconds the engine spent transcribing |
| `summary.warnings` | array of string | no | The backend's first 5 warnings, when it gave any |
| `summary.features` | object | no | What the transcript holds, as the backend reports it, e.g. {"word_timestamps": "present"} |
| `summary.ref` | string | yes | the transcription's ref, transcription:&lt;id&gt;, which the other tools take |
| `summary.source` | object | yes | The transcribed file |
| `summary.source.filename` | string \| null | yes | The file's name as uploaded or downloaded; null if the backend gave none |
| `summary.source.duration_seconds` | integer \| number \| null | yes | The media's length; null if unknown |
| `summary.source.has_video` | boolean \| null | yes | Whether the file has video; null if unknown |
| `summary.source.url` | string | no | The link the transcription was made from; absent for an uploaded file |
| `summary.engine` | string | no | The engine that transcribed it |
| `summary.warning_count` | integer | no | How many warnings the backend gave |
| `mode` | `"segments"` \| `"text"` | yes | segments or text, as asked |
| `total_segments` | integer | yes | Segments in the transcript, or in the time range |
| `chars` | integer | yes | Characters of transcript in this piece |
| `max_chars` | integer | yes | The piece's character budget |
| `time_range` | object | no | The time range, when one was asked |
| `time_range.start_seconds` | integer \| number \| null | yes | Its start; null for the beginning |
| `time_range.end_seconds` | integer \| number \| null | yes | Its end; null for the end |
| `next_cursor` | string | no | Pass it as cursor for the next piece; absent at the end |
| `offset` | integer | no | Segments mode: the first segment's position |
| `returned` | integer | no | Segments mode: how many segments came |
| `segments` | array of object | no | Segments mode: the segments |
| `segments[].index` | integer | yes | Its position in the transcript, from 0 |
| `segments[].start_seconds` | integer \| number | yes | Where it starts |
| `segments[].end_seconds` | integer \| number | yes | Where it ends |
| `segments[].text` | string | yes | What was said |
| `segments[].speaker` | string | no | The speaker's label, when the engine set one |
| `segments[].words` | array of object | no | Its words, when include_words is set |
| `segments[].words[].text` | string | yes | The word |
| `segments[].words[].start_seconds` | integer \| number | yes | Where it starts |
| `segments[].words[].end_seconds` | integer \| number | yes | Where it ends |
| `segments[].words[].probability` | integer \| number | no | The engine's confidence, 0-1 |
| `text` | string | no | Text mode: the piece's text |
| `char_start` | integer \| null | no | Text mode: the piece's first character in the transcript text; null for an empty piece |
| `char_end` | integer \| null | no | Text mode: where the piece ends in the transcript text; null for an empty piece |
| `start_seconds` | integer \| number \| null | no | Text mode: where the piece starts; null for an empty piece |
| `end_seconds` | integer \| number \| null | no | Text mode: where the piece ends; null for an empty piece |

Branches, checked against the advertised schema:

- When `mode` is `"segments"`: requires `offset`, `returned`, `segments`; forbids `text`, `char_start`, `char_end`, `start_seconds`, `end_seconds`.
- When `mode` is `"text"`: requires `text`, `char_start`, `char_end`, `start_seconds`, `end_seconds`; forbids `offset`, `returned`, `segments`.

### `get_artifact` · stdio

`GetArtifactSavedReply`: A transcript file saved in the output folder.

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `message` | string | yes | The reply as a person reads it, ending with 'Next action: …'; the same text as the reply's text block |
| `next_action` | string | yes | What to do next |
| `ref` | string | yes | the transcription's ref, transcription:&lt;id&gt;, which the other tools take |
| `format` | string | yes | json, txt, srt or vtt |
| `content_type` | string | yes | The file's media type |
| `size_bytes` | integer | yes | Its size in bytes |
| `sha256` | string | yes | SHA-256 of its bytes |
| `path` | string | yes | Where it was saved |
| `verified` | boolean | yes | The saved bytes matched the size and SHA-256 |

### `get_artifact` · HTTP

`GetArtifactLinkReply`: A download link for a transcript file.

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `message` | string | yes | The reply as a person reads it, ending with 'Next action: …'; the same text as the reply's text block |
| `next_action` | string | yes | What to do next |
| `ref` | string | yes | the transcription's ref, transcription:&lt;id&gt;, which the other tools take |
| `format` | string | yes | json, txt, srt or vtt |
| `content_type` | string | yes | The file's media type |
| `size_bytes` | integer | yes | Its size in bytes |
| `sha256` | string | yes | SHA-256 of its bytes |
| `download_url` | string | yes | The link; it needs no token, so share it with care |
| `filename` | string | yes | The name the browser saves it under |
| `expires_in_s` | integer | yes | Seconds until the link expires |
| `expires_at` | string | yes | When the link expires, an ISO 8601 time in UTC |

### `cancel_transcription` · stdio and HTTP

`CancelTranscriptionReply`: The transcription after the cancellation was asked for.

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `message` | string | yes | The reply as a person reads it, ending with 'Next action: …'; the same text as the reply's text block |
| `next_action` | string | yes | What to do next |
| `ref` | string | yes | the transcription's ref, transcription:&lt;id&gt;, which the other tools take |
| `status` | `"queued"` \| `"running"` \| `"complete"` \| `"failed"` \| `"cancelled"` | yes | queued, running, complete, failed or cancelled |
| `stage` | string | yes | The step it is at; the backend documents queued, downloading, preparing, transcribing, finalizing and done |
| `progress` | integer \| number | yes | The share done, 0-1 |
| `engine` | string | yes | The engine it runs on |
| `language` | string | yes | The requested language code, or auto to detect it |
| `created_at` | string | yes | When it was submitted, an ISO 8601 time in UTC |
| `error` | object | no | Why it failed, when it did |
| `error.code` | string | yes | The backend's failure code: media_invalid, media_too_long, media_unavailable, media_too_large, engine_rejected, engine_unavailable, engine_timeout, engine_invalid_response, transcript_invalid, workflow_lost or internal_error (open: a newer backend may add codes) |
| `error.message` | string | yes | The backend's explanation |
| `source` | object | yes | The job's source: an uploaded file, or a link |
| `source.filename` | string \| null | yes | The file's name as uploaded; null for a link whose download hasn't landed |
| `source.size_bytes` | integer \| null | yes | Its size in bytes; null for a link whose download hasn't landed |
| `source.duration_seconds` | integer \| number \| null | yes | The media's length in seconds; null until the backend has measured it |
| `source.url` | string | no | The link the job was made from; absent for an uploaded file |
| `source.sha256` | string \| null | yes | SHA-256 of the file's bytes; null for a link whose download hasn't landed |
| `source.has_video` | boolean \| null | yes | Whether the file has video; null until known |
| `word_timestamps` | boolean | yes | Whether each word is timed |
| `formats` | array of string | yes | The artifact formats it produces |
| `options` | object | no | The engine options it was given |
| `progress_detail` | object | no | Seconds of media done and in all, when the backend reports them |
| `progress_detail.processed_seconds` | integer \| number | no | Seconds of media done |
| `progress_detail.total_seconds` | integer \| number | no | Seconds of media in all |
| `cancel_requested` | boolean | yes | Whether a cancellation was asked for |
| `updated_at` | string | yes | When it last changed, an ISO 8601 time in UTC |
| `completed_at` | string | no | When it reached a final status, an ISO 8601 time in UTC |
| `result` | object | no | The transcript's summary, once complete (a backend may omit it) |
| `result.language` | string | no | The transcript's language code |
| `result.language_source` | string | no | How the language was chosen, e.g. requested or detected |
| `result.language_probability` | integer \| number | no | The detector's confidence, 0-1, when it detected the language |
| `result.duration_seconds` | integer \| number | no | The audio's length in seconds |
| `result.segment_count` | integer | no | Segments in the transcript |
| `result.word_count` | integer | no | Words in the transcript |
| `result.character_count` | integer | no | Characters in the transcript |
| `result.model` | string | no | The engine's model |
| `result.model_version` | string | no | The model's version |
| `result.inference_seconds` | integer \| number | no | Seconds the engine spent transcribing |
| `result.warnings` | array of string | no | The backend's first 5 warnings, when it gave any |
| `result.features` | object | no | What the transcript holds, as the backend reports it, e.g. {"word_timestamps": "present"} |
| `result.engine` | string | yes | The engine that transcribed it |
| `result.warning_count` | integer | yes | How many warnings the backend gave |
| `waited_out` | boolean | yes | wait_s ran out before a final status |

### `delete_transcription` · stdio and HTTP

`DeleteTranscriptionReply`: The transcription that was deleted.

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `message` | string | yes | The reply as a person reads it, ending with 'Next action: …'; the same text as the reply's text block |
| `next_action` | string | yes | What to do next |
| `deleted` | string | yes | The deleted transcription's ref |

### `configure_engines` · stdio and HTTP

`ConfigureEnginesReply`: The engine configuration before and after the change.

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `message` | string | yes | The reply as a person reads it, ending with 'Next action: …'; the same text as the reply's text block |
| `next_action` | string | yes | What to do next |
| `before` | object | yes | Before the change |
| `before.default_engine` | string | yes | The default engine |
| `before.enabled_engines` | array of string | yes | The enabled engines |
| `before.states` | object of `"disabled"` \| `"running"` \| `"unavailable"`, by name | yes | Each engine's state, by name |
| `after` | object | yes | After the change |
| `after.default_engine` | string | yes | The default engine |
| `after.enabled_engines` | array of string | yes | The enabled engines |
| `after.states` | object of `"disabled"` \| `"running"` \| `"unavailable"`, by name | yes | Each engine's state, by name |

### Error codes

`error.code` of an error result from a tool body. `details.backend_code` is the backend's own code, when it gave one. A backend code not listed here becomes `conflict`. The `details.next_action` shown is the default: a tool's own refusal can name a more specific step, a backend code in the second table replaces it, and `outcome_unknown` after a write names the call that shows what happened.

| `error.code` | `details.backend_code` values | `details.next_action` |
| --- | --- | --- |
| `invalid` | `validation_error`, `unsupported_capability`, `unsupported_media` | Fix the request and call again; nothing was changed. |
| `not_found` | `not_found` | Check the ref with list_transcriptions; the transcription may have been deleted. |
| `not_ready` | `not_complete` | Wait for the transcription with get_work_status(ref, wait_s=60), then call again. |
| `conflict` | `job_terminal`, `job_active`, `idempotency_conflict`, `config_conflict`, `ingestion_disabled` | Read the message, then call again. |
| `engine_disabled` | `engine_disabled` | Pick an enabled engine from describe_backend, or ask the operator to enable this one. |
| `engine_unavailable` | `engine_unavailable` | Try again later; nothing was stored. describe_backend shows when the engine is running. |
| `too_large` | `payload_too_large` | Use a smaller file; describe_backend lists the upload limits. |
| `backend_auth` | `unauthorized`, `forbidden` | The server's operator must fix its backend key or proxy; the agent can't fix this. |
| `backend_unavailable` | `workflow_unavailable`, `not_ready` | Try again later; nothing was changed by this call. |
| `backend_incompatible` | — | The operator must run mx-transcription at commit 7b50f16 or a compatible later version. |
| `outcome_unknown` | — | Check what happened with get_work_status or list_transcriptions before trying again. |
| `server_error` | — | This is a server fault, not a problem with the request. Try once more; if it fails again, report it to the operator. After transcribe_media, transcribe_url or cancel_transcription, check list_transcriptions or get_work_status before retrying. |

A backend code with its own next action, which replaces the category's:

| `details.backend_code` | `error.code` | `details.next_action` |
| --- | --- | --- |
| `unsupported_capability` | `invalid` | Check the engine's languages, options and features with describe_backend, change the request, and call again; nothing was stored. |
| `unsupported_media` | `invalid` | Send a supported audio or video file; describe_backend lists the extensions. Nothing was stored. |
| `job_terminal` | `conflict` | Nothing to do: the transcription already finished; get_work_status shows how. |
| `job_active` | `conflict` | It is still running: cancel it with cancel_transcription, wait until get_work_status shows it cancelled, then delete it. |
| `idempotency_conflict` | `conflict` | The backend holds a different request under this request's key, which shouldn't happen; call transcribe_media or transcribe_url again with resubmit=true, and tell the operator. |
| `config_conflict` | `conflict` | Someone changed the engine configuration at the same time; call again. |
| `ingestion_disabled` | `conflict` | This backend has link ingestion turned off. Download the media and use transcribe_media with the file; nothing was stored. |
| `forbidden` | `backend_auth` | The backend refused the admin operation: the operator must set MX_TRANSCRIPTION_MCP_BACKEND_ADMIN_KEY to a backend admin key. |

<!-- END GENERATED -->
