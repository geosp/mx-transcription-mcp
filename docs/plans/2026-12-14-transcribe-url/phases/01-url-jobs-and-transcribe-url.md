---
phase: 1
title: URL jobs and transcribe_url
status: in-progress
branch: feat/3-transcribe-url
base: 4acbe49328260e021a028d217b8838d320a4fe03
delivers: [R1, R2, R3, R4, R5, R6, R7, R8, R9, R10, R11, R12, R13, R14, R15, R16, R17, R18]
design_review: { status: passed, rounds: 2, last: 2026-12-14 }
impl_review: { status: passed, rounds: 1, last: 2026-12-14 }
approved: 2026-12-14
---

# Phase 01 · URL jobs and transcribe_url

## Goal

Every tool shows URL jobs, `transcribe_url` submits links through the backend, the docs and the
contract client cover it, the owner's live run is recorded, and `v0.2.1` is ready to tag.

Exact files, names and tests for each task are in [notes.md#brief](../notes.md#brief). The tests
task 0.1 adds are the specification: later tasks never change or delete them
([notes.md › Test rule](../notes.md#test-rule)).

## Tasks

### 0. Tests first

- [x] 0.1 Write the failing tests for R2–R6, R9–R13 and R17, and the `older_backend` helper,
  and commit them on their own. Verify: each new test fails because a tool or fake helper is
  missing, not because of a mistake in the test; every other test passes.

### 1. Backend contract

- [x] 1.1 Move the pin to mx-transcription `c173370` and teach the backend client the `from-url`
  route, nullable source fields, `source.url`, `url_ingestion`, and the `ingestion_disabled` code
  and its next action. Give the fake's capabilities reply `url_ingestion` in the same change. The
  general `backend_incompatible` action keeps `7b50f16`; docs/baseline-status.md stays as a
  record (R5, R6, R8, D3, D4). Verify: tests/test_contract.py, including the two new tests and
  `test_every_documented_error_code_is_mapped`, passes on the new pin.
- [x] 1.2 Fake backend: the `from-url` route and the URL-job helpers task 0.1's tests use; an
  older backend stays the `older_backend` transport, since the fake's replies must match the
  pin (R2–R8). Verify: the fake's teardown validation passes on every new route.

### 2. URL jobs in every tool

- [x] 2.1 Reply models, builders and text lines accept URL jobs: nullable file fields, `url` on
  URL jobs, the `downloading` stage, the two failure codes, `url_ingestion` (or null) in
  `describe_backend`, the link in list lines, and the artifact name fallback (R9–R12, R18, D3,
  D4). Verify: task 0.1's tests for R9–R12 pass on both transports; strict mypy.
- [x] 2.2 Failure guidance by source: the two new codes, link wording for file-worded codes, and
  a resubmit hint naming `transcribe_url` on URL jobs (R13). Verify: task 0.1's R13 tests and
  `test_the_job_failure_codes_listed_are_the_ones_with_next_actions` pass.

### 3. The tool

- [x] 3.1 The submission: the link check, the key, the reuse scan by exact `source.url`, resends
  and the resubmit chain, shared with `transcribe_media`'s code rather than copied; no log line
  holds a link (R1–R4, R7, R8, R17, D2). Verify: task 0.1's R2–R4 and R17 tests pass; the
  existing `transcribe_media`, spooled-upload and `check_upload` tests pass unchanged.
- [x] 3.2 The tool `transcribe_url`: its reply model, scope, annotations, the capability checks
  before the engine checks, waiting, and the visibility warning in its description (R1, R5, R6,
  R16, D1, D4, D5, D6). Verify: task 0.1's R5 and R6 tests pass; new tests cover R1 (a local
  listener that stays unused), R7, R8 and R16, over stdio and HTTP in both modes.
- [x] 3.3 Point agents at it: the instructions, the dynamic-discovery text and its example
  searches, and `transcribe_media` refusing a link before its other checks (R14, R15). Verify:
  in dynamic mode "transcribe a video link" returns `transcribe_url` first; the refusal tests
  pass on both transports.

### 4. Contracts, docs and client

- [x] 4.1 Reply scenarios and fixtures for `transcribe_url` and URL jobs; regenerate
  `docs/tool-contracts.md`, with an example reply and a section on links (R18, D7). Verify:
  tests/test_tool_contracts.py and tests/test_contract_docs.py pass in both modes.
- [x] 4.2 docs/tools.md, the README's tools table, docs/getting-started.md (a link example and
  the visibility warning), docs/architecture.md, docs/deployment.md (the rollout order, stdio
  checkouts included), docs/decision-log.md (D2, D3 and D6 as new entries), the CHANGELOG for
  `0.2.1`, and the version in `pyproject.toml` and `uv.lock` (D6, D7). Verify: every relative
  link resolves; `serverInfo.version` is `0.2.1`; `uv sync --locked` passes.
- [x] 4.3 The contract client gains `--link`: it submits the link, waits, reads the transcript
  and checks that a repeat returns the same ref; CI runs it against the fake backend (R2).
  Verify: tests/test_contract_client.py covers the link steps on both transports in both modes.

### 5. Live check and release

- [ ] 5.1 Live run against the local stack with a public media link, over stdio and HTTP in both
  modes, recorded with the owner's sign-off (notes.md#live). Verify: each run ends with 0 failed
  checks; the leak check finds no token, key or local path.
- [ ] 5.2 After the owner merges, tag `v0.2.1` on the merge commit and publish the release,
  linking the contracts page and the CHANGELOG, on the owner's confirmation (D7). Verify:
  `gh release view v0.2.1` shows the notes on the merge commit.
