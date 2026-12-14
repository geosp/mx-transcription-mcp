# Changelog

Notable changes to mx-transcription-mcp, newest first. Version numbers follow the rules in
[docs/tool-contracts.md](docs/tool-contracts.md#versioning).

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
