# Baseline status

Status of the first functional baseline of mx-transcription-mcp, as of 2026-12-10.

## Summary

mx-transcription-mcp is a stateless MCP server that exposes mx-transcription to AI agents through
ten task-oriented tools, over stdio and Streamable HTTP. It depends on the backend only through its
REST and SSE API. It follows mx-tts-mcp's architecture: tools in `features/`, operations in
`tasks/`, the backend client in `backend/`, files and links in `files/`, built on mcp-service-kit.
See [architecture.md](architecture.md).

What works, verified against a real mx-transcription stack:

- capability discovery, including the engine's live languages and options;
- submission of audio and video, from a local path over stdio and through upload links over HTTP;
- idempotent re-calls that return the same job, through the server's scan and through the
  backend's own replay;
- refusals before any upload for unsupported requests;
- bounded waits over SSE, with resumable refs;
- transcripts in bounded pieces with cursors, rebuilding the backend's text exactly;
- artifacts as verified saved files (stdio) or download links with ranges (HTTP);
- cancellation, failures with categories and next actions;
- tokens, scopes, loopback binding, Host/Origin checks and file confinement;
- a container image and a compose file.

## References and the pinned contract

| Repository | Commit |
|---|---|
| mx-transcription (backend) | `7b50f16c5fb8ffc019aca9248f4473eb7cd59117` |
| mx-tts-mcp (architecture) | `fa2fd6ca9c1d8c3c88d2fa84e4a203a154314ba3` |
| mcp-service-kit (framework) | tag `v0.3.0` = `8db0ecbf8064edce11dcaa78dc2407a6336a9d78` |
| mx-knowledge (boundary only) | `8acf2d511735786721d5c852ba0fbea208f6f122` |

Pinned contract: `tests/contract/openapi.json`, a byte copy of mx-transcription's
`docs/openapi.json` at `7b50f16`, SHA-256
`a4017a4cb369f291524aca1fb46422a104c6064b56f849bb2a773f1cbdd8def0`.

## Adapted and new

From mx-tts-mcp, adapted with provenance notes in each file: the server, service, configuration,
auth and token CLI, results, the backend client, errors, SSE waits, streaming transfer, path rules,
link registries, transfer routes, the Dockerfile and compose, and the test fixtures and patterns.
New: the capability gate, idempotent submission (key derivation, scan, resubmission chain), bounded
transcript reading, the backend models, and the stateful fake mx-transcription. Left out: the
whole speech-synthesis domain, elicitation-based approval, the second contract pin, CI and repository
automation. Details: [reference-extraction.md](reference-extraction.md).

## Tools, scopes and limits

| Tool | Scope | Limits |
|---|---|---|
| `describe_backend` | read | |
| `transcribe_media` | write | `wait_s` ≤ 60; 1 to 10 file names per link; the backend's byte limit; scan of the newest 200 jobs |
| `get_work_status` | read | `wait_s` ≤ 60, returns within about `wait_s` + 1 s |
| `list_transcriptions` | read | ≤ 50 per call |
| `get_transcript` | read | ≤ 200 segments (≤ 50 with words); 200 to 20,000 characters, default 6,000 |
| `get_artifact` | read | Files only; downloads verified by size and SHA-256 |
| `check_upload` | read | HTTP only; results kept 24 h; only for the client that made the link |
| `cancel_transcription` | write | `wait_s` ≤ 60 |
| `delete_transcription` | delete | Off by default; `confirm_ref` must repeat the ref |
| `configure_engines` | admin | Off by default; needs the backend admin key |

Upload and download links last 900 s by default; 5 open upload links per client, 20 in all.
Details: [tools.md](tools.md).

## Tests executed

All commands were run on 2026-12-10 in this repository with Python 3.12.15, after the follow-up
changes below, and again in a separate environment with Python 3.13.17 (the CI matrix), with the
same results.

