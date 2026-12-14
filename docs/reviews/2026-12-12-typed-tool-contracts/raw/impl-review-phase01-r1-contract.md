## Review of phase 01 (R11, R14) against the contract

**Scope:** `git diff 0461b2e` including the working tree: 15 files, test and CI changes only, with nothing under `src/`. I did not run builds or tests. I couldn't verify task 2.3's CI run.

**Verdict:** no Blockers. Two Majors, both about what the dynamic-mode run can actually see. Then 17 Nits.

### 1. Each promise, where it's enforced, and what test would fail

| Promise | Enforcing code | Test that fails without it |
|---|---|---|
| R11: `pytest` and `pytest --tool-discovery dynamic` both pass in CI | `.github/workflows/ci.yml:43-46` | None. It's CI config. The four harness smoke tests fail if a harness ignores `discovery_mode()`: `tests/test_tools.py:47-49`, `tests/test_http.py:163-164`, `tests/test_guards.py:237-252`, `tests/test_http_process.py:83-86` |
| R14: adopting the kit changes nothing by itself | `pyproject.toml:11,44-45`; `uv.lock` (kit entry, `requires-dist`); no `src/` change | The suite itself. Evidence is the one-off runs recorded in notes.md#d1 (lines 81-84) |
| D1: pin v0.4.0 and `fastmcp>=4.2.6,<4.3` | `pyproject.toml:11,45`; lock has fastmcp 4.2.8 and kit `a90a076` | CI's `uv sync --locked` (`ci.yml:36`) fails if the pin and the lock drift apart. No test checks the installed versions |
| D7: option sets the harness default | `tests/conftest.py:41-55,115`; `tests/test_http.py:91` | The smoke tests above |
| D7: call helpers route by the server's actual mode | `tests/conftest.py:204-219` | **None** (Major 1) |
| D7: helpers never wrap the kit's tools | `tests/conftest.py:37,217` | `tests/test_http.py:224-227` covers `call_tool` only. Nothing covers `search_tools` or `get_instructions` (Nit 6) |
| D7: assert the error in the "some error happened" tests | `tests/test_http.py:197,227,269`; `tests/test_tools.py:466-468`; `tests/test_sse.py:104-105` | These fail if a call gets wrapped in eager mode. They pass if a call goes direct in dynamic mode (Major 1) |
| D7: subprocess harnesses get the mode, except the shipped-default stdout test | `tests/test_http_process.py:65`; `tests/test_guards.py:241`; left unset at `tests/test_guards.py:199` | Smoke tests. The stdio one supplies the mode itself (Nit 5) |
| Task 3.1 / D6: validator error and the key holding the rejected reply | `tests/broken_tool_server.py`; `tests/test_output_validation.py:33-66`; notes.md#d6 | `tests/test_output_validation.py:38` (`details == {"structured_content": BROKEN}`) |

### 2. "Every" and "only" claims, checked place by place

- **"Every server a test doesn't pin" follows the option** (help text at `tests/conftest.py:44`):
  - `make_config`: yes.
  - `http_config`: yes, and `tests/test_spool.py:52` gets it through the import.
  - The `test_http_process.py` server fixture: yes.
  - `StdioSession`: only where the caller passes the mode.
  - `tests/test_http_process.py:127` doesn't pass it (Nit 17).
- **"Route by server mode"** is applied by `call()`/`call_error()` only. Three tests call service tools directly and skip it: `tests/test_sse.py:35`, `tests/test_guards.py:97`, `tests/test_http.py:515` (Major 2).

### 3. What the tests can observe

- R11 is observable only in CI.
- R14 is observable only through the recorded runs.
- Routing in the dynamic run can't be observed at all (Major 1).

### 4. New code and reuse

New code:
- In `tests/conftest.py`: `Discovery`, `DISCOVERY_TOOLS` (moved from `test_tool_discovery.py`, which is good), `pytest_addoption`, `pytest_configure`, `discovery_mode`, `assert_serves`, `clean_env` (moved from `test_http_process.py` and now reused by `test_guards.py`, which is good), `proxies`, `invoke`, and the `service_class` parameter on `asgi_service_for`.
- `StdioSession(module=)` in `tests/test_guards.py`.
- `tests/broken_tool_server.py`.
- In `tests/test_output_validation.py`: `request()` and `assert_rejected()`.
- Four smoke tests and four validator tests.

