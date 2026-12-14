# Notes · Transcribe a link the backend downloads

## Breakage

What v0.2.0 does against mx-transcription `c173370` once a URL job exists. Checked 2026-12-14.

- The pin moved: `SourceOut.filename`, `size_bytes` and `sha256` became `string | null` (still
  required keys; `url` is an optional key), `Capabilities.url_ingestion` became required, the
  stage description gained `downloading`, and `ErrorCode` gained `ingestion_disabled`, its only
  new value. New route `POST /api/v1/transcriptions/from-url`: 202 new job, 200 replay, 409
  `ingestion_disabled` / `engine_disabled` / `idempotency_conflict`, 422, 503.
- The job failure codes `media_unavailable` and `media_too_large` come from mx-transcription
  `docs/api.md` ("Failure codes in `error.code`"); the pin's `JobErrorOut` doesn't list codes.
- `backend/models.py::Source` requires `filename: str`, `size_bytes: int`, `sha256: str`;
  `Source.model_validate` of a URL job's source raises 3 validation errors, and
  `backend/client.py::parse_reply` turns that into `backend_incompatible` for the whole reply.
- So: `list_transcriptions` fails on any page holding a URL job; `find_identical` catches the
  error and returns `None`, so the reuse scan stops silently; `get_work_status` of a URL job
  fails; `wait_for_job` reads the job first (`backend/sse.py:42`), so a wait on one fails at once.
- The reply models repeat the assumption: `replies.py::JobSource`, `FullJobSource`,
  `TranscriptSource`. `tasks/artifacts.py::default_name` stems `job.source.filename`;
  `features/list_transcriptions/tool.py:48` formats `item['source']['filename']` from a dict.
- A complete URL job has a file name: the fetcher names the download from the media's title
  (`_safe_filename(title, ext)` in mx-transcription `fetchers/yt-dlp/`).

## D2 · The key and the scan

The backend (`api/transcriptions.py` at `c173370`):

- `normalize_submission_url`: strip; 1–2048 characters; scheme `http`/`https`; no username or
  password; a host; refuse a literal private, loopback, link-local, multicast, reserved,
  unspecified or `100.64.0.0/10` address (`422 validation_error`, no job); lowercase the scheme
  and host, drop the fragment.
- `url_fingerprint`: SHA-256 of the canonical JSON of `{engine, formats, language, options,
  url: <normalized>, word_timestamps}`.
- Only the key deduplicates: a known key with the same fingerprint replays the job (200); with
  another fingerprint it is `409 idempotency_conflict`. Without a key, every POST makes a job.
- The job stores `source_url = body.url.strip()[:2048]`: the link as given, not normalized.

This server:

- **The key**: `tasks/transcribe.py::_key("url:" + json{engine, formats, language, options,
  url: url.strip(), word_timestamps})`, sorted keys and compact separators as
  `SubmitFields.fingerprint_material`, plus `\nresubmit-after:<id>` in a chain.
- **No conflict**: the same text gives the same key and the same normalized URL, so the same
  fingerprint. Two spellings give two keys, so two jobs. A later backend normalization change
  could give an old key a new fingerprint, a `409`, as for file keys.
- **The scan**: `find_identical` matching `job.source.url == url.strip()` and
  `SubmitFields.matches(job)`. An active or complete match is returned. A failed or cancelled one
  is returned without `resubmit`; with it, the chain starts from its id.
- **Why the scan**: `find_or_submit` follows at most `RESUBMIT_CHAIN = 3` keys per call. Without
  a scan every call starts at the base key, so after 3 failures it replays the third failure.

## Live

The live run extends #1's runbook (`docs/demos/2026-12-12-typed-contract-client/README.md`):
the contract client gains `--link <url>`, submits it with `transcribe_url`, waits through
`downloading` to `complete`, reads the transcript, calls again and checks the same ref comes
back (`reused: true`). Over stdio and HTTP, each in both modes. The link is a public media file,
so the record may show it; the leak check still covers tokens, keys and local paths. The owner
signs it off.

## Brief

Exact names for each task, so the work can be done from this file and the code. Paths are under
`src/mx_transcription_mcp/` unless they start with `tests/`, `docs/` or `scripts/`. Every task
ends with `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest -q`
and the same pytest with `--tool-discovery dynamic`, all passing except task 0's tests that the
task hasn't reached yet.

### Test rule

The tests task 0 adds are the specification. Later tasks never change or delete them; they may
add tests. The implementation review checks it: `git diff <task 0 commit>..HEAD --
tests/test_transcribe_url.py tests/test_url_jobs.py` shows only added lines.

