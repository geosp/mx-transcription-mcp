# Changelog

Notable changes to mx-transcription-mcp, newest first. Version numbers follow the rules in
[docs/tool-contracts.md](docs/tool-contracts.md#versioning).

## 0.2.1 · 2026-12-14

Transcribe a link: `transcribe_url` hands a media URL to the backend, which downloads it. This
server never opens the link, and every tool learned to show the jobs it makes.

### Added

- `transcribe_url(url, ...)`: a link the backend fetches, with the same capability checks,
  idempotency and waiting as `transcribe_media`. A repeat with the same link and settings returns
  the same job. Its reply is the same on both transports. It needs the `write` scope and warns
  that a link is visible to every client of the server ([docs/tool-contracts.md](docs/tool-contracts.md#links)).
- URL jobs in every tool: `source.url` on a URL job, the `downloading` stage, a complete URL
  job's fetcher-given file name, the link in `list_transcriptions` lines (cut to 80 characters),
  and an artifact name that falls back to `transcript` when a job has no file name.
- `describe_backend` reports the backend's `url_ingestion` (its limits, or `null` when it doesn't
  take links).
- Job failures `media_unavailable` and `media_too_large` carry next actions, worded for a link,
  and resubmit guidance on a URL job names `transcribe_url`.
- The contract client's `--link`: submit a link, wait, read the transcript, and check that a
  repeat returns the same ref.
- `serverInfo.version` reports `0.2.1`.

### Changed

- The backend pin moved to mx-transcription `c173370`, the version that adds
  `POST /api/v1/transcriptions/from-url`.
- Loosened schemas (the fields named here became `string | null` / gained the `url` key): a job's
  `source.filename`, `source.size_bytes` and `source.sha256`, and the same fields of
  `FullJobSource` and `TranscriptSource`; `source.url` is present only on URL jobs. A URL job
  holds nulls there until its download lands.
- `transcribe_media` refuses an http(s) `path` or `file_names` entry and points at
  `transcribe_url`.

## 0.2.0 · 2026-12-13

The first release. The tools' replies become a typed contract that a program can use without
an LLM: [docs/tool-contracts.md](docs/tool-contracts.md).

### Added

- Every tool advertises an `outputSchema`, built from its reply model, in both discovery modes.
  A tool's `search_tools` entry equals its eager `tools/list` entry.
- An error from a tool carries an error envelope beside its unchanged text:
  `{"error": {"code", "message", "details"}}`. `code` is the error's category, or `server_error`
  for an unexpected fault. `details` holds the next action and, when the backend gave one, its
  own code.
- `serverInfo.version` reports `0.2.0`.
- The contracts page, whose reply tables and error codes are generated from the code
  (`scripts/gen_contract_docs.py`).
- A contract client that uses the tools from their contract alone
  ([docs/demos/2026-12-12-typed-contract-client](docs/demos/2026-12-12-typed-contract-client/README.md)).
- Contract tests over an in-process client, HTTP and stdio, in both discovery modes. CI runs the
  whole suite in eager and in dynamic mode.

### Changed

- mcp-service-kit `v0.4.0`, pinned by tag, and `fastmcp>=4.2.6,<4.3`. The server checks every
  success against its schema before sending it, and `search_tools` lists an exactly named tool
  first.
- A success that breaks its schema arrives as an error: `output_validation_failed`, or
  `server_error` when its reply model refuses it.
- An unexpected fault while a reply is being built is `server_error`, without the exception's
  message.

Success replies keep their keys and text, and the errors a tool reports keep their text. Values
are kept too, except in a transcription's result summary, which leaves out a value of an
unexpected type and replaces an engine that isn't a string with the job's own. Tool names,
arguments, links and cursors don't change.

### Upgrading

**Breaking for clients that validate replies**, though nothing was removed: a client library
that checks results against `outputSchema` now does so for every tool. Agents see no difference.
Programs should check `isError` first and read `error.code` instead of the text's `[category]`
prefix. The details are in [Upgrading](docs/tool-contracts.md#upgrading).

Operators: no setting changes and no stored state. Redeploy an HTTP server when no upload is in
flight, because a restart ends open upload and download links.

### Fix-forward and rollback

A real reply that breaks its schema will be fixed in a `0.2.x` patch that loosens its model.
Until a client depends on `0.2.0`, rolling back is a revert. After that, pin the last good
`0.2.x`: no untyped release exists to go back to. See
[Fix-forward and rollback](docs/tool-contracts.md#fix-forward-and-rollback).
