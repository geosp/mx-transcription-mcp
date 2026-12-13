## Phase 02 contract review: typed replies, error codes and contract tests

Range: `4932b30..c81ca4a`, a single commit. I read all of `src/`, the new and changed tests, the fixtures and the plan, phase and notes files. I ran nothing, as the brief requires.

**Verdict: no Blockers and no Majors.** Every delivered requirement (R1 to R10) has code that enforces it and a test that would fail without it. All ten tools run their whole body, reply building included, inside `tool_errors` (D6). The error envelope is built only in `results.py`: a grep of `src/` for `is_error`, `ToolError`, `"error": {` and `structured_content=` finds nothing outside it. Below are the promise map and 19 Nits.

### Promise map (requirement or decision → code that enforces it → test that would fail)

- **R1** (every tool advertises a schema)
  - Code: `src/mx_transcription_mcp/service.py:114-127`. `output` is a required keyword, passed through `output_schema()`. Each `features/*/tool.py` passes its model.
  - Tests: `tests/test_tool_contracts.py:224-230` (all six transport and mode combinations; 9 tools over stdio, 10 over HTTP). Also `tests/test_replies.py:205-216` (keys against the audit) and `:299-313` (schemas are self-contained and open; absent keys are never null).
- **R2** (every success validates)
  - Code: `results.py:203-217`. `reply()` runs `replies.dump`, which validates strictly with `exclude_unset`.
  - Tests: `test_tool_contracts.py:315-327` over the scenarios in `tests/reply_scenarios.py`. All three scenarios are in the fixtures: the text piece cut inside a segment has `next_cursor`; the empty range has `returned: 0` and no cursor; the deleted job is there.
- **R3** (a schema rejects the wrong branch)
  - Code: `replies.py:122-134` (`_branch`), `:407-418`, `:512-524`, `:591-602`.
  - Tests: mutations at `test_tool_contracts.py:291-312`, `test_replies.py:335-401`, and the `wrong_branch_reply` tool in `tests/test_output_validation.py`, which gets `output_validation_failed`.
- **R4** (success wire unchanged)
  - Test: `tests/test_reply_parity.py` against `tests/fixtures/replies/{stdio,http}.json`.
- **R5** (search entry equals eager entry): `test_tool_contracts.py:245-251` on all three transports.
- **R6** (proxied equals direct): `test_tool_contracts.py:254-271`. It compares the whole raw result, `_meta` included, for 3 successes and 3 errors.
- **R7** (failures carry the category as a code)
  - Code: `results.py:103-121` and `:137-164`.
  - Tests: `tests/test_tool_errors.py:63-110` (malformed ref on all 5 tools that take a ref; `job_active` as `backend_code`; outcome unknown). Also `test_tool_contracts.py:396-422` (every category, eager direct, dynamic direct and dynamic proxied).
- **R8** (unexpected faults give `server_error`)
  - Code: `results.py:123-126`, `:162-164`, `:167-175`.
  - Tests: `test_tool_errors.py:113-165`. These cover a body that raises `KeyError("secret")`, a builder that raises in the tool and in a task, and a body that ends without a reply.
- **R9** (job failures stay successes): `test_tool_errors.py:168-175`.
- **R10** (access rules unchanged)
  - `tests/test_http.py:192-206` (scope check, now searched by exact name in dynamic mode, plus "no code").
  - `tests/test_http.py:262-281` (`--no-auth` in both modes).
  - `tests/test_tools.py:100-120` (enable flags in both modes).
  - `test_tool_contracts.py:425-442` (`check_upload` absent over stdio).
- **D2 to D6**: as above. **D9**: `pyproject.toml` and `uv.lock` say 0.2.0, and `test_tool_contracts.py:235` asserts `serverInfo.version`.

### Nits

1. **Status lists can drift (R2, D5).**
   - `src/mx_transcription_mcp/replies.py:53`: `WorkStatus` copies the five `JobStatus` values by hand. `FullJob.status` and the branch clause at `:414` use `JobStatus` directly, and `test_replies.py:231` doesn't check that `WorkStatus` includes every `JobStatus` value.
   - Failure: if `backend/models.py:19` gains a status such as `paused`, `get_work_status` on such a job returns `server_error`.
   - The same applies to `UploadStatus` (`:54`), which copies `files/links.py:68-80` and has no test pinning it.
2. **R3 is not enforced across transports (D4).** The HTTP `get_artifact` and `transcribe_media` schemas are open and nothing forbids the stdio shape's keys. An HTTP reply carrying `path` therefore passes the advertised schema, although R3 says a key from another branch must fail and Terms count transport as a branch. This is consistent with D4, and `extra="forbid"` stops it when the reply is built. "`path` isn't a property" is only checked indirectly (`test_tool_contracts.py:230` together with `test_replies.py:152-166`).
3. **Builders versus tools (D3, task 1.3).** notes.md#d3 says "tools call builders, never construct replies themselves", but:
   - `check_upload` builds its reply dict in the tool (`features/check_upload/tool.py:81-121`).
   - `describe_backend` merges `server_view` in the tool (`describe_backend/tool.py:37`).
   - The summary text is written in each tool from the dict before validation, not by the builder "from the same instance". The strict dump equals its input, so the risk is low.