### 0 · Failing tests first

- `tests/conftest.py`: `older_backend(fake) -> Callable[[], httpx.AsyncBaseTransport]`, an ASGI
  transport over `fake.app` that deletes `url_ingestion` from `GET /api/v1/capabilities` replies
  (the fake's own reply still matches the pin). Use: `MxtMCPService(make_config(...),
  transport_factory=older_backend(fake))`.
- `tests/test_url_jobs.py` (the `client` and `live_client` fixtures, a `fake`):
  `test_a_downloading_url_job_is_listed_and_shown` (R9),
  `test_url_jobs_dont_stop_the_file_reuse_scan` (R10),
  `test_a_wait_follows_a_url_job_to_complete` (R11, `live_client`, `wait_s=10`),
  `test_a_complete_url_job_can_be_read` (R12),
  `test_failure_guidance_on_a_url_job_names_transcribe_url` (R13, parametrized over the 3 codes).
- `tests/test_transcribe_url.py`: `test_a_repeat_returns_the_same_job` (R2),
  `test_a_lost_reply_is_resent_and_replayed` (R2, `fake.lose_replies = 1`),
  `test_resubmit_after_three_failures_makes_a_new_job` (R3),
  `test_resubmit_after_a_cancel_makes_a_new_job` (R3),
  `test_a_failed_job_is_returned_without_resubmit` (R4),
  `test_a_complete_job_is_returned_even_with_resubmit` (R4),
  `test_an_older_backend_is_refused_before_anything_is_sent` (R5: no `from-url` request in
  `fake.requests`, next action contains `c173370`),
  `test_links_turned_off_are_refused_before_the_engine_checks` (R6: `fake.url_ingestion = False`
  and `fake.unavailable.add(<default engine>)`; the error's backend code is `ingestion_disabled`),
  `test_a_409_ingestion_disabled_reads_like_links_turned_off` (R6, via `fake.fail_next`),
  `test_the_link_never_reaches_the_logs` (R17: `caplog.set_level(logging.DEBUG)`, a link with
  `?token=SECRET-QUERY-MARKER`; neither appears in `caplog.records`).
- The fake helpers these use are task 1.2's: `fake.url_ingestion`, `fake.add_url_job(...)`,
  `fake.land(...)`, `fake.url_submissions`. Verify: the new tests run and fail for a missing
  tool or helper, not for a mistake in the test; the rest of the suite passes.

### 1.1 · Pin and backend client

- Copy mx-transcription `c173370`'s `docs/openapi.json` to `tests/contract/openapi.json`;
  update `PIN` comment (tests/contract_helpers.py) and `PIN_SHA256` (tests/test_contract.py).
- `backend/models.py`: `Source.filename: str | None`, `size_bytes: int | None`,
  `sha256: str | None`, `url: str | None = None`; `UrlIngestion(_Reply)` with `enabled`,
  `max_bytes`, `max_duration_seconds`; `Capabilities.url_ingestion: UrlIngestion | None = None`;
  `FromUrlRequest(_Request)` with `url`, `engine`, `language`, `word_timestamps`, `formats`,
  `options`, built from `SubmitFields` and the link.
- `backend/client.py`: route `"submit_url": ("POST", "/api/v1/transcriptions/from-url")` and
  `BackendClient.submit_url(key: str, body: FromUrlRequest) -> Submitted`, the same reply
  handling as `submit`.
- `backend/errors.py`: `"ingestion_disabled": Category.CONFLICT` in `CODE_CATEGORIES`.
  `results.py`: `CODE_ACTIONS["ingestion_disabled"]` (links are off on this backend; download the
  file and use `transcribe_media`); `CODE_ACTIONS["idempotency_conflict"]` names
  `transcribe_media or transcribe_url`; `SERVER_ERROR_ACTION` adds `transcribe_url`.
- The fake's capabilities reply gains `url_ingestion` now, so the suite stays green on the new pin.
- Tests: `test_url_submission_body_validates` and `test_the_url_key_fits_the_pinned_header`
  beside `test_submission_fields_validate` (tests/test_contract.py).

### 1.2 · Fake backend

- `FakeBackend.url_ingestion: bool = True`; `url_submissions: list[dict[str, Any]]`.
- `add_url_job(url, *, status="running", landed=False, filename="talk.mp3", engine=...,
  language=None, word_timestamps=False, formats=None, options=None, key=None) -> str`: a
  not-landed job has null file fields and, when running, stage `downloading`; `complete` implies
  landed. `land(job_id, filename="talk.mp3")` fills the file fields, stage `preparing`.
- `POST /api/v1/transcriptions/from-url`: body checked against the pin's `FromUrlIn`; 409
  `ingestion_disabled` when off; 422 `validation_error` for a non-http(s) scheme, credentials or
  a literal private address; key replay (200) and `idempotency_conflict`; `lose_replies`,
  `drop_before_store` and `fail_next` apply as for `submit`. Auto-run URL jobs go
  `downloading` → land → the file stages.

### 2.1 · URL jobs in every tool

- `replies.py`: `JobSource.filename: str | None`, `size_bytes: int | None`,
  `FullJobSource.sha256: str | None`, `url: str | Absent`; `TranscriptSource` the same;
  `downloading` in the stage description; `media_unavailable`, `media_too_large` in
  `JobErrorView.code`'s description; `DescribeBackendReply.url_ingestion: UrlIngestionView | None`.
- `tasks/status.py::job_view` sets `source.url` only when the job has one;
  `features/list_transcriptions/tool.py:48` names the link, cut to 80 characters with `…`, when
  there is no file name; `tasks/artifacts.py::default_name` falls back to `transcript`.

### 2.2 · Failure guidance by source

- `tasks/status.py`: `FAILURE_ACTIONS` gains `media_unavailable` (the link can't be fetched:
  check it opens, or download the file and use `transcribe_media`) and `media_too_large`.
  `resubmit_hint(ref, url=None)`: with a URL, "call transcribe_url again with the same link and
  resubmit=true". Codes with file wording (`media_invalid`, `media_too_long`) get link wording
  when `job.source.url` is set.

### 3.1 · The submission

- `tasks/transcribe.py`: `find_identical(api, fields, match: Callable[[TranscriptionJob], bool],
  scan_limit)`; callers pass `lambda j: j.source.sha256 == sha` (`find_or_submit`,
  `features/check_upload/tool.py:76`). Lift the resend loop of `_submit_file` into
  `resend(send, tool, sleep)` and the chain loop of `find_or_submit` into one function both
  paths call; the resend error's text names `tool`.
- New `tasks/transcribe_url.py`: `check_link(url) -> str` (R7; returns the trimmed link),
  `url_key(fields, link, after=None)`, `submit_url(api, checked, link, *, resubmit, scan_limit,
  sleep=None) -> Outcome`. `Outcome.found()` adds `uploads` only for files. No `logger` call
  takes the link.
- The existing tests in tests/test_tools.py, tests/test_spool.py and tests/test_http.py
  (`check_upload`) pass unchanged.

### 3.2 · The tool

- New `features/transcribe_url/tool.py`, registered where `transcribe_media` is, with
  `ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True,
  open_world_hint=True)`. Order: `check_link`; `check_submission` with a `before_engine` hook (or
  a split of it) that refuses on `capabilities.url_ingestion` first — `None`: `TaskError
  (BACKEND_INCOMPATIBLE, …, next_action naming c173370)`; `enabled` false: `BackendError
  (CONFLICT, …, code="ingestion_disabled")`; then `submit_url`, then `wait_for_job`.
- `replies.py::TranscribeUrlReply(FullJob, _Replied)` with `reused`, `replayed`, `waited_out`,
  `resubmitted_after: str | Absent`. `auth.py::TOOL_SCOPES["transcribe_url"] = "write"`;
  `scripts/gen_contract_docs.py::TOOL_MODELS` gains it for both transports; so do
  `tests/test_tool_contracts.py::reply_models` and the tool sets in tests/test_tools.py and
  tests/test_http.py. The description warns that links are visible to every client.

### 3.3 · Agents find it

- `server.py`: the instructions' step 2 and both file notes mention `transcribe_url` for links;
  `bootstrap_instructions` adds the example search "transcribe a video link".
- `features/transcribe_media/tool.py`: before `refuse_local_path` and `check_media_name`, a
  `path` or any `file_names` entry starting with `http://` or `https://` fails `invalid`, naming
  `transcribe_url`.

### 4.1–4.3 · Contracts, docs, client

- `tests/reply_scenarios.py`: scenarios for `transcribe_url` (new, reused, resubmitted, waited)
  and for a downloading URL job in `get_work_status` and `list_transcriptions`; re-record
  `tests/fixtures/replies/*.json`. Regenerate the page with `uv run python
  scripts/gen_contract_docs.py`; add an example reply for `TranscribeUrlReply` and a "Links"
  section (the header already covers every `0.2.x` release).
- Version `0.2.1` in `pyproject.toml`, then `uv lock` so `uv.lock` matches.
- Contract client: `--link`, a "Link" section in its record, and the runbook's link argument.
