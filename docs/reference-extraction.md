# Reference extraction

What this project took from each reference repository, at which commit, and why. Every file adapted
from mx-tts-mcp says so in its docstring or header, with the original path and commit.

## Reference commits

| Repository | Commit or tag | How it was used |
|---|---|---|
| mx-transcription | `7b50f16c5fb8ffc019aca9248f4473eb7cd59117` (`main`) | The backend. Its `docs/openapi.json` is pinned at `tests/contract/openapi.json`. Its API docs, capabilities, formats and media sniffing rules were read so the fake backend answers like it. Reached only over HTTP. |
| mx-tts-mcp | `fa2fd6ca9c1d8c3c88d2fa84e4a203a154314ba3` | The architectural reference. Read from a read-only clone outside this project. |
| mcp-service-kit | tag `v0.3.0` = `8db0ecbf8064edce11dcaa78dc2407a6336a9d78` | The server framework, a dependency pinned by tag in `pyproject.toml` and `uv.lock`. Its `BaseMCPServer`, `BaseService`, `create_main_with_modes` and dynamic tool discovery were read at the tag. |
| mx-knowledge | `8acf2d511735786721d5c852ba0fbea208f6f122` | The domain boundary only: transcripts are handed to it by an agent, never by this server. Nothing was taken from it. |

No reference repository was modified, and nothing in this project imports or runs one. The
mx-transcription stack was only called over its HTTP API during real-backend validation.

## Pinned contract

`tests/contract/openapi.json` is a byte copy of `docs/openapi.json` at mx-transcription
`7b50f16`. Its SHA-256 is
`a4017a4cb369f291524aca1fb46422a104c6064b56f849bb2a773f1cbdd8def0`, which
`tests/test_contract.py::test_pin_is_the_recorded_file` checks.

## From mx-tts-mcp

### Reused (copied with a name change)

| This project | Original | Change |
|---|---|---|
| `src/mx_transcription_mcp/files/paths.py` | `src/mx_tts_mcp/files/paths.py` | The setting's name in messages. The roots and output-folder rules (no `..`, no symlink escape, absolute paths only) apply unchanged. |
| `src/mx_transcription_mcp/token_cli.py` | `src/mx_tts_mcp/token_cli.py` | This server's scopes. |
| `Dockerfile` base images | `Dockerfile` | The same digests for `python:3.12-slim` and uv 0.13.5; a different user, port and token path. |
| `.dockerignore`, most of `.gitignore` | same files | Allow-list for the build context; ignores for secrets and token files. |

### Adapted

| This project | Original | What changed |
|---|---|---|
| `server.py` | `src/mx_tts_mcp/server.py` | Instructions for transcription. The same fail-closed HTTP start-up, `--no-auth` on loopback only, Host/Origin checks and access log off. httpx and httpcore loggers stay at WARNING. |
| `service.py` | `src/mx_tts_mcp/service.py` | `ServiceContext.tool()` scope decorator, upload and download link helpers, feature discovery; the start-up check reads `/api/v1/version`. |
| `config.py` | `src/mx_tts_mcp/config.py` | `MX_TRANSCRIPTION_MCP_*` settings; admin key; reuse-scan limit. |
| `auth.py` | `src/mx_tts_mcp/auth.py` | Scopes `read`, `write`, `admin`, `delete` (no `approve`); this server's tool table. |
| `results.py` | `src/mx_tts_mcp/results.py` | Next actions for mx-transcription's error codes; upload progress. |
| `backend/client.py` | `src/mx_tts_mcp/backend/client.py` | mx-transcription's route table; Bearer key; the admin key only on `PATCH /engines`; one streamed attempt for a submission. The retry rules are unchanged. |
| `backend/errors.py` | `src/mx_tts_mcp/backend/errors.py` | Categories from mx-transcription's codes; `outcome_unknown` for writes without an answer. |
| `backend/sse.py` | `src/mx_tts_mcp/backend/sse.py` | One job kind; `snapshot`, `update`, `deleted`; the polling fallback. |
| `backend/transfer.py` | `src/mx_tts_mcp/backend/transfer.py` | A multipart body streamed fields-first; download verification by size and SHA-256. |
| `tasks/refs.py` | `src/mx_tts_mcp/tasks/refs.py` | One kind, `transcription:<32 hex>`, parsed strictly. |
| `tasks/status.py` | `src/mx_tts_mcp/tasks/status.py` | One job kind; failure codes with next actions. |
| `tasks/artifacts.py`, `tasks/admin.py`, `tasks/times.py`, `tasks/common.py` | same names | Transcription artifacts and engine configuration. |
| `files/links.py`, `files/transfer_routes.py`, `files/upload_page.html` | same names | One operation per link (a transcription request), several files per link, an Idempotency-Key per link and name, `outcome_unknown` settled by hash. |
| `tests/conftest.py`, `tests/contract_helpers.py` and the tests named in their headers | same names | Fixtures and patterns (`LiveServer`, `mcp_client_for`, `call`, `call_error`, `StdioSession`, `non_mcp_lines`), rewritten for this server's tools. |
| `docker-compose.yml`, `.env.example` | same names | Joins the mx-transcription stack's network instead of `host.docker.internal`. |

