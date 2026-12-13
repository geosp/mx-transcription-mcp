---
phase: 3
title: Contract client, docs and release
status: impl-reviewed
branch: feat/1-typed-tool-contracts
base: b4809e2fc193acde315ee2fdef407608181736fe
delivers: [R12, R13, R15]
design_review: { status: passed, rounds: 1, last: 2026-12-12 }
impl_review: { status: passed, rounds: 2, last: 2026-12-13 }
approved: 2026-12-12
---

# Phase 03 · Contract client, docs and release

## Goal

A scripted client drives the whole lifecycle with no LLM and no prose parsing, the contracts page
is generated from the code, the owner's live run is recorded, and `v0.2.0` is ready to tag.

## Tasks

### 1. Contract client

- [x] 1.1 Add `docs/demos/2026-12-12-typed-contract-client/contract_client.py` following the kit's
  tested recipe: detect the mode, find each tool by exact name (asserting it comes first), keep its
  schemas, call directly or through `call_tool`, validate successes with `jsonschema`, branch on
  `isError` first and then `error.code`. It submits, waits, reads every piece of both transcript
  modes by cursor, gets an artifact, reads a failed job as a reply, triggers one coded error, and
  on `output_validation_failed` reads the rejected payload from `error.details` instead of
  retrying (R12). Flags pick stdio or HTTP and the mode; secrets come only from the environment;
  its record is redacted as notes.md#live says. Verify: `tests/test_contract_client.py` runs it
  against the fake backend over a stdio subprocess and HTTP, in both modes, and finds no token,
  key or temp path in its output.

### 2. Docs

- [x] 2.1 Add `scripts/gen_contract_docs.py` (and `scripts` to mypy's `files`) and the generated
  part of `docs/tool-contracts.md`: a table per reply model and the code table from `Category`
  plus `server_error`; `tests/test_contract_docs.py` fails on drift (R13, D8). Verify: the test
  passes; editing a field description without regenerating fails it; strict mypy covers the
  script.
- [x] 2.2 Write the rest of `docs/tool-contracts.md`: a representative payload per tool; the error
  envelope, "check `isError` before `error`", and the failures that carry no code;
  `output_validation_failed` handling; artifacts and links per transport; cursors and bounds;
  versioning; upgrading from kit 0.3 and from the untyped provider; fix-forward and rollback. Link
  it from `README.md`, `docs/tools.md` and `docs/architecture.md`; add the D1, D2, D6 decisions to
  `docs/decision-log.md`, numbered after its last entry rather than reusing a number (D8).
  Verify: every relative link resolves.

### 3. Live check (owner-run)

- [ ] 3.1 Add the live runbook and a record template to the demo's `README.md` (stdio and HTTP,
  each in both modes, against the stack in `docs/demos/README.md`); the owner runs it and commits
  the record (notes.md#live). Verify: the record shows every reply validated on both transports
  and in both modes, holds no token, key or local path, and carries the owner's sign-off.

### 4. Release

- [x] 4.1 Add `CHANGELOG.md` for `0.2.0`: the contract, what changes for clients that validate,
  the upgrade notes, fix-forward and rollback (R15, D9). Verify: it links the contracts page and
  its migration section.
- [ ] 4.2 After the owner merges, tag `v0.2.0` and publish a GitHub release whose notes link the
  contracts page and the migration notes, each step on the owner's confirmation (R15, D9).
  Verify: `gh release view v0.2.0` shows the notes on the merge commit.
