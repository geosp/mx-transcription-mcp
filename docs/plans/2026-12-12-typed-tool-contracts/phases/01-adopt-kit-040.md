---
phase: 1
title: Adopt kit v0.4.0 in both discovery modes
status: impl-reviewed
branch: feat/1-typed-tool-contracts
base: 0461b2e0466e514adeb97e9ed7d057c80a901ef0
delivers: [R11, R14]
design_review: { status: passed, rounds: 1, last: 2026-12-12 }
impl_review: { status: passed, rounds: 1, last: 2026-12-12 }
approved: 2026-12-12
---

# Phase 01 · Adopt kit v0.4.0 in both discovery modes

## Goal

The server runs on mcp-service-kit v0.4.0 with its output validator active, the whole suite
passes in eager and in dynamic discovery locally and in CI, and the kit's upgrade steps are
recorded, all before any tool gains a schema.

## Tasks

### 1. Pin and resolve

- [x] 1.1 Pin `mcp-service-kit` to tag `v0.4.0` (`a90a076`) in `[tool.uv.sources]` with the commit
  in the comment, set `fastmcp>=4.2.6,<4.3`, and refresh `uv.lock` (D1). Verify:
  `uv lock --check` passes; `importlib.metadata.version("mcp-service-kit")` is `0.4.0`; the
  existing suite passes; a grep of `src/` still finds no middleware or cache (notes.md#d1).

### 2. Both discovery modes

- [x] 2.1 Add the `--tool-discovery {eager,dynamic}` pytest option (default `eager`) as the default
  of `make_config` and `http_config`; make `call()` / `call_error()` route by the connected
  server's mode and never wrap the kit's own tools; assert the category in the tests that only
  check that some error happened; pass `MCP_TOOL_DISCOVERY` to the subprocess harnesses, except
  the shipped-default stdout test (D7, notes.md#d7). Verify: a smoke test asserts each harness
  (in-process, HTTP under uvicorn, stdio subprocess, HTTP process) runs in the option's mode and
  fails if the option is ignored; mode-pinned tests pass in both runs.
- [x] 2.2 Run the whole suite in both modes before any schema lands; this is the kit's eager
  pre-check, which here shows the untyped upgrade changes nothing (R14). Verify: both runs green;
  test counts and date recorded in notes.md#d1.
- [x] 2.3 Add a second `pytest -q --tool-discovery dynamic` step to the CI `checks` job (R11).
  Verify: CI green on the PR with both steps listed, on Python 3.12 and 3.13.

### 3. The validator, observed

- [x] 3.1 Show the kit validator works through this server's own `create_mcp_app()`: a test-only
  server built the same way, with one deliberately broken typed tool, returns `isError: true`
  with `error.code == "output_validation_failed"` in both modes, in process and over a stdio
  subprocess; record the `error.details` key holding the rejected payload (D6, R12). Verify: the
  test passes; the key is recorded in notes.md for the client and the docs.
