---
title: Transcribe a link the backend downloads
status: in-progress
created: 2026-12-14
updated: 2026-12-14
risk: standard
triggers: [public-contract, security]
design_review: { status: passed, rounds: 2, last: 2026-12-14 }
approved: 2026-12-14
adr_review: null
---

# Transcribe a link the backend downloads

## Summary

A new `transcribe_url` tool transcribes a link (YouTube, or any site yt-dlp handles) by passing it
to the backend's new `from-url` route. The backend downloads the media; this server never
connects to the link, and the user installs nothing. A repeat call returns the same job: a scan
of recent jobs finds it, or the backend replays it by its key. The backend change also breaks
this server's current release, v0.2.0: a URL job has no file name, size or hash, and v0.2.0 then
rejects every backend reply holding one. So every tool learns to show URL jobs, and
`transcribe_media` refuses links. The release is `0.2.1`, a patch under the contracts page's
rules; validating clients see nullable source fields, only on URL jobs. Main risks: a link with
an access token is shown to every client (an accepted risk; never logged), and any v0.2.0 server
still running, stdio checkouts included, breaks once links are used (Rollout).

```mermaid
flowchart LR
  A[Agent: transcribe_url] --> C{url_ingestion}
  C -->|absent or off| X[refuse, nothing sent]
  C -->|on| S{recent job, same link and settings?}
  S -->|yes, and not resubmitting a failure| R[return it]
  S -->|no, or failed + resubmit| B[POST from-url with derived key] --> J[job: downloading → … → complete]
```

## Why

Issue #3: given a link, an agent today has to find a downloader and run it on the user's
machine. mx-transcription#4 (`c173370`, 2026-12-14) added URL ingestion behind an isolated
fetcher, so this server only has to forward the link.

