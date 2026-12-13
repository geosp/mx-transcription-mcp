---
title: Typed, discoverable MCP tool contracts
status: in-progress
created: 2026-12-12
updated: 2026-12-12
risk: standard
triggers: []
design_review: { status: changes-requested, rounds: 1, last: 2026-12-12 }
approved: 2026-12-12
adr_review: null
---

# Typed, discoverable MCP tool contracts

## Summary

The ten service tools already return `structuredContent`, but none advertises an `outputSchema`
(checked with a client on 2026-12-12) and failures are text only, so a program must hardcode reply
shapes and read `[category]` prefixes. mx-knowledge#9 is about to consume this server and needs a
pinned, typed contract. The plan pins mcp-service-kit v0.4.0, whose server checks each success
against its schema. Each tool gets a schema from a typed reply model; success replies keep today's
keys and text. Tool failures add `error.code`: the existing category, or `server_error` for an
unexpected fault. A failed transcription stays a successful reply. The suite runs in eager and in
dynamic discovery; contract tests cover stdio and HTTP; a scripted client shows LLM-free use;
`v0.2.0` is released. Main risk: a model that drifts from what its tool sends turns that success
into an error, so every reply goes through its model, the text is written from the fields that
model checks, and CI validates every edge reply.

```mermaid
flowchart LR
  M[Reply model] -->|builder: payload + text| R[Success ToolResult] --> V[Kit validator] --> C[Client]
  M -->|model_json_schema| S[output_schema=] --> V
  E[Exception in a tool] -->|tool_result| X["isError + error.code: category or server_error"] --> C
```

## Why

Issue #1: mx-knowledge#9 will find tools by exact name, validate `structuredContent` against
`outputSchema` and branch on `isError` and codes; today it could only read prose (notes.md#audit).
The kit work (mcp-service-kit#3) shipped as v0.4.0, and no release of this server exists to pin.

## What changes

- Pin mcp-service-kit `v0.4.0` and `fastmcp>=4.2.6,<4.3`.
- New `replies.py`: a typed model per reply shape; each tool declares `output_schema=` from it.
- Tool failures return `{"error": {code, message, details}}` beside the unchanged text.
- Tests: a discovery-mode switch, the suite in both modes in CI, protocol contract tests.
- A contract client, a generated `docs/tool-contracts.md`, a live runbook, `CHANGELOG.md`, `0.2.0`.
- **BREAKING** for clients that validate, though nothing is removed: tools advertise schemas, error results gain `structuredContent`, and a success that breaks its schema becomes an error.

### Non-goals

- Adapters, ingestion and fencing in mx-knowledge: geosp/mx-knowledge#9 owns them.
- Changes to mx-transcription, the kit or FastMCP: a defect found there becomes an issue there.
- New tools, arguments or limits, and changes to the `get_instructions` text.

## Terms

- **the kit**: `mcp-service-kit`, the library this server is built on; v0.4.0 adds server-side output validation and exact-name search to FastMCP, the MCP library that derives schemas and serializes results.
- **service tools**: the ten tools this server registers: `describe_backend`, `transcribe_media`, `get_work_status`, `list_transcriptions`, `get_transcript`, `get_artifact`, `cancel_transcription`, `check_upload` (HTTP only), `delete_transcription` and `configure_engines` (each off unless the operator enables it). The kit's own `search_tools`, `call_tool` and `get_instructions` are not service tools.
- **`outputSchema` / `structuredContent`**: the JSON Schema a tool advertises for its result, and the JSON part of the result itself (beside the text blocks).
- **`ToolResult`**: what a FastMCP handler returns: text blocks, `structuredContent`, `isError`. A **typed tool** advertises an `outputSchema`; the kit validates its successes, and turns one that breaks the schema into an `output_validation_failed` error after the tool already ran. None is typed today.
- **eager / dynamic discovery**: `tools/list` shows every service tool, versus only the kit's three tools. The server ships dynamic (the kit's default); `MCP_TOOL_DISCOVERY=eager` opts out. This plan keeps that. A **direct call** is `tools/call` of the tool's name; a **proxied call** goes through `call_tool` with `{name, arguments}`.
- **access rules**: over HTTP each tool needs its token scope (`read`, `write`, `delete`, `admin`) and a tool the token can't use is hidden; `--no-auth` serves only read tools, on loopback; stdio trusts the local user. "All scopes" below means a token holding the four.
- **reply model**: the Pydantic class that is the single source of one reply shape's fields and schema. A **builder** fills a shared shape from task data; every reply's fields, and the summary text written from them, go through `reply()`, which checks them against the model and adds `message` (equal to the text block) and `next_action` (the call to make next), both in every success's `structuredContent`.
- **job view**: the job fields four tools share (ref, status, stage, progress, source, …). A **gone job** is a ref the backend no longer has: `get_work_status` replies `status: not_found` or `deleted`.
- **result summary**: what the backend reports about a finished transcript (language, counts, model, warnings), shown in the job view and by `get_transcript`.
- **transcript mode**: `get_transcript` returns timestamped `segments` or plain `text`, a bounded piece at a time, with `next_cursor` for the next piece.
- **category**: one of the 11 error classes this server already uses (`invalid`, `not_found`, `not_ready`, `conflict`, `engine_disabled`, `engine_unavailable`, `too_large`, `backend_auth`, `backend_unavailable`, `backend_incompatible`, `outcome_unknown`); a mapped error's text starts with it. A **backend code** is the finer code mx-transcription gives some errors (e.g. `job_active`).
- **error envelope**: `{"error": {"code", "message", "details"}}` in an error result's `structuredContent`, as the kit's CONTRACT.md recommends.
- **job failure**: a transcription that ended `failed` or `cancelled`. Its reply is a success whose job view also holds an `error` with the job's own code, so a client must check `isError` before reading `error`.
- **branch**: one shape of a tool's reply, chosen by transport (stdio or HTTP) or by the call (transcript mode, a gone job, an upload file's outcome).
- **edge reply**: a reply at a boundary from the **fake backend** (the stateful test stand-in for mx-transcription, checked against its pinned OpenAPI contract): both transcript modes and their first, middle, last and empty pieces; every job status, gone jobs included; a finished job without a result summary; every upload status; saved and linked artifacts; the optional tools. Full list: notes.md#d7.