4. **`results.py:147-148` still re-raises `ToolError` (D6).** Such an error would reach the client as text only, with no code and its message unfiltered, while notes.md#d6 says `tool_errors` records instead of raising. Nothing in `src/` raises `ToolError` today, so this is latent, and no test covers it.
5. **R7 and R8 fault injection covers 2 of 10 tools** (`test_tool_errors.py:113-152`). I checked the other eight by reading them. A fault-injection test over every tool would catch a future tool that returns outside the block.
6. **R4 is hard to verify from the diff.** The fixtures were committed in the same commit as the change, and nothing shows they were recorded on the unchanged code (task 1.1's check). I compared old and new code paths for the scenario data and found no difference.
7. **R4 against D5: values change outside the fixtures.**
   - `tasks/status.py:125-133`: a result `engine: null` now becomes the job's engine (it was null).
   - A non-list `warnings` is now dropped (a string used to be split into characters).
   - `status.py:180`: a bool in `progress_detail` is now dropped (before, `isinstance(..., int)` accepted it).
   - D5 justifies all of these.
8. **R2 edge coverage.** No recorded reply has a segment `speaker`, a job `options`, a local `transcribe_media` `warnings`, or a `check_upload` done result with `resubmitted_after` (0 matches in the fixtures). The audit lists them but notes.md#d7 doesn't.
9. **R10 path not tested.** Dynamic mode lets a client call a hidden tool directly with `tools/call` (`test_tool_contracts.py:97`). No test makes such a direct call with a token that lacks the scope; the scope tests go through `call_tool` only. The scope check is attached to each tool (`service.py:121`), so this probably holds.
10. **R10 scenario wording.** The plan says "nothing is found"; the test checks only that `transcribe_media` is not among the hits (`tests/conftest.py:252-263`).
11. **Reuse (tasks 4.1, 4.2): three new copies of "find a tool's entry".** Listing in eager mode, searching in dynamic:
    - `tests/conftest.py:252` `visible_tools` keeps all hits.
    - `tests/reply_scenarios.py:51` `advertised_schema` asserts the first hit is the tool.
    - `tests/test_tool_contracts.py:106` `Cell.entries` takes the first hit without checking it.
    - Their behaviour already differs, and a change to the kit's search result shape needs three edits.
12. **Reuse (tasks 4.1, 4.3): HTTP owner-server setup three times.** `reply_scenarios.py:237` `http_owner` and `test_tool_contracts.py:170-179` (both new) repeat the existing `test_http.py:105-122` `http_server` fixture. A new required HTTP setting would have to be added in three places.
13. **Reuse: small test helpers duplicated.**
    - `reply_scenarios.py:253` `put` repeats `test_http.py:126`, though the module already imports from `test_http`.
    - `reply_scenarios.py:90` `job_id` repeats `test_tools.py:37`.
    - The `test_tool_errors.py:36` `admin` fixture nearly repeats `test_tools.py:610` `admin_client`.
14. **Reuse: `tasks/status.py:126-133`** checks `engine` and `warnings` with `isinstance` rather than `fits(ResultSummary, …)` like the other keys. If the model's type changes, these checks won't follow.
15. **Reuse: the Outcome-to-reply mapping exists twice** (`reused`, `replayed`, `uploads`, `resubmitted_after`): `tasks/transcribe.py:90-103` and `files/transfer_routes.py:214-224`. A field added to one won't reach the other.
16. **Hand-kept branch key lists (D4).** `replies.py:508-509` and `:587-588` repeat field names. A new field added to one branch but not to its list won't be forbidden in the other branch. `_JOB_KEYS` (`:403`) is derived from the model; these could be too.
17. **`max_wait_s` stays hardcoded (moved code, already like this before).** `tasks/discovery.py` `server_view` hardcodes `"max_wait_s": 60`, while `backend/sse.py:30` `MAX_WAIT_S` sets the real limit (`service.py:48`). The two can drift. The field is a strict int, so it would need `int(MAX_WAIT_S)`.
18. **Task 4.2 deviation.** It asked to extend `test_tool_discovery.py:84`; that test was deleted and replaced by `test_tool_contracts.py:254`. Nothing is duplicated and D7's intent is met.
19. **No recorded evidence for three checks:** the 1.1 parity test failing on a renamed key, `mypy` for 1.2, and `uv lock --check` for 5.1. Phase 01 recorded its evidence in notes.md#d1.

One more failure mode that is not a contract mismatch: `files/transfer_routes.py:316-318` now runs `file_done` inside the streaming route's `try`. If it raised after a successful submit, the file would be reported as `outcome_unknown` without `sha256`, so `check_upload` couldn't settle it. This can't happen while the backend client enforces `JobStatus`.
