# Architecture

mx-transcription-mcp is a stateless MCP server that lets AI agents use mx-transcription, a
self-hosted transcription backend, through task-oriented tools. It runs over stdio (a local client
launches it) or Streamable HTTP (a remote client connects with a token). It holds no database and
no queue: every fact it reports comes from the backend, so a ref from one session works in any
other, and a restart loses nothing but open upload and download links.

```text
 agent ──MCP──▶ server.py (mcp-service-kit, fastmcp)
                  │  instructions, auth provider, fail-closed start-up, Host/Origin checks
                  ▼
                service.py ── features/<tool>/tool.py   (one tool each: arguments, scope, reply)
                  │                 │
                  │                 ▼
                  │             tasks/                  (what a tool does; no MCP types)
                  │               discovery · transcribe · status · transcripts · artifacts · admin · refs
                  │                 │
                  ▼                 ▼
                files/            backend/              (HTTP to mx-transcription only)
                  paths · links     client · models · errors · sse · transfer
                  transfer_routes ──┘
                                    │  REST + SSE, Bearer key
                                    ▼
                              mx-transcription API (7b50f16)
```

## Layers

| Layer | Knows | Never knows |
|---|---|---|
| `server.py` | The kit, transports, auth provider, instructions, HTTP security | Backend routes |
| `service.py` | Tool registration, scope decorator, backend sessions, link registries | Tool logic |
| `features/*/tool.py` | One tool's arguments, annotations, scope and reply text | HTTP |
| `tasks/` | What each operation does against the backend, in backend terms | MCP types |
| `backend/` | mx-transcription's routes, models, error codes, SSE and multipart | Tools or MCP |
| `files/` | Local path rules, link tokens, the upload and download routes | Tool replies |

`replies.py` holds a model for every reply, and each tool advertises its model's schema as its
`outputSchema`. `results.py` turns task results and errors into MCP replies: `reply()` checks a
reply's fields against its model and adds a `message` ending in a next action; a failure becomes
an `isError` result with `[category]` text and the error envelope (`error.code` is the category,
or `server_error`). The kit validates every success against its schema before sending it.
[tool-contracts.md](tool-contracts.md) is that contract, written for programs.

## Backend client

- **Routes.** A route table names every call; path values are escaped and dot-only values refused,
  so no value changes which route a request reaches.
- **Deadlines.** Each call has a connect timeout and a request deadline; streams have an idle
  timeout instead.
- **Retries.** Reads are retried at most twice, on transport errors and uncoded 502/503/504. Writes
  are resent only when the connection never opened. A submission is one streamed attempt; the task
  layer may resend it with the same Idempotency-Key, which makes that safe.
- **Contract check.** Every 2xx body is validated against the models; a mismatch is
  `backend_incompatible`, not a crash.
- **Errors.** Every backend error code maps to one category (`backend/errors.py`); details are
  scrubbed of URLs and host:port pairs and cut to 500 characters. A write with no answer is
  `outcome_unknown`.
- **Keys.** The backend key goes only in the `Authorization` header. The admin key is used only on
  `PATCH /api/v1/engines`, and only when admin tools are on.

## Submitting a file

The backend requires the multipart fields before the file part, fingerprints a submission as
`{engine, formats, language, options, source sha256, word_timestamps}` after normalization, and
answers a repeated Idempotency-Key with the original job, but only after the whole upload has
arrived. So, over stdio:

1. Check the request against the engine's live capabilities (`tasks/discovery.py`), the name's
   extension and the byte limit. A refusal sends nothing.
2. Hash the file.
3. Scan the newest jobs for one with the same source hash and normalized fields; reuse it if found.
   This avoids a second upload, which a replay alone would not.
4. Stream the file, fields first, with the key `mxtm1-` + SHA-256(fingerprint material). Resend on
   no answer, up to three attempts.
5. Wait up to `wait_s` for the result.

Over HTTP, by default, the bytes come from the user's upload and stream straight through, so the
key is derived from the link, the file name and the request instead, and `check_upload` settles a
lost reply by the streamed hash. With `MX_TRANSCRIPTION_MCP_SPOOL_UPLOADS=true` the upload is first
saved to a private temporary file and hashed, and then follows steps 3 to 4 exactly as a local
file does (`tasks/transcribe.py::find_or_submit`), so the same file through any link is one job.