## Requirements

### R1 · Every service tool advertises a schema

Every service tool must advertise an `outputSchema`, derived from its reply model, that names each
field its reply can carry.
- **Given** stdio with delete and admin tools on, **when** a client lists tools eagerly, **then** all 9 carry an `outputSchema` with their fields, types, required keys and nullability.
- **Given** HTTP with an all-scopes token, **when** a client lists tools, **then** all 10, `check_upload` included, carry one.

### R2 · Every success validates

Every successful reply must validate against its tool's advertised schema, on both transports and
in both discovery modes.
- **Given** a text-mode transcript cut inside a long segment, **when** its reply is validated, **then** it passes, with `next_cursor` set.
- **Given** a time range with no segments, **when** `get_transcript` replies, **then** the reply validates with `returned: 0` and no `next_cursor`.
- **Given** a deleted job, **when** `get_work_status` replies `status: deleted`, **then** the reply validates.

### R3 · A schema rejects the wrong branch

A reply missing a key its branch requires, or holding a key only another branch carries, must fail
validation against the advertised schema. A transport's branch is its own open schema (D4), so the
server's model, not the schema, refuses another transport's key.
- **Given** an HTTP server, **when** a client reads `get_artifact`'s schema, **then** `download_url` is required and `path` isn't a property.
- **Given** a text-mode reply with `text` removed, or with `segments` added, **when** it is validated, **then** it fails.

### R4 · The success wire doesn't change

Success replies must keep today's keys, values, key presence, text blocks, `message` and
`next_action`, bounds and artifact delivery.
- **Given** replies recorded from the existing scenarios before the change, **when** the scenarios run after it, **then** text and `structuredContent` are equal, ignoring key order.

### R5 · Discovery gives the same contract in both modes

A tool's `search_tools` entry must equal its eager `tools/list` entry, `outputSchema` included.
- **Given** one server in each mode, **when** a client searches `get_transcript` by name, **then** the first hit equals the eager entry.

### R6 · Proxied and direct calls are equal

A call through `call_tool` must return the same `content`, `structuredContent`, `isError` and
`_meta` as a direct call, for successes and errors.
- **Given** dynamic mode, **when** `describe_backend` and a failing `get_transcript` are called both ways, **then** each pair is equal.

### R7 · Tool failures carry the category as a code

A failure in a tool body must keep today's text and add an error envelope whose `code` is its
category.
- **Given** a malformed ref, **when** any tool takes it, **then** `error.code` is `invalid` and the text starts `[invalid]`.
- **Given** a running job, **when** `delete_transcription` is called, **then** `error.code` is `conflict` and `error.details.backend_code` is `job_active`.

### R8 · Unexpected faults get `server_error`

An unexpected exception in a tool, reply building included, must return code `server_error`
without the exception's message.
- **Given** a tool body that raises `KeyError("secret")`, **when** it is called, **then** the code is `server_error` and "secret" appears nowhere in the result.
- **Given** a reply builder that raises, **when** the tool is called, **then** the result is the same `server_error`.

### R9 · Job failures stay successful replies

