# Decision log

Significant decisions, newest last. Each says what was decided, why, and what it costs. D1 to D12
are the baseline's; D13 to D18 come from the
[typed tool contracts plan](plans/2026-12-12-typed-tool-contracts/plan.md); D19 to D21 from the
[transcribe_url plan](plans/2026-12-14-transcribe-url/plan.md).

## D1. Stateless layer over backend state

**Decision.** The server keeps no database or queue. Refs are the backend's job ids
(`transcription:<32 hex>`); status, results and files are always read from the backend.

**Why.** mx-tts-mcp ADR-0001. A restart or a second server instance loses nothing; refs survive
sessions. **Cost.** Upload and download links live in memory and end with the process.

## D2. Idempotency key from the file's hash and the backend's fingerprint

**Decision.** Over stdio the key is `mxtm1-` + SHA-256 of a salt and the exact canonical JSON the
backend fingerprints (`{engine, formats, language, options, source, word_timestamps}`, sorted,
compact), after the same normalization the backend applies (language lower-cased, `auto` = none,
formats in canonical order with `json` always present, the default engine resolved).

**Why.** The same file with the same settings then always produces the same key, across sessions
and processes, so a resend after a lost reply, or a new call after a timeout, converges on one job.
A different request can never collide with a key (no `idempotency_conflict` in practice).
**Verified** against the real backend: a second server with the list scan off got
`Idempotent-Replayed: true` and the original job.

## D3. Scan for an identical job before uploading

**Decision.** Before uploading, `transcribe_media` lists the newest jobs (up to 200, configurable)
and reuses one with the same source SHA-256 and normalized fields.

**Why.** The backend answers a replay only after receiving the whole upload, so a key alone would
re-send a large file on every repeated call. **Cost.** A bounded scan can miss an identical job
older than the newest 200; then the backend's replay still returns the same job, after an upload.
A backend filter by source SHA-256 would make this exact (backend change request).

## D4. Resubmitting after a failure

**Decision.** If the identical job failed or was cancelled, it is returned (with a next action)
unless `resubmit=true`; then the key is chained to the failed job's id (`resubmit-after:<id>`),
following up to three earlier failed replays.

**Why.** Re-calling after a failure should not silently start new work, and a resubmission must
itself be idempotent.

## D5. Capability gate before upload

**Decision.** `transcribe_media` checks the request against `GET /capabilities` and
`GET /engines` (state, languages, detection, word timestamps, declared option types and bounds, the
extension, the byte limit) before sending anything. The backend's gate still runs too.

**Why.** The backend can refuse only after reading the fields, and a refusal mid-upload wastes the
transfer. Mirroring the gate keeps refusals instant and clear.

## D6. HTTP uploads stream through by default; spooling is an opt-in

**Decision.** By default, over HTTP the uploaded body is wrapped into the multipart submission as it
arrives, never stored. The Idempotency-Key is derived from the upload id, the file name and the
request. A lost reply is settled by `check_upload` using the streamed SHA-256.