## Submitting a link

`transcribe_url` never fetches anything: `tasks/transcribe_url.py` checks the link's shape (http
or https, no credentials, 2048 characters or fewer), then the backend's `url_ingestion`
capability, before the engine checks, and `POST`s `from-url` with a key built by the same key
function a file uses, over the trimmed link plus the fingerprinted fields. The reuse scan matches
an earlier job's `source.url` exactly, and the resend and resubmit-chain loops are shared with
the file path (`tasks/transcribe.py`), so a lost reply converges the same way. A link never
reaches a log line, and replies show it as given, to every client.

## Bounded output

Transcripts come in pieces: at most 200 segments (50 with word timings) and at most 20,000
characters per reply, default 6,000. Cursors are opaque, versioned, bound to one transcription and
validated strictly. Text pieces join to exactly the backend's transcript text. Artifacts are
never returned inline: a saved file over stdio, a link over HTTP.

## Waiting

`backend/sse.py` follows `GET .../events` (`snapshot`, `update`, `deleted`, keepalives) inside an
`asyncio.timeout` of `wait_s` (60 s at most); if the stream fails or closes early it polls every
2 s. The wait returns within about `wait_s` + 1 s with `waited_out: true` when time runs out.

## Security controls

Each control is enforced in this server's code and pinned by at least one test.