v0.2.0's backend client requires a job's file name, size and SHA-256, and rejects any backend
reply that lacks them as `backend_incompatible`. So one URL job makes `list_transcriptions` fail,
stops the reuse scan (it treats the error as "no match"), and fails `get_work_status` and waits
on that job (notes.md#breakage).

## What changes

- The backend pin moves to mx-transcription `c173370`. The backend client gains the `from-url`
  route, nullable source file fields, `source.url` and an optional `url_ingestion`.
- New tool `transcribe_url` (D1), scope `write`, with the same reply on both transports.
- Every job view shows URL jobs: `source.filename`, `size_bytes` and `sha256` may be null, and
  `source.url` appears on URL jobs. Clients validating against 0.2.0's schemas reject these
  replies, which v0.2.0 itself can't produce.
- `transcribe_media` refuses a link and names `transcribe_url` (R15).
- `describe_backend` shows `url_ingestion`. Guidance is added for the job failures
  `media_unavailable` and `media_too_large`, and for the refusal `ingestion_disabled`; every
  failure on a URL job names `transcribe_url`.
- Docs, the contracts page, the decision log, the contract client, the CHANGELOG; version `0.2.1`.

### Non-goals

- Downloading in this server, or checking a link's address: the backend's fetcher owns both.
- Playlists, live streams, logins and cookies, which the backend refuses too.
- Changes to mx-transcription: a defect found there becomes an issue there.

## Terms

- **the owner**: the repository owner, who approves plans and runs the backend.
- **pin**: `tests/contract/openapi.json`, the backend's OpenAPI file at a fixed commit, which the
  backend client and the fake backend are tested against.
- **transports**: stdio (a server each user runs from their own checkout) and HTTP (one shared
  server with bearer tokens). **Scope**: an HTTP token's `read`, `write`, `delete` or `admin`; a
  tool needing a scope the token lacks is hidden and refused.
- **discovery modes**: eager (`tools/list` shows every tool) and dynamic (agents find tools with
  `search_tools`). Tests run in both.
- **link**: an http(s) address of media that the user gives. Not the **upload link**, the page
  `transcribe_media` returns over HTTP for uploading files (`file_names` lists those files).
- **URL job**: a job made through `POST /api/v1/transcriptions/from-url`. Its `source.url` is
  the link as the backend stores it, trimmed of surrounding spaces. Its file fields are null
  until the download lands, and stay null if it fails.
- **`url_ingestion`**: the capabilities block `{enabled, max_bytes, max_duration_seconds}`.
  Absent before `c173370`; `enabled` is false when the backend's fetcher is off.
- **ref**: `transcription:<id>`, the handle every tool takes for a job.
- **reply**: a text block plus structured content. Every reply carries `next_action`, the call
  to make next. A **failure** carries an error code (a category such as `invalid` or `conflict`)
  and, when the backend gave one, the finer **backend code**.
- **the key**: the `Idempotency-Key` header. For a key it has seen with the same request, the
  backend returns the original job (`replayed: true`); with another request, `409
  idempotency_conflict`.
- **reuse scan**: before submitting, the newest `reuse_scan_limit` jobs (200 by default) are
  searched for one with the same source and settings; a match is returned (`reused: true`).
- **resubmit chain**: with `resubmit=true` after a failed or cancelled job, the next key is
  derived from that job's id (decision-log entry 4). One call follows at most 3 such keys.
- **resend**: the server resends a submission under the same key after a lost reply or a 5xx
  without a backend code, at most 3 times.
- **`check_submission`**: the pre-check every submission passes: capabilities, then the engine's
  state and features.
- **`wait_s` / `waited_out`**: a write tool may wait up to 60 s; `waited_out` says it ended first.
- **reply model**: the typed model a reply is built and checked with; its schema is the tool's
  `outputSchema`. **Contracts page**: `docs/tool-contracts.md`, generated from the models.
- **fake backend**: the test stand-in for the backend; its replies are checked against the pin.
  **Contract client**: the demo client that uses the tools from their schemas alone. **Live run**:
  that client against the owner's real backend, signed off by the owner.

## Requirements

### R1 · Links are only forwarded

The server must never open a connection to a link's host; it sends the link only to the backend.
- **Given** a link to a local listener, **when** `transcribe_url` runs, **then** the listener gets no connection and the fake backend gets the link.

### R2 · The same link and settings give one job

Calling `transcribe_url` again with the same link and settings must return the same job.
- **Given** a running job made from a link, **when** the call repeats, **then** the reply has the same ref with `reused: true`, and the backend holds one job.
- **Given** a submission whose reply was lost, **when** the server resends it, **then** the same job comes back with `replayed: true`.

### R3 · Resubmitting replaces a failed or cancelled job

With `resubmit=true`, the link's newest failed or cancelled job must be replaced by a new one.
- **Given** the link's job failed three times in a row, **when** called with `resubmit=true`, **then** a new job comes back with `resubmitted_after` naming the newest failed one.
- **Given** the link's job was cancelled, **when** called with `resubmit=true`, **then** a new job comes back.

### R4 · Otherwise the existing job is returned

Without `resubmit`, or when the job is active or complete, the existing job must be returned.
- **Given** the link's job failed, **when** called without `resubmit`, **then** the failed job comes back with a next action to resubmit.
- **Given** the link's job is complete, **when** called with `resubmit=true`, **then** that job comes back.

### R5 · An older backend is refused before sending

A backend without `url_ingestion` must be refused before any submission or engine check.
- **Given** capabilities without `url_ingestion`, **when** it is called, **then** it fails `backend_incompatible` with a next action naming mx-transcription `c173370`, and nothing is sent.

### R6 · A backend with links turned off is refused before sending

`url_ingestion.enabled: false` must be refused before any submission or engine check.
- **Given** `enabled: false` and the engine down, **when** it is called, **then** it fails `conflict` with backend code `ingestion_disabled` and a next action to use `transcribe_media` with a downloaded file.
- **Given** a backend that answers `409 ingestion_disabled`, **when** it is called, **then** the error code, backend code and next action are those of `enabled: false`.

### R7 · Only http(s) links of 1–2048 characters are sent

After trimming, a link must be http(s), have a host and be 1–2048 characters (the backend's
limits), or fail `invalid` before anything is sent.
- **Given** `ftp://host/a.mp3`, `https:///a.mp3`, a blank link or 2049 characters, **when** it is called, **then** it fails `invalid` and nothing is sent.
- **Given** a 2048-character link with spaces around it, **when** it is called, **then** it is sent.

### R8 · A link the backend refuses makes no job

A link the backend refuses at submission must fail `invalid` with the backend's reason.
- **Given** a link with credentials, **when** the backend answers `422`, **then** the call fails `invalid`, the reason passes through `scrub` (which removes URLs), and no job exists.

### R9 · Every tool shows a URL job

Every tool that shows a job must show a URL job's link and its null file fields.
- **Given** a URL job in `downloading`, **when** `list_transcriptions` and `get_work_status` run, **then** both show `source.url` and null file fields, the text names the link (shortened in lists), and the replies validate.

### R10 · URL jobs don't stop the file reuse scan

The reuse scan must keep finding identical file jobs when URL jobs are among the recent jobs.
- **Given** a URL job still downloading among recent jobs, **when** `transcribe_media` resubmits a known file, **then** it returns the existing file job with `reused: true`.

### R11 · A wait follows a URL job

A wait on a URL job must follow it to its end.
- **Given** a wait on a URL job in `downloading`, **when** its download lands and it completes, **then** the wait ends with the job complete.

### R12 · A complete URL job can be read

`get_transcript` and `get_artifact` must work on a complete URL job.
- **Given** a complete URL job, **when** both run, **then** both succeed, and the artifact is named from the file name the backend gave the download.

### R13 · Failure guidance fits the source

Every next action for a failed URL job must name `transcribe_url`, never a file.
- **Given** a URL job failed with `media_unavailable`, `media_too_large` or `media_invalid` (a code that exists today), **when** `get_work_status` reads it, **then** the next action gives that code's guidance for a link and names `transcribe_url`.

### R14 · Search finds transcribe_url for a link

In dynamic discovery, a search for transcribing a link must return `transcribe_url` first.
- **Given** dynamic discovery, **when** an agent searches "transcribe a video link", **then** `transcribe_url` is the first hit.

### R15 · transcribe_media refuses a link

`transcribe_media` must refuse a link as `path` or in `file_names` with a next action naming
`transcribe_url`, before its other checks.
- **Given** `path="https://example.org/a.mp3"` over either transport, **when** `transcribe_media` is called, **then** it fails `invalid` naming `transcribe_url`.

### R16 · transcribe_url needs write scope

Over HTTP, a token without `write` must neither see nor call `transcribe_url`.
- **Given** a token with only `read`, **when** it lists or calls tools, **then** `transcribe_url` is hidden and refused.

### R17 · Links are never logged

The server's logs must never contain a submitted link.
- **Given** a link with a query token and every logger at DEBUG, **when** `transcribe_url` submits it and the job is read, **then** neither the link nor its token appears in the logs.

### R18 · Every reply validates

Every reply of `transcribe_url`, and every reply showing a URL job, must validate against its schema.
- **Given** the recorded reply scenarios, URL jobs included, **when** the contract tests run on both transports in both modes, **then** each reply validates.

## Decisions

### D1 · A separate tool, not a `url` argument on `transcribe_media`

`transcribe_url(url, language?, word_timestamps?, formats?, engine?, options?, resubmit?,
wait_s?)`, the others as in `transcribe_media`. Annotations: not read-only, idempotent, open
world (the backend fetches from the internet). Each tool has one reply shape per transport
(decision-log entry 16). Rejected: a `url` argument, which would give `transcribe_media` a third
reply shape and hide links behind a file tool's name.

### D2 · The link as given, a reuse scan, and the file key rules

The key is `url:` + the trimmed link + the settings the backend fingerprints, passed through the
function that makes file keys (a fixed salt, SHA-256, prefix `mxtm1-`). The scan matches
`source.url` exactly. A call follows at most 3 chain keys from where it starts, and the scan
starts it at the newest failed job. Rejected: copying the backend's normalization (a link it
keeps apart, merged here, gets a lasting `409`); no scan (a link that failed 3 times would replay
its third failure forever). Cost: the same link spelled differently makes a second job.
Details: notes.md#d2

