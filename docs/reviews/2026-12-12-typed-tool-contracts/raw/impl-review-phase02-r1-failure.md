I reviewed phase 02 (diff `4932b30..c81ca4a`) for what happens when work stops partway and runs again. In the tool paths I found no defect that current inputs can trigger. Moving each body inside `tool_errors` and recording the failure there matches D6, R7 and R8. Cancellation behaves as before. Nothing new is written to disk: the server keeps upload grants and download links in memory only, and the backend keeps the jobs. The one substantive problem is latent: it sits in the HTTP upload routes.

## Units traced (every await and side effect, in order)

- **`transcribe_media`, stdio:**
  - Steps: `check_submission` (reads only) → `submit_local` (reuse scan, then an upload with an idempotency key: **the backend write**) → `progress.flush` → `wait_for_job` (stream or poll, `on_update`) → `submitted_view` → `reply()`/`dump()` (**new place where it can raise, after the write**) → the kit validator.
  - The kit validator runs after the tool has finished (kit `validation.py:150-151`). It lets error results through untouched (`:159-160`).
- **`transcribe_media`, HTTP:** `check_submission` → `UploadLinks.create` (an in-memory grant that counts toward the per-client cap, `links.py:135-142`) → `reply()`/`dump()` (**new raise point**).
- **Streamed upload route** (`transfer_routes.py:309-350`): `busy=True` → `remaining.discard` (the name is used up) → `api.submit` (**backend write**) → `file_done` (**new raise point**). In the except handlers, `file_failed` (**new raise point inside a handler**) → `finally busy=False` → `finish` writes `grant.results[name]`.
- **Spooled upload route** (`:163-253`): `spool_body` writes a temp file. On failure: `file_failed` → `finish`, and the name stays open. On success: `remaining.discard` → `find_or_submit` (**write**) → `file_done` / `file_failed` (**new raise points**) → `finish` → the temp file is deleted in `finally`.
- **`check_upload`:** wait loop (`sleep`) → settle step: `find_identical`, then `grant.results[name] = file_done(..., settled=True)` (**new raise point**; only `BackendError` is caught, `check_upload/tool.py:73-80`) → `reply()`.
- **Other writes, each followed by a new raise point in `reply()`:** `cancel_transcription` (cancel, then `wait_for_job`), `delete_transcription`, `configure_engines`, and stdio `get_artifact` (`save_artifact` writes the file, `get_artifact/tool.py:75-82`, then `reply()` at `:87`).

What each failure case does:
- **Fails before anything is saved:** a mapped error or `server_error`, and no state is left.
- **Process dies after the backend write:** a retry converges. Local files are reused through `find_identical`, the idempotency key replays, and a restart drops grants while the backend keeps the job.
- **Cancellation:** `CancelledError` is a `BaseException`, so `tool_errors` does not swallow it, same as before. `check_upload`'s wait loop writes nothing.
- **Two calls at once:** the per-link `busy` flag still guards uploads, and settling in `check_upload` can safely run twice.
- **Keys left by an earlier run:** this diff doesn't change any idempotency key.

## Findings

### Major (latent): upload routes now check the result after the backend write, and inside their except handlers, with nothing to catch a failure there

- **Location:** `src/mx_transcription_mcp/files/transfer_routes.py:123-132` (`file_done`/`file_failed` now call `dump()`), with calls at `:217-224`, `:238`, `:242-247`, `:318`, `:340`, `:344-346`. Also `features/check_upload/tool.py:73-80`.
- **Concerns:** D3 (strict builders with `extra="forbid"`, which raise on any drift by design) and the plan's Risks line: "A model drifts from what a tool sends". For tools, R8 contains a builder that raises. Nothing contains it in the routes, which are not tools.
- **Trigger:** a mismatch between a builder and its model. No current input causes one, because every value comes from typed backend models. Before this diff, these results were dict literals that could not raise.

Scenarios:
- **(a) Streamed upload.**
  1. `api.submit` succeeds and job J exists (`:316-317`).
  2. `file_done` raises `ValidationError` (`:318`).
  3. The catch-all (`:342-347`) records `failed`/`outcome_unknown` **without `sha256`**, so `check_upload` can never settle it (`check_upload/tool.py:67-70`).
  4. `check_upload` advises "call transcribe_media again for a new link" (`:109-110`).
  5. The user uploads again, the new `upload_id` gives a new key (`tasks/transcribe.py:73`), and the backend creates **a second job for the same bytes**.