| Control | Where | Test |
|---|---|---|
| HTTP needs a token file; start-up fails closed without it, with a malformed one, or without a public base URL | `server.py::validate_configuration` | `test_http.py::test_http_start_up_refusals`, `test_a_bad_token_file_refuses_start_up`; `test_http_process.py::test_a_refused_start_exits_non_zero` |
| Tokens are stored as SHA-256 hashes, compared in constant time, re-read when the file changes, all revoked when it is deleted or broken | `auth.py::TokenFile` | `test_links_and_tokens.py::test_token_file_lookup_reload_and_revoke`, `test_bad_token_files_are_refused`; `test_http.py::test_a_revoked_token_stops_working` |
| Wrong or missing token: 401 | fastmcp with `ScopedTokenVerifier` | `test_http.py::test_a_wrong_token_is_refused` |
| Each tool needs its scope (`read`, `write`, `delete`, `admin`), checked by the server, also through dynamic `call_tool` and search | `service.py::ServiceContext.tool`, `auth.py::scope_check` | `test_http.py::test_tools_need_their_scope`, `test_scopes_hold_through_dynamic_call_tool`, `test_a_reader_can_read_and_a_writer_can_write`; `test_links_and_tokens.py::test_scope_check_and_no_auth` |
| `--no-auth` serves only read tools, only on loopback | `server.py`, `auth.py::scope_check` | `test_http.py::test_no_auth_serves_only_read_tools`, `test_http_start_up_refusals` |
| Loopback binding by default | `config.py::ServerConfig` | `test_config_paths_refs.py::test_server_binds_loopback_by_default`; `test_http_process.py::test_loopback_bind_and_curl_transfers` |
| Host and Origin checks (DNS rebinding) | `server.py::http_security` | `test_http.py::test_foreign_host_and_origin_are_refused` |
| Delete and admin tools off by default; delete needs the ref repeated | `config.py`, `tasks/admin.py` | `test_config_paths_refs.py::test_safe_defaults`; `test_tools.py::test_delete_and_admin_tools_appear_only_when_enabled`, `test_delete_needs_the_ref_repeated` |
| Over HTTP, no local path is read | `service.py::refuse_local_path` | `test_http.py::test_a_file_through_an_upload_link`, `test_downloads_through_links` |
| stdio reads only inside file roots: no relative paths, `..` or symlink escapes | `files/paths.py::resolve_input` | `test_config_paths_refs.py::test_input_paths_stay_inside_roots`; `test_tools.py::test_files_are_checked_before_any_upload` |
| stdio writes only under the output folder, never replacing a file without `overwrite` | `files/paths.py::resolve_output`, `backend/transfer.py` | `test_config_paths_refs.py::test_output_names_stay_inside_output_dir`; `test_tools.py::test_save_an_artifact_and_refuse_to_overwrite`, `test_save_as_stays_in_the_output_folder` |
| A download is kept only if its size and SHA-256 match the backend's listing | `backend/transfer.py::download_to` | `test_tools.py::test_a_corrupt_download_is_not_kept` |
| Upload links: bound names, single use, expiry, per-client and total caps, other clients can't read results | `files/links.py` | `test_links_and_tokens.py::test_upload_links_expire_get_used_up_and_keep_results`, `test_upload_link_caps`; `test_http.py::test_a_file_through_an_upload_link`, `test_an_expired_link_takes_nothing`, `test_another_clients_upload_is_invisible` |
| Upload size limit by Content-Length and by counting streamed bytes; memory stays bounded | `files/transfer_routes.py`, `backend/transfer.py` | `test_http.py::test_uploads_stop_at_the_backends_limit`, `test_a_large_upload_streams_in_bounded_memory`; `test_spool.py::test_spooled_uploads_stop_at_the_limit_and_keep_the_name`, `test_a_large_spooled_upload_stays_in_bounded_memory` |
| Spooled uploads (off by default): files created 0600 with `O_EXCL`, deleted when the request ends or fails, never named in logs; a missing spool folder fails start-up | `files/transfer_routes.py::spool_body`, `server.py::validate_configuration` | `test_spool.py::test_spool_files_are_private_and_removed_on_failure`, `test_the_same_file_through_two_links_is_one_job`, `test_a_missing_spool_dir_refuses_start_up`, `test_spooling_is_off_by_default` |
| Unsafe upload names refused | `files/links.py::check_upload_name`, `tasks/discovery.py::check_media_name` | `test_links_and_tokens.py::test_plain_names_only`; `test_http.py::test_unsafe_or_unsupported_names_are_refused` |
| Link tokens kept only as hashes, in memory | `files/links.py` | `test_links_and_tokens.py::test_tokens_are_never_kept_in_clear` |
| Download links expire and are bound to their file name; Range passes through | `files/links.py`, `files/transfer_routes.py` | `test_links_and_tokens.py::test_download_links_expire`; `test_http.py::test_downloads_through_links`, `test_an_expired_link_takes_nothing` |
| Access log off; logs carry ids, refs, statuses, sizes and durations only; httpx and httpcore stay at WARNING | `server.py` | `test_http_process.py::test_loopback_bind_and_curl_transfers`; `test_http.py::test_no_secret_in_replies_or_logs`; `test_guards.py::test_secrets_and_user_content_stay_out` |
| Keys, tokens and transcript content kept out of replies, errors and logs; backend details scrubbed | `backend/errors.py::scrub`, `config.py` (SecretStr) | `test_http.py::test_no_secret_in_replies_or_logs`; `test_guards.py::test_secrets_and_user_content_stay_out`; `test_backend_client.py::test_details_are_scrubbed_and_bounded`; `test_config_paths_refs.py::test_config_reads_environment` |
| The backend key only in the Authorization header; the admin key only on the engines patch | `backend/client.py` | `test_backend_client.py::test_the_key_goes_only_in_the_authorization_header`, `test_the_admin_key_is_used_only_for_the_engines_patch`, `test_without_an_admin_key_the_patch_is_not_sent` |
| stdout carries only MCP over stdio | kit, `server.py` | `test_guards.py::test_stdout_carries_only_mcp` |
| No ML, workflow, database or media library, and no `mx_transcription` import | `pyproject.toml` | `test_guards.py::test_no_heavy_imports`, `test_the_package_declares_no_heavy_dependency` |
| Replies that don't match the contract are refused | `backend/client.py::parse_reply` | `test_backend_client.py::test_a_reply_off_contract_is_backend_incompatible`, `test_html_from_a_proxy_is_backend_incompatible` |

### Shared visibility

The backend has one service key and no per-user isolation, and this server uses one key for all
its clients. Every client with `read` sees every transcription, including other clients'; every
client with `write` can cancel any of them; `delete` removes them for everyone. Scopes limit what a
token may do, not whose work it sees. Upload links and their results are the only per-client state.

## Deployment shape

The container runs as an unprivileged user and binds `0.0.0.0:8330` inside; compose publishes it on
the host's `127.0.0.1` only and joins the mx-transcription stack's `backend` network to reach
`http://api:8000`. The token file's folder is mounted read-only. Remote clients go through a TLS
reverse proxy, whose address is `MX_TRANSCRIPTION_MCP_PUBLIC_BASE_URL`.