With `MX_TRANSCRIPTION_MCP_SPOOL_UPLOADS=true` (added after the baseline, at the owner's request)
the body is first written to a private temporary file and hashed, and is then found or submitted
exactly like a local file over stdio: the reuse scan, the key from the bytes' SHA-256 and the
request, resends from the file, and `resubmit` from the link's request. The file is deleted when
the request ends.

**Why.** Streaming follows mx-tts-mcp ADR-0004: nothing user-supplied rests on the MCP host, and
memory stays bounded (tested with 48 MiB at under 16 MiB peak). Its cost is that the hash isn't
known before submitting, so a second link with a second upload of the same file makes a second
job. Spooling removes that cost, and also lets a known file be recognised without sending it to the
backend again and a failure before the backend is reached leave the name open on the link. Its own
costs are disk on the MCP host (up to the backend's byte limit per upload in flight, at most one per
open link), user media at rest there for the length of a request, and the time to write the file
before the backend sees the first byte. Hence a setting, off by default, for operators who want
convergence across links. A backend lookup by hash, which a browser could call after hashing
client-side, would give the same without the disk (backend change request 3).

## D7. Bounded transcript pieces with strict cursors

**Decision.** `get_transcript` returns a summary and one piece (segments, text, or a time range)
under a segment count and a character budget, with an opaque, versioned cursor bound to the job
that also keeps the mode, range and sizes. Text pieces resume at the exact character, so they join
to the backend's text.

**Why.** Long transcripts would otherwise flood the agent's context. A cursor that keeps its sizes
makes continuation a single argument.

## D8. Deletion: off by default, the ref repeated

**Decision.** `delete_transcription` exists only with `ENABLE_DELETE_TOOLS`, needs the `delete`
scope, and needs `confirm_ref` equal to the ref. No elicitation.

**Why.** mx-tts-mcp's elicitation-based approval guarded long, costly productions, which have no
counterpart here. Repeating the ref after the user agreed is a simple, client-independent guard for
the one irreversible operation.

## D9. Admin key used only for the engines patch

**Decision.** `configure_engines` uses a separate backend admin key, sent only on
`PATCH /api/v1/engines`, and only when admin tools are on. It is marked destructive: it replaces
the enabled list for everyone.

**Why.** Least privilege: ordinary calls never carry the admin key.

## D10. Dynamic discovery kept as the default

**Decision.** The kit's dynamic discovery (`search_tools`, `call_tool`, `get_instructions`) stays
the default, with short bootstrap instructions that carry the two rules that always apply (follow
cursors; re-calling `transcribe_media` is safe).

**Why.** It matches the kit's default and mx-tts-mcp. Scopes were verified to hold through
`call_tool` and search (`test_scopes_hold_through_dynamic_call_tool`).

## D11. Quiet HTTP library loggers

**Decision.** `httpx` and `httpcore` loggers are fixed at WARNING.

**Why.** At DEBUG, httpcore logs backend response headers, which include the backend's
`Content-Disposition` with the user's file name; at INFO httpx logs every URL. Found by
`test_guards.py::test_secrets_and_user_content_stay_out`.

## D12. Compose joins the backend's network

**Decision.** `docker-compose.yml` joins the external `mx-transcription_backend` network and
reaches `http://api:8000`, instead of `host.docker.internal`.

**Why.** mx-transcription publishes its API on `127.0.0.1` only by default; joining its network
avoids widening that binding.

## D13. mcp-service-kit v0.4.0 pinned, FastMCP capped to its window

**Decision.** The kit is pinned by tag at `v0.4.0`, and FastMCP at `>=4.2.6,<4.3`.

**Why.** Typed contracts need what 0.4.0 adds: every typed tool's success is validated on the
server, and `search_tools` lists an exactly named tool first. The kit audited FastMCP only below
4.3, because its validator and search rely on FastMCP internals; 4.2.6 is this server's own
minimum. Waiting for kit 1.0 would have blocked mx-knowledge#9, and copying the validator would
have duplicated the kit. **Cost.** A FastMCP 4.3 upgrade waits for a kit release.

## D14. Explicit output schemas on `ToolResult` handlers

**Decision.** Each tool keeps returning its own `ToolResult` (the summary text, the structured
content) and declares `output_schema=` from its reply model in `replies.py`. Every reply goes
through `results.reply()`, which checks its fields against that model.

**Why.** If a tool returned the model, FastMCP would write the text block as a JSON dump, losing
the summary and next action that agents read, and would send every declared key, nulls
included. A `model | ToolResult` annotation derives no schema at all. scanscribe-mcp made the
same choice (its ADR-0008). **Cost.** A model and its builder must agree: a reply the model
refuses becomes `server_error`, so every reply shape is checked in tests on both transports.

## D15. Error envelope with the category as code

**Decision.** A failure in a tool, reply building included, returns `isError` with
`{"error": {"code", "message", "details"}}` in its structured content, beside the unchanged
text. `code` is the category, or `server_error` for an unexpected fault; `message` repeats the
text; `details` holds `next_action` and, when the backend gave one, `backend_code`.

**Why.** Programs branch on a code, not on text. The 11 categories are the stable set the text
already started with; the backend's own codes, about 25 and growing, are finer, so they go in
`details`. A raised error can't carry structured content, so `tool_errors` records the failure
and `tool_result()` returns it, the same way in every tool. **Cost.** A failed transcription is
still a successful reply with the job's own `error`, so clients must check `isError` first.

## D16. Reply schemas per transport, with branch clauses, left open

**Decision.** A tool whose reply depends on the transport (`transcribe_media`, `get_artifact`)
advertises the shape its transport returns, chosen when the server starts. A reply that depends
on the call (`get_transcript` by `mode`, `get_work_status` by `status`, `check_upload` by each
file's status) is one flat model listing every field, with JSON Schema `if`/`then` clauses that
require the branch's keys and forbid the other branches'. Advertised schemas don't set
`additionalProperties: false`; the reply model refuses undeclared keys instead.

**Why.** The kit's server-side validator then rejects a wrong-branch reply, and a client reading
only `properties` still sees every field. A root `oneOf` isn't possible (FastMCP needs
`type: object` at the root), and one all-optional model can't catch a wrong branch. An open
schema keeps a new optional field additive, as the kit's versioning rule says it is. **Cost.**
Each branch's clause has to be kept in step with its model, and tests must cover every branch on
both transports.

## D17. Reply schemas never stricter than the backend client

**Decision.** A reply schema enumerates only values the backend client already enforces. Open
backend vocabularies (`stage`, a job's error code, readiness) stay strings, with the known values
in the description. The backend's result summary stays an open object in the backend client; the
reply model types each summary field, and the builder drops a value whose type doesn't fit and
logs the field's name.

**Why.** The kit turns a success that breaks its schema into `output_validation_failed`, which
reads as this server's bug. A new backend value, such as a new stage or failure code, must not
break replies that worked the day before. Typing the summary in the backend client would let one
odd job fail a whole `list_transcriptions` page, a reuse scan or a wait. **Cost.** Clients can't
rely on an enum for these fields and must handle values they don't know.

## D18. A contracts page generated from the reply models

**Decision.** `docs/tool-contracts.md` has a generated part, a table per reply model and the
error-code table, between markers, written by `scripts/gen_contract_docs.py`.
`tests/test_contract_docs.py` regenerates it in memory and fails on any difference. The rest of
the page (payloads, the error envelope, cursors, versioning, migration) is written by hand.
`docs/tools.md` stays the guide for agents and links to it.

**Why.** Clients such as mx-knowledge pin the contract, and hand-written tables drift from the
models. **Cost.** A change to any reply model or field description means regenerating the page
in the same change.

## D19. The link as given, and a reuse scan by exact url

**Decision.** The URL idempotency key is the file key function run over
`{engine, formats, language, options, url: <link as trimmed>, word_timestamps}`. The reuse scan
matches an earlier job's `source.url` exactly as submitted. A call follows at most 3 chained keys
from where the scan starts it, at the newest failed job.

**Why.** Reimplementing the backend's link normalization here would merge links the backend keeps
apart, and the merged one would meet a lasting `409 idempotency_conflict` from its own key. Without
a scan every call would start at the base key, so a link that failed three times would replay its
third failure forever. **Cost.** The same media spelled differently makes a second job; agents pass
the link they were given, so this is rare.

## D20. Nullable source fields, `url` added

**Decision.** In the backend client and the reply models, a job's `filename`, `size_bytes` and
`sha256` stay required keys that may be null (a URL job while its download is in flight), and
`url` is present only on URL jobs.

**Why.** The backend pin made those fields nullable, so a strict model would fail whole replies
that work. Dropping the keys instead is just as breaking for a pinned schema and hides the reason,
and a `""` or `0` placeholder would be false data. D17 already says reply schemas stay no
stricter than the backend client. **Cost.** Everything that shows a job's source must handle the
nulls, and the contracts page names the fields that can be null.

## D21. Links are shown as given, and never logged

**Decision.** Replies show a URL job's `source.url` exactly as it was submitted, to every client.
The tool's description, the server's instructions and the docs warn that links are visible, and no
log line holds one.

**Why.** Every client of a server already shares one backend account and sees every job and file
name, so hiding a link from the others would need a second reply shape (against D16) and would not
help: two YouTube links to one video differ only in their query. The owner accepted the exposure
and asked for the warning instead. **Cost.** A link that carries an access token is readable by
every client of the server; the warning, and refusing credentials in a file path, are the
mitigation.
