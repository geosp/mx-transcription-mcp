# Deployment

The server ships as a container that runs beside an mx-transcription stack and serves Streamable
HTTP. It keeps no state, so a restart only drops open upload and download links.

## With Docker Compose

```bash
cp .env.example .env            # fill in the backend key and the public address
mkdir -m 700 secrets
uv run mx-transcription-mcp-token --name <client> --scopes read,write
# put the printed entry in a JSON list in secrets/tokens.json; give the token to the client
docker compose up -d --build
```

`docker-compose.yml`:

- publishes the server on the host's `127.0.0.1:8330` only;
- joins the mx-transcription stack's `backend` network (`mx-transcription_backend`, from its compose
  project name) and reaches the API as `http://api:8000`, so the backend's own port can stay on
  loopback;
- mounts `./secrets` read-only at `/run/mx-transcription-mcp`. It mounts the folder, not the file,
  so that replacing or deleting `tokens.json` on the host reaches the server, which re-reads it:
  tokens are added and revoked without a restart.

The image runs as an unprivileged user, holds no ML, workflow, database or media package, and
uses base images pinned by digest.

Verified on 2026-12-10 against the running mx-transcription stack: build, start, a tool call
through dynamic discovery, an upload through a link into the backend over the Docker network, a
verified download, the port bound to `127.0.0.1` only, a token file replaced after start-up
accepted without a restart, and no key or token in the container's log.

## Remote clients

Put a TLS reverse proxy in front of `127.0.0.1:8330` and set
`MX_TRANSCRIPTION_MCP_PUBLIC_BASE_URL` to its `https://` address. That address is used for upload
and download links, and it is the Host and Origin the server accepts besides loopback. The proxy
must:

- pass `/mcp`, `/uploads/` and `/files/` through, with request bodies streamed, not buffered, and a
  body limit at least the backend's upload limit;
- keep the `Host` header (or set it to the public host);
- not log request paths, because link tokens are in them. The server's own access log is off for
  that reason.

## Settings

Server settings (`MCP_*` come from mcp-service-kit):

| Variable | Default | Meaning |
|---|---|---|
| `MCP_HOST` | `127.0.0.1` (`0.0.0.0` in the image) | Bind address |
| `MCP_PORT` | `3000` (`8330` in the image) | Port |
| `MCP_AUTH_ENABLED` | `true` | `false` is `--no-auth`: read tools only, loopback only |
| `MCP_TOOL_DISCOVERY` | `dynamic` | `eager` advertises every tool up front |

`MX_TRANSCRIPTION_MCP_*`:

| Variable | Default | Meaning |
|---|---|---|
| `BACKEND_URL` | required | mx-transcription base URL |
| `BACKEND_API_KEY` | none | The backend's API key |
| `BACKEND_ADMIN_KEY` | none | The backend's admin key, for `configure_engines` only |
| `FILE_ROOTS` | none | stdio: folders media may be read from |
| `OUTPUT_DIR` | `~/.local/share/mx-transcription-mcp/output` | stdio: where artifacts are saved |
| `ENABLE_ADMIN_TOOLS` | `false` | Register `configure_engines` |
| `ENABLE_DELETE_TOOLS` | `false` | Register `delete_transcription` |
| `TOKENS_FILE` | none (required for HTTP) | The token file |
| `PUBLIC_BASE_URL` | none (required for HTTP) | Where clients reach this server |
| `UPLOAD_LINK_TTL_S` | 900 | Time to start an upload on a link |
| `DOWNLOAD_LINK_TTL_S` | 900 | Download link lifetime |
| `UPLOAD_RESULT_TTL_S` | 86400 | How long `check_upload` remembers results |
| `LINKS_PER_CLIENT` | 5 | Open upload links per client |
| `LINKS_TOTAL` | 20 | Open upload links in all |
| `CONNECT_TIMEOUT_S` | 10 | Backend connect timeout |
| `REQUEST_TIMEOUT_S` | 30 | Backend request deadline |
| `TRANSFER_IDLE_TIMEOUT_S` | 120 | Idle timeout for uploads, downloads and SSE |
| `REUSE_SCAN_LIMIT` | 200 | stdio and spooled uploads: how many recent jobs are scanned for an identical one before uploading (0 to 200; 0 relies on the backend's replay alone) |
| `SPOOL_UPLOADS` | `false` | HTTP: save each upload to a private temporary file and hash it before submitting, so the same file through any link is one job (see [tools.md](tools.md#files-over-http)). Needs free disk for the uploads in flight: up to the backend's byte limit each, at most one per open link (`LINKS_TOTAL`) |
| `SPOOL_DIR` | system temporary folder | HTTP with spooling: an existing folder for those files; start-up fails if it isn't writable. Files are 0600 and deleted when each upload ends |

## The token file

A JSON list of entries `{"name": ..., "sha256": ..., "scopes": [...]}`, written by
`mx-transcription-mcp-token`. Only hashes are stored. Scopes:

| Scope | Allows |
|---|---|
| `read` | `describe_backend`, `get_work_status`, `list_transcriptions`, `get_transcript`, `get_artifact`, `check_upload` |
| `write` | `transcribe_media`, `transcribe_url`, `cancel_transcription` |
| `delete` | `delete_transcription` (when enabled) |
| `admin` | `configure_engines` (when enabled) |

Give most clients `read,write`. The server refuses to start over HTTP without a token file, with
an empty or malformed one, or without `PUBLIC_BASE_URL`. If the file later becomes unreadable,
no token is accepted until it is fixed.

## Operating notes

- **Shared view.** All clients share the backend key and see each other's transcriptions.
- **Logs** carry job ids, refs, statuses, sizes and durations, never keys, tokens, file names,
  links or transcript text.
- **Backend version.** At start-up the server reads `/api/v1/version` and warns if the API is not
  `v1` or the transcript schema not `1.x`. A reply that doesn't match the pinned contract is
  reported to agents as `backend_incompatible`.
- **Rolling out URL ingestion.** Update mx-transcription first (c173370 or later): `transcribe_url`
  reads `url_ingestion` from the backend's capabilities and refuses an older backend, or one with
  links turned off, before sending anything, so a new server beside an old backend is safe. Then
  update this server's stdio checkouts (`git pull && uv sync`): an older checkout simply never
  offers `transcribe_url`, and its file tools work unchanged against the new backend.