A transcription that failed or was cancelled must be reported as a success carrying its status
and the job's error code.
- **Given** a job that failed with `media_invalid`, **when** `get_work_status` is called, **then** `isError` is false, `status` is `failed` and `error.code` is `media_invalid`.

### R10 · Access rules don't change

Who can see and call each service tool must stay as today, in both discovery modes.
- **Given** a `read`-only token in dynamic mode, **when** it searches `transcribe_media` by name, **then** `transcribe_media` isn't among the hits (the kit ranks the visible tools instead), and `call_tool` and a direct `tools/call` refuse it.

### R11 · The whole suite passes in both modes

The test suite must pass with the server in eager and in dynamic discovery.
- **Given** CI, **when** it runs, **then** `pytest` and `pytest --tool-discovery dynamic` both pass.

### R12 · A program consumes the contract without an LLM

A program must be able to use every service tool from its advertised contract alone: find it by
exact name, validate successes, and branch on `isError` first, then `error.code`, never on text.
- **Given** the contract client, **when** CI runs it on the fake backend over stdio and HTTP in both modes, **then** it finds each tool first by exact name, submits, waits, reads every transcript piece by cursor, gets an artifact and handles a coded error.
- **Given** a failed job, **when** the client reads its status, **then** it takes `isError: false` as a reply and reads the job's `error.code` from it.

### R13 · The contract docs match the code

The reply tables and error-code list in `docs/tool-contracts.md` must be generated from the code.
- **Given** a model field, or the categories plus `server_error`, changed without regenerating, **when** tests run, **then** the docs test fails.

### R14 · Adopting the kit changes nothing by itself

Pinning kit v0.4.0 must not change any behavior before schemas land.
- **Given** kit v0.4.0 and no schemas, **when** the suite runs in both modes, **then** it passes unchanged.

### R15 · The release identifies and documents itself

Release `v0.2.0` must report its version and point clients to its contract.
- **Given** the released build, **when** a client initializes, **then** `serverInfo.version` is `0.2.0`.
- **Given** the GitHub release, **when** a client author reads it, **then** it links `docs/tool-contracts.md` and its migration notes.

## Decisions

### D1 · Pin kit v0.4.0, cap FastMCP to its window

Pin `v0.4.0` and `fastmcp>=4.2.6,<4.3` (the kit audited only below 4.3; 4.2.6 is our minimum).
Rejected: waiting for kit 1.0 (blocks mx-knowledge#9); copying the validator (duplicates the kit).
Details: notes.md#d1

### D2 · Explicit `output_schema=` on `ToolResult` handlers

Tools keep returning their crafted `ToolResult` and declare `output_schema=` from the model.
Rejected: returning the model (the text becomes a JSON dump, absent keys nulls); `model |
ToolResult` (gets no schema). Details: notes.md#d2

### D3 · One reply-model module, one builder per shape

`replies.py` holds every reply model. Builders set exactly today's keys and dump `exclude_unset`
(R4); models refuse undeclared keys; backend numbers stay `int | float`. Rejected: models per
feature folder (four tools share the job view); absent keys as null (a wire change nobody needs).
Details: notes.md#d3

### D4 · Transport-specific schemas, branch clauses, open objects

`transcribe_media` and `get_artifact` advertise their transport's shape. Per-call branches use one
flat model with `if`/`then` clauses requiring their keys and forbidding others' (checked with the
kit's Draft 2020-12 validator). Schemas stay open, so a later optional field stays additive.
Rejected: a root `oneOf` (FastMCP needs `type: object`); one all-optional model (misses wrong
branches). Details: notes.md#d4

### D5 · Schemas never stricter than the backend client

Enumerate only values the backend client enforces; open vocabularies (`stage`, job error codes,
readiness) stay described strings. The result summary is typed only in the reply model; the
builder drops a value whose type doesn't fit. Rejected: enums for open vocabularies (a new backend
value would break successes); typing it at the backend (one odd job would break list pages, reuse
scans and waits). Details: notes.md#d5

### D6 · Error envelope with the category as code

Each tool's whole body, reply building included, runs inside `tool_errors`; `tool_result()`
returns the success, or `isError` with `{code: <category> or server_error, message: <the text>,
details: {next_action, backend_code?}}`. Rejected: backend codes as `code` (owner: ~25 values that
grow); raising (no `structuredContent`); per-tool handlers (drift). Details: notes.md#d6

### D7 · A discovery switch and contract tests on the existing harnesses

A `--tool-discovery` pytest option sets the harness default; call helpers route by the server's
actual mode and never wrap the kit's tools; CI runs the suite in both modes. Rejected (owner): one
contract test file in both modes, which leaves cancellation, retry and upload tests eager-only.
Details: notes.md#d7