| Command | Result |
|---|---|
| `uv run pytest -q` | **271 passed** in about 33 s, none skipped |
| `uv run ruff check` | All checks passed |
| `uv run ruff format --check` | 76 files already formatted |
| `uv run mypy` (strict: `src/`, `tests/`, `docs/demos/`) | No issues in 65 source files |

| File | Tests | Covers |
|---|---|---|
| `test_contract.py` | 46 | Pin SHA-256; every client route is in the pin; built URLs keep their route; submission fields, the engines patch and the key length validate against the pinned schemas; every fake reply over every route and status validates; fields-after-file refused |
| `test_tools.py` | 58 | Every tool over stdio: catalog and annotations; idempotent re-calls (scan and backend replay); equivalent spellings converge; lost replies and gateway errors resent; refusals before upload (10 request cases, engines, files, paths); resubmission; status of every state; refs; listing; transcript pieces, exact text rebuild, long segments, ranges, words, cursors; artifacts with overwrite, `save_as` confinement, corrupt downloads; cancel; delete; configure |
| `test_sse.py` | 7 | Under uvicorn: SSE to completion with progress notifications; the wait bound; polling fallback on a broken stream; deletion while waiting; failure next actions; cancel with a wait; the `wait_s` cap |
| `test_backend_client.py` | 40 | Key in the Authorization header only; read retries (at most two); writes resent only when never connected; one attempt per submission; every backend code's category; every documented code mapped; off-contract and HTML replies; missing routes; scrubbing; the admin key only on the patch |
| `test_http.py` | 42 | Start-up refusals; wrong, missing and revoked tokens; scopes direct and through dynamic `call_tool` and search; `--no-auth`; Host and Origin; upload links (binding, single use, several files, names, expiry, other clients, limits by length and by counting, empty bodies, backend refusals, lost-reply settlement, a 48 MiB upload under a 16 MiB memory peak); download links with Range; every tool over HTTP; no secrets in replies or logs |
| `test_spool.py` | 11 | Spooled uploads: the same file through two links is one job sent once; without the scan the key still converges; a lost reply resent from the file; a never-answered upload settled by `check_upload` and found by a new link; failed jobs returned unless `resubmit`; the limit while spooling keeps the name open; empty bodies; a 48 MiB upload under a 16 MiB peak; spool files 0600 and removed on success and failure; start-up refusal for a missing folder; off by default |
| `test_http_process.py` | 2 | The real server process: loopback bind, curl upload and download, access log off; a refused start exits non-zero |
| `test_guards.py` | 8 | Import guard (and that it catches a stand-in); no heavy dependency declared; secrets and transcript text out of replies and logs; stdout carries only MCP over stdio |
| `test_tool_discovery.py` | 12 | Dynamic discovery: the advertised interface, guidance, search finds each task's tool, proxied calls equal direct ones, reserved names |
| `test_links_and_tokens.py`, `test_config_paths_refs.py` | 45 | Link registries, token file reload and revocation, scope checks, the token CLI; configuration defaults; path confinement; strict refs |

Every test runs against the fake backend (in process, or under uvicorn for anything that
streams). The fake answers like the pin, and every JSON reply it makes in any test is validated
against the pinned schema at teardown.

## Real-backend validation

Run on 2026-12-10 against the local mx-transcription stack (`7b50f16`, faster-whisper on CPU, API
at `http://127.0.0.1:8020`), with the key read from the stack's `deploy/.env` into the environment
only. Media was synthetic speech made with espeak-ng and ffmpeg. The record is
[demos/2026-12-10-real-backend-run.md](demos/2026-12-10-real-backend-run.md), and
[demos/real_backend_demo.py](demos/real_backend_demo.py) reproduces it. **Result: 36 checks, 0
failed.** (Earlier versions of this document said 37; the record has 36.) After the backend fixed
mx-transcription#1, the run was repeated with the queued cancel as a check:
[demos/2026-12-10-real-backend-run-after-fix.md](demos/2026-12-10-real-backend-run-after-fix.md),
38 checks, 0 failed.