Duplicates are listed in Nits 5, 13 and 14.

---

## Majors

**M1. In the dynamic run, nothing fails if `call()`/`call_error()` stop going through `call_tool`.** (R11, D7)
- **Where:**
  - `tests/conftest.py:214-219` (`invoke`).
  - `tests/test_tools.py:49` checks only that `proxies()` returns the right value, not that `invoke` uses it.
  - `tests/test_http.py:197` accepts both error texts on purpose: `in error  # direct, or after call_tool's prefix`.
- **Failure scenario:**
  - A refactor breaks the branch at `conftest.py:217`, for example `tool in DISCOVERY_TOOLS and ...`, or drops it.
  - In `pytest --tool-discovery dynamic`, every service call then goes directly to the hidden tool by name.
  - FastMCP's search transform passes any name other than its own two tools to the real catalog (`.venv/lib/python3.12/site-packages/fastmcp/server/transforms/search/base.py:349`). `tests/test_tool_discovery.py:89` shows a direct call to a hidden tool succeeds.
  - So every test still passes, and the dynamic CI step never exercises `call_tool` in the cancellation, retry and upload tests. That coverage is exactly why D7 rejected a separate contract file.
  - D7's claim that "a misrouted call can't pass them" holds in one direction only: a wrapped call in eager mode fails. The three tightened asserts can't tell a direct call from a proxied one in dynamic mode, because notes.md#d1 records the same text both ways for the `limit=201` and `wait_s` refusals, and the `Unknown tool` assert accepts both texts.
- **Evidence:** notes.md lines 85-88 record that the two texts differ: direct `Unknown tool: 'x'`, proxied `Error calling tool 'call_tool': Unknown tool: 'x'`.
- **Test that would expose it:** in `test_tools_need_their_scope`, or in a new in-process check, assert the exact text by mode. When `await proxies(mcp)` is true, expect `"Error calling tool 'call_tool': Unknown tool: '<tool>'"`; otherwise expect `"Unknown tool: '<tool>'"`.

**M2. Three tests call service tools directly, so in the dynamic run they check the direct path, not `call_tool`.** (R11, D7)
- **Where:**
  - `tests/test_sse.py:35-37` is the suite's only progress-notification test: `transcribe_media` with `wait_s` and `progress_handler`.
  - `tests/test_guards.py:97` (`test_secrets_and_user_content_stay_out`).
  - `tests/test_http.py:515` (`test_no_secret_in_replies_or_logs`, its 5-tool loop).
- **Failure scenario:**
  - A client of the shipped default (dynamic) calls `transcribe_media` through `call_tool` with a progress token. The proxy re-enters through `ctx.fastmcp.call_tool(name, arguments)` (`base.py:386`).
  - If that path stopped carrying the request's progress token, which is possible within the FastMCP window D1 caps because the kit depends on its internals, dynamic clients would lose progress. `pytest --tool-discovery dynamic` would stay green, because `test_sse.py:35` calls the tool directly.
  - The same applies to the secrets checks: anything leaked only on the proxied path, such as wrapped error text, isn't observed.
- **Cause:** `invoke()` takes no `progress_handler` or `raise_on_error`, so these tests can't use it.
- **Test that would expose it:** have `invoke(client, tool, args, **call_kwargs)` pass those keyword arguments to `client.call_tool`, and route these three call sites through it.

---

## Nits