### D3 · Nullable source fields, `url` added

In the backend client and the reply models, `filename`, `size_bytes` and `sha256` stay required
keys that may be null; `url` is present only on URL jobs. Rejected: leaving the keys out (just
as breaking for pinned schemas, and it hides why); placeholders such as `""` or `0` (false data).
Decision-log entry 17 keeps reply schemas no stricter than the backend client.

### D4 · Links are detected from capabilities, checked first

The backend still reports version `0.1.0`, so `transcribe_url` reads `url_ingestion` from the
capabilities `check_submission` fetches, before the engine checks (R5, R6). The older-backend
refusal carries its own next action; the disabled one is raised as the backend's own
`ingestion_disabled` error would be. `describe_backend` shows `url_ingestion`, or null. Rejected:
probing `from-url` (a write to find out); a version check.

### D5 · One reply model, the same on both transports

`TranscribeUrlReply`: the full job view, `reused`, `replayed`, `resubmitted_after` when set,
`waited_out`. Rejected: reusing `transcribe_media`'s stdio reply, whose `uploads` count means
nothing for a link.

### D6 · Links are shown as given, and never logged

Replies show `source.url` as submitted, as they show file names, to every client, since all
clients share one backend account. The owner accepts that a link with an access token is
visible this way; the tool's description and the docs warn against such links. Logs never hold
a link (R17). Rejected (owner): the full link only to its submitter (a second view shape, and
YouTube links differ only in their query).