| Scenario | Verified on the real stack |
|---|---|
| `describe_backend` | faster-whisper `running`, live capabilities (100 languages, detection, word timestamps, four options) |
| stdio `transcribe_media`, waiting, repeated | 64 s English MP3 completed within `wait_s=60`; the repeat returned the same ref with `reused: true`, `uploads: 0` |
| The backend's replay | A second server with the scan off sent the same bytes and got `Idempotent-Replayed` and the original job |
| HTTP upload link and `check_upload` | WebM uploaded with the link's curl command, completed; `check_upload` again gave the same ref; a second PUT to the used link got 404 |
| Language detection; explicit language with word timestamps | English detected; a Spanish WAV with `language="es"` returned segments with word timings |
| Video | MP4 (stdio) and WebM (HTTP) completed, `has_video: true` |
| `get_transcript` paging and time range | 3 text pieces of ≤ 400 characters joined to exactly the backend's 979-character text; segments 4 at a time with a cursor; a 20 to 35 s range returned only overlapping segments (also over HTTP) |
| `get_artifact` SRT and VTT, both transports | Saved files and downloads matched the backend's listed size and SHA-256; Range requests returned 206; an existing file was not overwritten |
| Cancellation | A 43-minute file cancelled while transcribing (13%) ended `cancelled`; `get_transcript` then gave `[not_ready]`. After the backend fix, a job cancelled right after submitting, while queued, ended `cancelled` too |
| Failures | A non-media file: `[invalid]` with the `unsupported_media` next action (stdio), and with its code in `check_upload` (HTTP); an unsupported language and an out-of-range option refused before upload; a path outside the roots and a local path over HTTP refused; a read-only token could not submit |
| Admin | A no-op `configure_engines` with the admin key; `delete_transcription` of the demo's own cancelled jobs |
| Logs | The servers' logs held no key, token, link, file name or transcript text |

Observed on the real backend, and handled correctly by the server:

- **A cancel accepted while the job was still `queued` didn't stop it** at `7b50f16`. `POST
  .../cancel` answered 202 with `cancel_requested: true`, but the job then ran through preparing
  and transcribing and completed (about 15 s for an 8.5-minute file), in both the demo and a direct
  API probe. The server reported what happened ("finished before the cancellation reached it").
  Filed as [mx-transcription#1](https://github.com/geosp/mx-transcription/issues/1); **fixed** in
  `8c229eb` (merged as `dc9c5b2`). With the stack's two workers rebuilt from it, three direct
  probes cancelled right after submitting all ended `cancelled` within 0.4 s (two had already
  reached `running/preparing`, the case the bug lost), as did the same through this server over
  stdio and in the repeated demo.
- **A cancel during transcribing stops at the engine's next checkpoint**, so how long it takes
  depends on where it lands: 3.5 s before the fix, then 7.1 s, 7.1 s and 2.9 s in three runs after
  it, each stopping near 59 to 63% of an 8.5-minute file. The fix doesn't touch this; it is the
  backend's documented best-effort cancellation.
- After a job is deleted, the same Idempotency-Key makes a new job rather than an error.

Behaviour tested only against the fake: lost replies and gateway errors during submission and
upload (and their settlement by `check_upload`), corrupt downloads, engine `disabled` and
`unavailable` states, job failure codes other than media errors, SSE stream breaks, deletion during
a wait, and `idempotency_conflict`.

The run left four completed demo transcriptions on the stack (lighthouse.mp3, mercado.wav,
mercado.mp4, lighthouse.webm). It deleted the cancelled ones and a compose-check job it had made.

## Deployment verification

On 2026-12-10: `docker build` succeeded. `docker compose` (a separate project name, port 18330)
started the container on the backend's network. Verified:

- the port is published on `127.0.0.1` only;
- the process runs as an unprivileged user (uid 1000);
- the image holds none of the guarded ML, workflow, database or media packages;
- dynamic discovery and `describe_backend` work against `http://api:8000`;
- an upload through a link reached the backend, completed, and its download matched its SHA-256;
- a token file replaced after start-up was honoured without a restart;
- the container log held no key or token.