### D8 · A generated contracts page

`docs/tool-contracts.md`: model-generated tables, a drift test, written payloads and migration.
Rejected: hand-written tables (drift); growing `docs/tools.md`, the agent guide. Details: notes.md#d8

### D9 · Release v0.2.0, outward steps owner-confirmed

Version `0.2.0` from the end of phase 02 (no typed build reports 0.1.0), `CHANGELOG.md`, tag after
merge. Rejected (owner): `v0.1.0`, which the untyped baseline reports. Details: notes.md#d9

## Assumptions

- No consumer depends on today's untyped contract: mx-knowledge `main` has no adapter for this server (checked 2026-12-12), and no release was ever tagged.
- The fake backend's replies stand for real ones (each is checked against the pinned OpenAPI contract); the owner's live run checks the rest.
- No middleware or response cache runs in this server (grep, notes.md#d1), so the kit's step to flush response caches on upgrade has nothing to do.
- Review depth is `standard`, with no triggers listed: the owner chose it on 2026-12-12, although the change touches the public contract and includes a kit upgrade. R4, R10 and R11 carry the compatibility checks a `rigorous` review would have stressed.

## Risks

- A model drifts from what a tool sends → that success becomes `server_error` when the model refuses a key or a type (the log names the model and the refused keys, never values), or `output_validation_failed` when only a branch clause refuses it. Every reply goes through its model (D3), every edge reply is validated in both modes, mutation checks (R2, R3). An upload's per-file result is recorded after the backend may have acted, so it leaves out a refused key instead of failing.
- A real reply the fake never produced breaks a schema in production → fix forward with a `v0.2.x` that loosens the model (Rollout).
- A newer backend sends a value outside a set the schema enumerates → D5 enumerates only sets the backend client already enforces.
- A client shown only `structuredContent` loses the next action on errors → `error.message` repeats the full text (D6).
- FastMCP 4.3 breaks the kit's hooks → the cap (D1).
- CI runs the suite in both modes on each Python version it tests (3.12, 3.13); after phase 02 it takes ~80 s per mode locally (497 tests; ~67 s before phase 02), and the mode-pinned contract grids run identically in both steps → accepted (D7).

## Rollout & rollback

Phases 01 → 02 → 03; the owner runs the live check, merges and tags `v0.2.0` for mx-knowledge#9.
No stored state changes. Redeploy HTTP when no upload is in flight (a restart drops open links).
A schema that rejects real replies is fixed forward in `v0.2.x`. Before mx-knowledge adopts it,
rollback is a revert; after, clients re-pin the last good `v0.2.x` (no untyped release exists).

## Open questions

- None: the owner answered four on 2026-12-12 (D6, D7, D9, notes.md#live).

## Impact

- Packages / directories: `src/mx_transcription_mcp/` (`replies.py`, `results.py`, `service.py`, `features/`, `tasks/`, `files/`), `tests/`, `docs/`, `scripts/`, `README.md`, `CHANGELOG.md`, `pyproject.toml`, `uv.lock`, `.github/workflows/ci.yml`.
- Data: none.
- Jobs / APIs: every tool's advertised metadata and error results; upload routes keep a file's result when its model refuses a key (I27); download routes unchanged.

## Links

- Issue #1: audit and enforce typed output schemas and structured response contracts.
- mcp-service-kit `docs/CONTRACT.md` at v0.4.0 (the release of geosp/mcp-service-kit#3): the tool contract, client recipe, error shape and upgrade steps from 0.3 followed here.
- geosp/scanscribe-mcp#18 (PR #20, ADR-0008): the reference provider's typed contracts, same mechanism (D2, D3, D6).
- geosp/mx-knowledge#9: the consumer that will pin `v0.2.0`; out of scope here.

## Phases

| Phase | Title | Delivers | Status | Tasks |
| --- | --- | --- | --- | --- |
| 01 | Adopt kit v0.4.0 in both discovery modes | R11, R14 | done | 5/5 |
| 02 | Typed replies, error codes, contract tests | R1–R10 | in-progress | 11/11 |
| 03 | Contract client, docs and release | R12, R13, R15 | approved | 0/6 |

## Decision log

<!-- One dated line per change made after approval. -->
- 2026-12-12 · phase 02 impl-review round 1: R3 now says a transport's branch is its own open schema, so the model, not the schema, refuses another transport's key (I29; wording, required behavior unchanged, matches D4); Summary and Risks say a model refusal gives `server_error` with the refused keys logged (I34); Risks has the measured CI time (I48); R10's scenario says a search by name doesn't return the hidden tool, not that it returns nothing, which the kit can't give (I39).