1. **R14 claim vs. what the kit changes.** Notes.md#d1:82-84 says "the untyped upgrade changes nothing", but the before/after comparison (271 on 0.3.0 vs 0.4.0) ran in eager mode only. 0.4.0's behavior changes live in dynamic mode: exact-name-first search at `.venv/lib/python3.12/site-packages/mcp_service_kit/discovery.py:39-60`. No test searches by an exact tool name (`tests/test_http.py:203` uses `replace("_", " ")`, and `tests/test_tool_discovery.py:66-80` uses descriptive queries). The change is intended and R5 tests it in phase 02.
2. **Task 2.2 counts.** Notes.md:84 records 275/275, which is from before task 3.1 added 4 tests (`test_output_validation.py`: 2 modes × 2 transports). By my count the delivered suite is 279 and isn't recorded in both modes. I couldn't run pytest to confirm.
3. **Task 2.3 evidence.** It's checked off in `phases/01-adopt-kit-040.md:42`, but nothing records its Verify ("CI green on the PR … 3.12 and 3.13"), and I couldn't verify it from the diff.
4. **Task 2.1 "fails if the option is ignored".** No test ties `discovery_mode()` to `pytestconfig.getoption("--tool-discovery")`. If `pytest_configure` (`tests/conftest.py:48-50`) stopped setting `_discovery`, both CI runs would be eager and green.
5. **Stdio smoke test checks only itself.** `StdioSession` (`tests/test_guards.py:124`) doesn't carry the mode; the smoke test passes `discovery_mode()` at `:241` and then asserts it. A new stdio test that forgets `MCP_TOOL_DISCOVERY` would run dynamic in both runs, undetected. Compare `test_http_process.py:65`, where the fixture injects it. The stdio env is also built twice (`test_guards.py:238-242`, `test_output_validation.py:53-57`), and the initialize handshake appears three times (`test_guards.py:208-216` and `244-248`, `test_output_validation.py:58-62`).
6. **"Never wrap the kit's tools" is partly untested.** It's covered only for `call_tool` (`test_http.py:224`). `search_tools` and `get_instructions` are always called with raw `client.call_tool` (`test_http.py:203`, `test_tool_discovery.py:61,79`), so dropping them from `DISCOVERY_TOOLS` (`conftest.py:37`) fails nothing.
7. **`tests/test_http.py:196` in the dynamic run.** `assert tool not in names` is always true there, because `names` is always `DISCOVERY_TOOLS`. The dynamic run duplicates `test_scopes_hold_through_dynamic_call_tool` without its search check. This is the hollowing F5 described, though the dedicated dynamic test covers it.
8. **`tests/test_tools.py:367`.** `"50" in text` is still a near-"some error happened" check: the echoed input `500` also matches. It's the same kind of test as the three D7 tightened.
9. **D7 wording.** D7 says "assert the category", but `test_http.py:197`, `test_tools.py:468` and `test_sse.py:105` assert FastMCP or pydantic text. Those are framework failures with no category (notes.md#d6), so the code is right and only the wording differs.
10. **Notes claims beyond the asserts.** `test_output_validation.py:33-38` doesn't assert two things notes.md#d6 records: that the error is "identical in eager and dynamic" (no cross-mode comparison) and that `message` equals the text block (no `content[0].text == message` check). Phase 03's client and docs rely on both.
11. **Broken tool isn't shaped like D2.** `tests/broken_tool_server.py:31-38` returns a plain dict and registers through `mcp.add_tool`. D2's pairing is a `ToolResult` handler with an explicit `output_schema=`, registered through `ServiceContext.tool` with scopes (`src/mx_transcription_mcp/service.py:112-121`), and this test doesn't show it. Phase 02 task 2.1 covers it.
12. **`--no-auth` only tested in eager.** `tests/test_http.py:259` pins eager, so the read-only `--no-auth` rule is never checked in the shipped dynamic mode, through search or `call_tool`. This existing gap is now explicit; it belongs to R10 in phase 02.
13. **Hardcoded tool names.** `DISCOVERY_TOOLS` (`conftest.py:37`) hardcodes names the kit exports (`mcp_service_kit/discovery.py:27-29`). That's defensible, since the tests pin wire names. But `tests/test_guards.py:229` still hardcodes the same set, even though the file now imports from conftest.
14. **Duplicated `call_tool` wrapping.** `request(mode)` in `tests/test_output_validation.py:26-30` re-implements the wrapping in `tests/conftest.py:217-218`, `tests/test_guards.py:219-224` and `docs/demos/real_backend_demo.py:76`. It works on raw params, so the duplication is partly justified.
15. **Stale docs.** `docs/getting-started.md:12` still says "mcp-service-kit comes from its v0.3.0 tag". `README.md:62` and `docs/getting-started.md:13` show only `uv run pytest -q`, so local runs check eager only. No phase task covers getting-started.
16. **CI step order.** The dynamic step (`ci.yml:45-46`) is skipped when the eager step fails (no `if: ${{ !cancelled() }}`), so a dynamic-only break shows up one push later. CI still fails.
17. **`tests/test_http_process.py:127-135`.** `test_a_refused_start_exits_non_zero` doesn't pass `MCP_TOOL_DISCOVERY`. It's harmless, since the server refuses before serving.
