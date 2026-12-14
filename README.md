# mx-transcription-mcp

An MCP server that lets AI agents use mx-transcription, a self-hosted
speech-to-text backend: check its engines and languages, submit a file or a link the backend
downloads, follow progress, read transcripts in bounded pieces, and get transcript and subtitle
files (JSON, TXT, SRT, VTT).

It is a stateless layer over the backend's REST and SSE API. It never transcribes, never loads a
model, and never summarizes or searches transcripts: the agent does that with the text it reads.

- **Transports:** stdio for a local client (Claude Code, Claude Desktop), Streamable HTTP with
  scoped tokens for remote clients.
- **Safe to retry:** calling `transcribe_media` or `transcribe_url` again with the same input and
  settings returns the same transcription, even after a lost reply or a timeout.
- **Links too:** `transcribe_url` hands a media URL to the backend, which fetches it; this server
  never opens the link.
- **Checked first:** a language, option or feature the engine can't do is refused before any
  upload.
- **Bounded:** transcripts come in pieces with cursors; files are saved (stdio) or linked (HTTP),
  never inlined.

## Quick start (stdio)

```bash
uv sync
claude mcp add mx-transcription \
  -e MX_TRANSCRIPTION_MCP_BACKEND_URL=http://127.0.0.1:8020 \
  -e MX_TRANSCRIPTION_MCP_BACKEND_API_KEY=<key> \
  -e MX_TRANSCRIPTION_MCP_FILE_ROOTS=$HOME/Recordings \
  -- uv --directory $PWD run mx-transcription-mcp
```

Then ask the agent to transcribe a file in `~/Recordings`.

## Tools

| Tool | What it does |
|---|---|
| `describe_backend` | Engines, their state and live capabilities, formats and upload limits |
| `transcribe_media` | Submit a file (stdio: a path; HTTP: an upload link), idempotently, optionally waiting |
| `transcribe_url` | Submit a link the backend downloads (a video or audio URL), idempotently, optionally waiting |
| `get_work_status` | Status, stage and progress, waiting up to 60 s |
| `list_transcriptions` | Recent transcriptions and their refs |
| `get_transcript` | A summary and one bounded piece: segments, text or a time range |
| `get_artifact` | JSON, TXT, SRT or VTT as a saved file (stdio) or a download link (HTTP) |
| `check_upload` | HTTP: what arrived through an upload link, and its refs |
| `cancel_transcription` | Stop queued or running work |
| `delete_transcription` | Off by default: delete a finished transcription |
| `configure_engines` | Off by default: change the enabled and default engines |

## Documentation

- [Getting started](docs/getting-started.md): stdio clients and local HTTP
- [Tools](docs/tools.md): arguments, limits, scopes, errors and next actions
- [Tool contracts](docs/tool-contracts.md): output schemas, error codes, versioning and a tested
  client, for programs that call the tools without an LLM
- [Architecture](docs/architecture.md): layers, the backend client, and the security controls
- [Deployment](docs/deployment.md): the container, tokens, a TLS proxy, settings
- [Decision log](docs/decision-log.md)
- [Changelog](CHANGELOG.md): releases, upgrade notes and rollback
- [Reference extraction](docs/reference-extraction.md): what came from mx-tts-mcp and the kit
- [Baseline status](docs/baseline-status.md): tests, real-backend validation, limitations
- [Demos](docs/demos/README.md): a recorded run against a real stack

## Development

```bash
uv sync
uv run pytest -q            # against a stateful fake backend validated against the pinned contract
uv run pytest -q --tool-discovery dynamic   # the same suite in the shipped discovery mode (CI runs both)
uv run ruff check && uv run ruff format --check
uv run mypy                 # strict, over src, tests, scripts and the demo drivers
uv run python scripts/gen_contract_docs.py  # after changing a reply model: regenerate the contract page
```

CI (`.github/workflows/ci.yml`) runs the same checks on Python 3.12 and 3.13, plus a gitleaks scan
of the whole history and a container build; `ci-ok` is the one check branch protection needs.

The backend contract is pinned at `tests/contract/openapi.json` (mx-transcription `7b50f16`).