### New in this project

- `tasks/discovery.py`: the capability gate. It checks the language, word timestamps, formats and
  engine options against the engine's live capabilities before any upload, and mirrors the
  backend's normalization.
- `tasks/transcribe.py`: idempotent submission. The key is derived from the file's SHA-256 and the
  fields the backend fingerprints; a list scan finds an identical job before uploading; resubmission
  after a failure uses a deterministic key chain.
- `tasks/transcripts.py`: bounded transcript reading with cursors (segments, plain text, time
  ranges), where the text pieces rebuild the backend's text exactly.
- `backend/models.py`: models for mx-transcription's replies and the multipart submission fields.
- `tests/fake_backend/app.py`: a stateful fake mx-transcription. Its shape follows mx-tts-mcp's
  fake, but its routes, streaming multipart parser, idempotency, SSE and artifacts are new.

### Left out, and why

| mx-tts-mcp part | Why it is not here |
|---|---|
| Presentations, voices, music, images, narration (`prepare_presentation`, `update_slides`, `start_production`, `register_voice_sample`, `add_music_track`, `add_image_assets`, `synthesize_speech`, `regenerate_narration`, `get_presentation`) and their tasks (`presentations`, `review`, `speech`, `voices`, `media`, `resolve`) | Speech synthesis domain; transcription has none of it. |
| Approval through elicitation (`approve_preview`, approval modes, ADR-0002 and ADR-0006) | Nothing here spends long compute on an unreviewed draft. Deletion instead needs its ref repeated (`confirm_ref`) and is off by default. |
| `list_resources`, `delete_resource` (many kinds) | One kind: `list_transcriptions` and `delete_transcription`. |
| Two contract pins (current and minimum engine, ADR-0007 and ADR-0009) | mx-transcription has one released contract. |
| CI workflows, gitleaks config, `test_ci_gate.py`, `test_docs.py`, `test_docker_files.py`, the efficiency harness | Repository automation was out of scope for this phase (no remote, no CI). Recommended for formal planning. |
| `AGENTS.md`, `CLAUDE.md`, plans and review folders | The brief rules out formal planning and review structure in this phase. |

## From mcp-service-kit (dependency, not copied)

`BaseMCPServer`, `BaseService`, `BaseServerConfig` and `create_main_with_modes` are used as they
are. The kit's default dynamic tool discovery (`search_tools`, `call_tool`, `get_instructions`) is
kept, with `bootstrap_instructions()` overridden to carry the rules that must hold even when a
client never fetches the full instructions. The kit binds `0.0.0.0` by default; `ServerConfig`
overrides that to `127.0.0.1`.

Library behaviour relied on was checked against the installed versions: fastmcp 4.2.8 (`tool(auth=,
annotations=)`, `custom_route`, `http_app(host_origin_protection, allowed_hosts, allowed_origins)`,
`Context.report_progress`, `ToolResult`), httpx 0.29.0 and httpx-sse 0.4.3 (`EventSource`).
`max_request_body_size` in `http_app` applies to the MCP endpoint only, not to custom routes, so
upload links count bytes themselves.