- **(b) Any route.**
  1. `file_failed` raises inside an except handler (`:238`, `:340`, `:344`, or `:179/185/193/200`). A sibling except clause does not catch it, so it leaves the route. `finally` clears `busy`, and `finish` never runs.
  2. The name was already discarded (`:202`/`:312`), and no result exists.
  3. `UploadGrant.status` then returns `"waiting"` with `waiting_for: []` (`links.py:73-74`). With other files present it returns `done`, and the lost file is simply missing.
  4. The upload page is gone (`links.py:115-116, 158-162`), and `check_upload` says "Read the failures" when there are none.
  5. A `CancelledError` during `api.submit` already leaves this same state today. That part predates this diff.
- **(c) Spooled upload.**
  1. `file_done` raises after `find_or_submit` (`:217`). The catch-all records `outcome_unknown` with `sha256` (`:242-247`).
  2. `check_upload` tries to settle with `file_done(job, settled=True)` (`check_upload/tool.py:78`), which raises again, and only `BackendError` is caught (`:79`).
  3. Every later `check_upload` for that upload id returns `server_error` until `upload_result_ttl_s` runs out (86400 s by default). The other files' results stay hidden.

- **Why CI may not catch it:** the routes' `ClientDisconnect` branches, the spooled `OSError` branch and both catch-alls have no route-level test. Only the `spool_body` unit test exists (`tests/test_spool.py:235`). A model change that affects only those handlers would first show up in production.
- **Tests that would expose it:**
  - Monkeypatch `transfer_routes.file_done` to raise after a streamed submit, then upload. Assert that `check_upload` shows the ref or a `sha256` it can settle with, and that the fake still holds one job after an upload through a second link.
  - Make `file_failed` raise in the `BackendError` handler (submit refused with 422). Assert that `check_upload` does not report `waiting` with an empty `waiting_for`.
  - Spooled: make `file_done` raise. Assert that `check_upload` does not return `server_error` on every call.

### Nits

- `results.py:92-96` (D6): the `server_error` next action says "Try once more", but some tools have already acted by then.
  - **Stdio `get_artifact`:** a retry gets "[invalid] … already exists … Call again with overwrite=true" (`tasks/artifacts.py:100-104`), although the file was saved correctly.
  - **`delete_transcription`:** a retry gets `not_found`.
  - **HTTP `transcribe_media`:** each retry leaves another open grant counting toward `links_per_client` (5 by default, for 900 s; `links.py:135-142`).
  - The text matches notes.md#d6 word for word, and this only happens after a builder fault.
- `replies.py:89` with `results.py:163` (plan Summary, Risks, Rollout):
  - **What happens:** `dump()` checks the reply before the kit does. So a wrong type or a stray key becomes `server_error` "… failed (ValidationError)": the payload is thrown away, including a new job's ref, and the log holds only the class name.
  - **What the plan says:** drift becomes `output_validation_failed`. In fact only branch drift does, and that error names the failing path and keeps the payload.
  - **Why it matters:** "fix forward in v0.2.x" has no field path to work from. Logging the `ValidationError` locations, without input values, would fix that.
- `tasks/status.py:124-128` (R4, D5): a result `engine` that is null or not a string is now replaced by `job.engine`. Before, an explicit null passed through. The log says "left out engine" although the value was substituted. D5 says such values are dropped, but substitution is forced because `engine` is required.
- `results.py:147` (R7, R8): `except ToolError: raise` is kept, so a `ToolError` raised in a tool body would reach the client without the envelope. Nothing raises one today (notes.md#audit).
- `tests/fixtures/replies/*.json` (Task 1.1): the fixtures arrive in the same commit as the typed replies, so this diff range can't show they were recorded on the untyped code. I couldn't verify this within the range I was given.

Run-again checks with no finding: converted tools return the same text and keys as before, and the key order of the upload results is unchanged. The error envelope is built only in `results.py` (grep of `src/`). The settle step in `check_upload` can safely run twice. Failure records still win over a reply set earlier in the same call (`results.py:167-175`).
