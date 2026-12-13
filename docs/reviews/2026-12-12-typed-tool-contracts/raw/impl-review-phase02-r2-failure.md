## Phase 02 failure review: `4932b30..8e285ea`

**No Blocker or Major findings.** I traced every unit that writes state and then replies. The changes in this diff are moving each body inside `tool_errors`, returning failures instead of raising them, checking replies against their models, and the `_file_result` fallback. None of them leaves state that a retry, a resume or a new run reads wrongly with today's inputs.

The I27 fix holds for every key the drift tests cover. Two mismatches remain, both reported as Nits.

### Nits

- **N1 · `src/mx_transcription_mcp/files/transfer_routes.py:136-150` (R8, D4, Risks, I27).**
  - **What:** `_file_result` drops any key the model refuses, including the four that the schema's branch clauses require: `ref` and `job_status` for a done result, `category` and `detail` for a failed one. `UploadFileResult` enforces branches only in its schema (`replies.py:613-619`), so a result without one of these still passes the model and is stored in `grant.results`.
  - **Effect:** every later `check_upload` for that upload id fails until `upload_result_ttl_s` runs out (86400 s, `config.py:63`; purge at `links.py:116`).
    - Dropped `ref`: `check_upload/tool.py:86` `r["ref"]` raises KeyError, giving `server_error`, and the ref is lost. That is the outcome the docstring at `:139-141` says it prevents: the user uploads again and the backend makes a second job.
    - Dropped `category` or `detail`: the kit returns `output_validation_failed` (kit `validation.py:162-167`).
  - **Second gap:** the second `dump` at `:150` isn't guarded either. It raises again if the refused key is `status`, and that raise would escape the route's except handlers (I27b).
  - **Why only a Nit:** nothing triggers it today. `ref` comes from `refs.make`, `job_status` from the backend's own `JobStatus`, `category` is pinned by `test_vocabularies_match_their_sources`, and `detail` is always a `str`. The drift tests only drift optional keys (`replayed`, `code`, `settled`).
  - **Test that would expose it:** `drift(monkeypatch, "category")` with a 422 upload, or `drift(monkeypatch, "ref")` after a successful upload, then assert that `check_upload` is not `isError` and still names the ref.
- **N2 · `tests/test_reply_parity.py:27-33` (R4, Task 1.1).**
  - **What:** with `MXT_RECORD_REPLIES=1`, `check()` writes the fixture first and then compares the replies with what it just wrote, so the run always passes.
  - **Partial write:** stdio and http are separate parametrized cases, so a recording that fails partway re-records one transport's fixture and leaves the other stale.
  - **Why only a Nit:** recording is a maintainer step, its module docstring explains it, and CI never sets the variable.

### Units traced

Each unit lists its awaits and side effects in order, then what a failure leaves behind.

- **Streamed upload route (`transfer_routes.py:273-358`):**
  - Steps:
    1. `for_token` (no await).
    2. The checks, with no await between `if grant.busy` (`:285`) and `busy=True` (`:318`), so two uploads can't both pass it.
    3. `remaining.discard` (`:320`): the name is used up.
    4. `api.submit`: the backend write.
    5. `file_done` / `file_failed`, which go through the `_file_result` fallback.
    6. `finally busy=False`.
    7. `finish` writes `grant.results` (`:168`).
  - Fails before the write: a failed result is recorded, nothing else.
  - Dies after the write: the in-memory grant is lost, `check_upload` says not_found and points to `list_transcriptions`. This was already the case before the diff.
  - Cancelled during the submit: the name is gone and no result is recorded. Already noted in I27b as pre-existing.
- **Spooled upload route (`:181-261`):**
  - Steps:
    1. `busy=True`.
    2. `spool_body` writes a temp file; it unlinks the file on any `BaseException` (`:118-120`).
    3. A failure before the backend leaves the name open.
    4. `discard`.
    5. `find_or_submit`: the backend write.
    6. `file_done(**outcome.found())` / `file_failed`.
    7. `finish`.
    8. `finally` unlinks the temp file.
  - Result: an unknown outcome keeps `sha256` and `size_bytes`, so `check_upload` can settle it later.
- **`check_upload` (`check_upload/tool.py:48-122`):**
  - Steps:
    1. `by_id`.
    2. The sleep loop, which writes nothing.
    3. Settle: `find_identical`, then `grant.results[name] = file_done(..., settled=True)`.
    4. Snapshot and `status` with no await between them, so they agree.
    5. `reply()`, which builds fresh dicts through `dump`, so the kit's thread never shares grant state.
  - Settling is safe to repeat or overlap: an unknown outcome is recorded only after `discard`, so no upload races the settle step. A `BackendError` partway keeps the names already settled.
- **`transcribe_media`, stdio:** `check_submission` → `submit_local` (write) → `progress.flush` → `wait_for_job` → `submitted_view` → `reply()`/`dump()`. A retry converges through the reuse scan and the idempotency key; `upload_key` didn't change. A fault after the write is I33/I34 (accepted).
- **`transcribe_media`, HTTP, and `get_artifact`, HTTP:** the in-memory grant is created (`service.py:82`, `:104`), then `reply()`. A fault after that is I33 (accepted).
- **`cancel_transcription`, `delete_transcription`, `configure_engines`, `get_artifact` stdio:** the write, then `reply()` inside the block. Their next actions are I33 (accepted).
- **`get_work_status`, `list_transcriptions`, `get_transcript`, `describe_backend`:** read only. The cursor code (`tasks/transcripts.py`) is unchanged, so a cursor from before the diff still resumes.
- **Test harness:**
  - Stdio cells close in `finally` (`test_tool_contracts.py:181-185`).
  - Both cells share one fake, and each category case resets the fake after its call; every queued `fail_next` is used up by its own call.

### Checked, no finding

- **Cancellation:** `CancelledError` is a `BaseException`, so it passes through `tool_errors`, which catches only `Exception` (`results.py:160`). `call` is left unset and `tool_result` is never reached.
- **Failure wins:** a failure recorded after `call.result` was set still takes precedence (`results.py:172-173`). A body that ends without a reply gives `server_error` (`:174-176`).
- **Kit validator:**
  - It lets error results through (kit `validation.py:159-160`).
  - It runs the tool once (`:150-151`).
  - A rejected reply keeps its payload under `details.structured_content` (`:103-113`), so a branch-clause refusal never loses a ref.
- **Logging:** `refused_keys` logs top-level key names only (`replies.py:89-93`), so file names, which are deeper keys, are never logged.
- **Envelope location:** the error envelope is built only in `results.py`. The route `{"error": …}` JSON bodies in `transfer_routes.py` are HTTP responses, not tool results.
- **Model drift on real inputs:** I compared every backend-sourced value with its reply-model type (`backend/models.py` against `replies.py`): job, source, artifact, readiness, engines, option specs and submit fields. None can be refused, so a fault after a write needs a builder bug.
