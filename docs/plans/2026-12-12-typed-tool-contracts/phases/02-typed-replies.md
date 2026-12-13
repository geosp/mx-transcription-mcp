---
phase: 2
title: Typed replies, error codes, contract tests
status: impl-reviewed
branch: feat/1-typed-tool-contracts
base: 4932b30f1127c9407fbed93563a928695f663b6c
delivers: [R1, R2, R3, R4, R5, R6, R7, R8, R9, R10]
design_review: { status: changes-requested, rounds: 1, last: 2026-12-12 }
impl_review: { status: passed, rounds: 1, last: 2026-12-12 }
approved: 2026-12-12
---

# Phase 02 · Typed replies, error codes, contract tests

## Goal

Every service tool advertises a schema from its reply model, every success is unchanged on the
wire and validates against it, every tool failure carries its category (or `server_error`) as
`error.code`, protocol contract tests pin all of it in both modes on every client harness, and
the build reports version `0.2.0`.

## Tasks

### 1. Reply models

- [x] 1.1 Record today's replies before changing anything: text and `structuredContent` of every
  scenario in notes.md#d7 on both transports, normalized as notes.md#d7 lists (ids, tokens,
  times, ports, temp paths), committed as fixtures with a parity test (R4, D3). Verify: the
  parity test passes on unchanged code and fails when one reply key is renamed; no fixture holds
  a username or port.
- [x] 1.2 Add `src/mx_transcription_mcp/replies.py`: a model per reply shape in notes.md#audit,
  a description on every field, enums only per D5, `extra="forbid"`, `int | float` for backend
  numbers, the result summary typed here only, with the backend's `result` left open (D3, D5).
  Add the fake-backend switch for a complete job with `result: null`. Verify: `mypy` clean; a unit
  test checks each model's required and optional keys against the audit table and that an
  undeclared key is refused.
- [x] 1.3 Build every reply through one builder per shape: `tasks/status.py`,
  `tasks/transcripts.py`, `tasks/discovery.py`, `tasks/artifacts.py`, `tasks/admin.py`,
  `service.py`'s link replies, `check_upload`, and the per-file results in
  `files/transfer_routes.py`; the summary text derived from the same instance; dumps with
  `exclude_unset`; a summary value of the wrong type dropped, not raised (D3, D5). Verify: the
  1.1 parity test and the existing suite pass in both modes with their assertions unchanged.

### 2. Declared contracts

- [x] 2.1 Declare `output_schema=` on all ten service tools: the transport's shape for
  `transcribe_media` and `get_artifact`, `if`/`then` clauses that require each per-call branch's
  keys and forbid the others', no `additionalProperties: false` (R1, R3, D2, D4). Verify: eager
  `tools/list` and dynamic `search_tools` entries carry the schemas on both transports; a
  test-only tool returning a wrong-branch reply gets `output_validation_failed` from the kit (or
  apply the fallback in notes.md#d4 and say so).

### 3. Error envelope

- [x] 3.1 Restructure every tool so its whole body, reply building included, runs inside
  `tool_errors`, which records the exception; add `tool_result()` returning the success or the
  error `ToolResult`: `code` = category, `message` = the unchanged text, `details.next_action`,
  `details.backend_code` when set, and `server_error` with its fixed next action for anything else
  (R7, R8, D6). Verify: a test per path (refused ref, backend code, outcome unknown, a body that
  raises, a builder that raises) with no exception text leaked; a grep shows the envelope built
  only in `results.py`.
- [x] 3.2 Show text readers see no difference: the FastMCP client raises the same `ToolError`
  text as before in every existing error test, and job failures stay successes (R9). Verify: the
  existing error tests pass in both modes; a failed-job test asserts `isError: false`.

### 4. Protocol contract tests

- [x] 4.1 Add `tests/test_tool_contracts.py` with one harness over in-process, HTTP (`LiveServer`)
  and stdio-subprocess clients, in both modes (R2, D7). Verify: in every cell the server starts,
  lists its contract and answers `describe_backend`.
- [x] 4.2 Discovery and call parity: a search entry equals the eager entry, `outputSchema`
  included; a proxied result equals a direct one (`content`, `structuredContent`, `isError`,
  `_meta`) for successes and errors, extending `tests/test_tool_discovery.py:84` (R5, R6).
  Verify: green on all transports.
- [x] 4.3 Validate every edge reply in notes.md#d7 against the advertised schema with
  `jsonschema`, optional tools on, uploads spooled and not; a missing key and a wrong-branch key
  must fail (R2, R3). Verify: green; each mutation fails.
- [x] 4.4 Error and access parity: each category's code equal on direct and proxied calls; an
  unknown tool fails both ways without a code; scope, `--no-auth` and enable-flag visibility
  unchanged in both modes, extending `tests/test_http.py:193-212`; `check_upload` absent over
  stdio (R7, R10). Verify: green.

### 5. Version

- [x] 5.1 Set the version to `0.2.0` and refresh `uv.lock` (D9). Verify: a test asserts
  `serverInfo.version` is `0.2.0`; `uv lock --check` passes.