The test container and image were removed afterwards.

## Changes after the baseline

Made on 2026-12-10, at the owner's request, after the baseline commit:

- **The cancellation report** was filed as
  [mx-transcription#1](https://github.com/geosp/mx-transcription/issues/1), fixed by the backend in
  `8c229eb`, and verified here after the stack's `cpu-worker` and `stt-worker` were rebuilt from it
  (the API, databases and Temporal were not touched). The demo's queued cancel is now a check, and
  the resubmit hint for a cancelled job no longer calls it "failed".
- **Upload spooling**, off by default (`MX_TRANSCRIPTION_MCP_SPOOL_UPLOADS`): over HTTP each upload
  is saved to a private temporary file and hashed, then found or submitted like a local file, so
  the same file through any link converges on one job ([decision-log.md D6](decision-log.md)).
  Tested against the fake (`test_spool.py`). Against the real stack, the demo's `lighthouse.mp3`
  uploaded through two new links under two names returned its existing transcription both times
  (`reused`, nothing sent to the backend, the job count unchanged), the spool folder was empty
  afterwards, and the server log held neither the file names nor the token. A new file through a
  spooled link was not tried against the real stack; its submission path is the stdio one, which
  was.
- **mypy strict now covers the tests and the demo driver.** The 20 errors it found were typing
  gaps in the tests; one was a test that replaced `asyncio.sleep` for the whole process, now
  replaced by patching the backoff delays.
- **A CI workflow** (`.github/workflows/ci.yml`) and a gitleaks configuration (`.gitleaks.toml`).
  Actions are pinned by commit. Run locally: actionlint (with shellcheck) on the workflow,
  gitleaks 8.30.1 on every tracked and new file (no leaks), the image build and its two checks,
  and the check job under Python 3.13. It has not run on GitHub.

## Known limitations and technical debt

- **HTTP idempotency is per link unless spooling is on.** Streamed (the default), the upload's hash
  is known only after it has gone through, so a new link with a new upload of the same file makes
  a new job; within a link, lost replies are settled and names can't be reused. With
  `MX_TRANSCRIPTION_MCP_SPOOL_UPLOADS=true` the same file through any link is one job, at the cost
  of disk on the MCP host ([decision-log.md D6](decision-log.md)). Spooling is tested against the
  fake backend only.
- **The reuse scan is bounded** to the newest 200 jobs. Beyond that, the backend's replay still
  returns the same job, but only after a second upload.
- **Shared visibility.** One backend key for all clients; every client sees every transcription.
  The backend has no per-user isolation.
- **Links are in memory.** A restart drops open links and upload results; several replicas would
  need sticky routing or a shared store.
- **Cursors are not signed.** They are validated strictly and bound to their transcription;
  forging one can only select another piece of a transcript the caller can already read.
- **SSE events that don't parse are skipped** rather than reported as `backend_incompatible`; the
  wait then relies on later events or polling.
- An unknown backend error code maps to `conflict`, with the backend's detail.
- CI is written (`.github/workflows/ci.yml`: ruff, format, strict mypy, pytest on 3.12 and 3.13,
  gitleaks over the whole history, a container build) but has never run on GitHub: the
  repository has no remote yet. Its steps were run locally (below). No container image scan or
  contract-drift check yet.
- No rate limiting beyond the link caps; the token file is scanned linearly on each request (fine
  for tens of tokens).
- The demo driver depends on local media and a running stack; it is not part of the test suite.

## Remaining security concerns

- Link URLs are bearer credentials for one upload or download: whoever has one can use it until it
  is used or expires. They are shown to the agent and the user by design; the reverse proxy must
  not log paths.
- The backend key and admin key reach the process as environment variables; in stdio clients they
  sit in the client's configuration file.
- Deletion and engine configuration affect every client; they are off by default and scoped.
- TLS is the reverse proxy's job; the server itself speaks plain HTTP on loopback.

## Backend change requests for mx-transcription

1. ~~**Honour a cancel that arrives while the job is queued.**~~ Done: filed as
   [mx-transcription#1](https://github.com/geosp/mx-transcription/issues/1) and fixed in
   `8c229eb`, verified against the rebuilt stack (above).
2. **Filter the job list by source SHA-256** (for example `GET /api/v1/transcriptions?source_sha256=`).
   The reuse check and `check_upload`'s settlement would then be exact and cheap instead of a
   bounded scan.
3. **Let a client learn an Idempotency-Key's outcome before sending the body.** For example, a
   lookup by key, or answering a known key before reading the upload. A repeated call with a large
   file would then not upload it again.
4. **Per-client isolation** (a `submitted_by` filter or scoped keys), if the service is to be shared
   beyond one trusted group.

## Recommended areas for formal implementation planning

1. HTTP upload convergence without disk on the MCP host (client-side hashing with backend
   request 3); whether spooling should become the default.
2. CI additions: a container image scan, and a contract-drift check against the backend's
   `openapi.json`.
3. Multi-instance HTTP deployment: a shared link store, or sticky routing.
4. Per-user isolation and identity (OIDC through the kit's auth hook), together with backend
   request 4.
5. Real-backend tests in CI (a smoke run of the demo driver against a disposable stack).
6. Observability: metrics for waits, uploads and backend errors.

## Reference projects unchanged

Checked with `git status` at the end of the work: mx-transcription (`7b50f16`, clean), mx-knowledge
(`8acf2d5`, clean), mxwhisper (`00d5f45`, clean), skill-central (`7cee257`, clean), the read-only
mx-tts-mcp clone (`fa2fd6c`, clean), and mcp-service-kit (`8db0ecb`, `v0.3.0`) with only the three
untracked items it already had before this work (`.kilo/`,
`docs/progressive-tool-discovery-review.md`, `plans/`). No commits, branches or pull requests
were made in any of them, and nothing was pushed anywhere. One GitHub issue was opened in
mx-transcription at the owner's request (the cancellation report above). Later, the backend's owner fixed
it and moved that checkout to `8c229eb` (clean); its `docs/openapi.json` is unchanged from the
pin. At the owner's request, the stack's `cpu-worker` and `stt-worker` images were then rebuilt from
that checkout and the two containers restarted, to verify the fix; nothing in the repository was
changed. The mx-transcription stack's
data changed only through its API during validation, as listed above.

No formal implementation planning, design review or implementation review skill was invoked.

## Acceptance criteria

| # | Criterion | Status |
|---|---|---|
| 1 | Runs over stdio and Streamable HTTP; backend only through its REST API | Met (tests, real stack, container) |
| 2 | Capability discovery | Met |
| 3 | Audio and video, stdio and upload links | Met |
| 4 | Re-calls after a lost reply or timeout return the same job | Met over stdio (real and fake); over HTTP within a link by default, across links with spooling on (fake; see limitations) |
| 5 | Unsupported requests refused before upload | Met |
| 6 | Bounded waits; work resumed from refs | Met |
| 7 | Bounded transcript pieces with cursors | Met |
| 8 | Artifacts as files or links, never inline | Met |
| 9 | Errors and failures as categories with next actions | Met |
| 10 | HTTP auth, scopes, loopback, Host/Origin, file confinement enforced and tested | Met |
| 11 | Secrets and transcript content out of logs and errors | Met |
| 12 | Client and fake validated against the pinned contract | Met |
| 13 | No ML, workflow, database or media library | Met (import guard and image check) |
| 14 | Full flow validated against a real stack | Met (36 checks, 0 failed; 38 after the backend's cancellation fix) |
| 15 | No reference project modified | Met |
| 16 | No formal implementation or review skills invoked | Met |