### D7 · Version 0.2.1

The contracts page's rules make this a patch: it may add a tool, and may loosen a schema so the
server stops refusing real replies. The CHANGELOG says which fields became nullable. Rejected:
`0.3.0` (it would contradict the published rules, and the page would need rewriting).

## Assumptions

- Triggers: `public-contract` (a new tool, widened reply types) and `security` (links shown to
  every client, D6).
- Agents pass the link they were given, so exact matching (D2) seldom makes a second job.
- A complete URL job whose download matches a file's bytes may be reused for that file: it is
  the same transcription.
- A public, stable media link is available for the live run (a Wikimedia Commons or Internet
  Archive audio file; no recording of a private person).

## Risks

- `None` reaches a formatter that assumed a file → R9–R12; text lines read typed fields.
- A link with an access token is shown to every client → accepted by the owner (D6); warned
  against; never logged (R17).
- The shared submit code breaks file, spooled-upload or `check_upload` submissions → their
  existing tests run unchanged (phase 01, task 3.1).
- A server still on v0.2.0 when links are first used breaks → Rollout step 1.
- A later backend normalization change gives an old key a new fingerprint, so a lasting `409`
  for that key, as for file keys → the `idempotency_conflict` next action says to resubmit.

## Rollout & rollback

1. Keep the backend's fetcher off (`FETCHER_URL` empty) until every server runs `0.2.1`: the
   HTTP deployment and each user's stdio checkout, which all share the backend.
2. Then turn the fetcher on. Against an older backend, `transcribe_url` refuses (R5).

Rollback: turn the fetcher off, then redeploy `v0.2.0`. It fails on any list page holding a URL
job, and its reuse scan stops while one is among the newest 200 jobs. Delete the URL jobs with
`delete_transcription` (when delete tools are on), or fix forward.

## Open questions

- None

## Impact

- Packages / directories: `src/mx_transcription_mcp/` (`backend/`, `tasks/`, `features/`, `replies.py`, `results.py`, `server.py`, `auth.py`), `tests/` (fake backend, pin, scenarios), `scripts/gen_contract_docs.py`, `docs/`, `README.md`, `CHANGELOG.md`, `pyproject.toml`, `uv.lock`
- Data: none; the server keeps no state
- Jobs / APIs: mx-transcription `POST /api/v1/transcriptions/from-url` and `GET /api/v1/capabilities`; the MCP tool list

## Links

- geosp/mx-transcription-mcp#3 — the issue: `transcribe_url`, passing the link to the backend
- geosp/mx-transcription#3, #4 — URL ingestion in the backend through an isolated yt-dlp fetcher
- [Typed tool contracts plan](../2026-12-12-typed-tool-contracts/plan.md) — typed replies and error codes for every tool (v0.2.0)
- [docs/decision-log.md](../../decision-log.md) entries 4 (resubmitting), 16 (per-transport schemas) and 17 (never stricter than the backend)

## Phases

| Phase | Title | Status | Tasks |
| --- | --- | --- | --- |
| [01](phases/01-url-jobs-and-transcribe-url.md) | URL jobs and transcribe_url | in-progress | 12/13 |

## Decision log

<!-- One dated line per change made after approval: YYYY-MM-DD · D1 changed: <what and why>. -->
