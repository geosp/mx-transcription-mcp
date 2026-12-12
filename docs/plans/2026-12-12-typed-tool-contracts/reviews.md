# Reviews · Typed, discoverable MCP tool contracts

## 2026-12-12 · design-review · whole plan · round 1 · changes-requested
Reviewers: fresh reader ✅ · codebase fit ✅ · zoom out ✅
Reports: `docs/reviews/2026-12-12-typed-tool-contracts/raw/design-review-01-*.md`

| ID | Sev | Lens | Finding | Resolution |
| --- | --- | --- | --- | --- |
| F1 | Major | codebase fit, zoom out | D6, P02 3.1, R8: replies are built after the `tool_errors` block, so builder faults skip `server_error` and leak text; record-instead-of-raise leaves locals unbound | fixed: D6, R8 (builder scenario), notes.md#d6, P02 3.1 |
| F2 | Major | codebase fit, zoom out, fresh reader | D4, R3, P02 4.3: open schemas and require-only `then` clauses can't fail the stray-key and wrong-branch mutations; openness is undecided | fixed: D3, D4, R3, notes.md#d3/#d4 (open schemas, branch clauses forbid other keys, stray key refused at the model), P02 1.2, 2.1, 4.3 |
| F3 | Major | codebase fit, zoom out, fresh reader | D5, P02 1.2, R4: a typed backend `result` is stricter than the pin; one off job breaks list pages, the reuse scan and SSE waits, and today's successes can become errors | fixed: D5 (result stays open at the backend; typed in the reply model only), notes.md#d5, P02 1.2, 1.3 |
| F4 | Major | codebase fit | notes.md#audit, P02 1.2: `summary.engine` and `warning_count` exist only with a result; a complete job with `result: null` is contract-legal and untested | fixed: notes.md#audit (get_transcript row), notes.md#d7 (result: null edge case), P02 1.2 |
| F5 | Major | codebase fit, zoom out | D7, P01 2.1: routing helpers by the pytest option breaks eager-pinned tests, double-wraps explicit `call_tool`, hollows scope tests, and breaks the shipped-default stdout test | fixed: D7, notes.md#d7 (route by server mode, no wrapping of kit tools, category asserts, default-mode test unset), P01 2.1 |
| F6 | Major | codebase fit | P03 1.1, 3.1: the client and live record ignore the redaction convention (link tokens, local paths; 479c476) | fixed: notes.md#live (redact as real_backend_demo.py does), P03 1.1, 3.1 |
| F7 | Major | zoom out | Rollout & rollback: rollback breaks the only consumer; no fix-forward path; HTTP redeploy drops open links | fixed: Rollout & rollback (fix-forward v0.2.x, re-pin target, redeploy with no upload in flight), Risks |
| F8 | Major | fresh reader | Terms, R7, R9, R12: `error.code` is a category in error results but a job failure code in successes; nothing says to branch on `isError` first | fixed: Terms (job failure), R12, notes.md#d6, P03 2.2 |
| F9 | Major | fresh reader | Summary vs R8, R9: the Summary omits `server_error` and that job failures stay successes | fixed: Summary |
| F10 | Major | fresh reader | Terms, R1: the ten tools aren't listed; unclear whether the kit's discovery tools count | fixed: Terms (service tools), R1 |
| F11 | Major | fresh reader | R2: "every edge reply" is defined only in notes.md; transports not named | fixed: R2 (both transports and modes), Terms (edge reply lists the classes) |
| F12 | Major | fresh reader | D4, Assumptions: `if`/`then` support unverified and no fallback | fixed: D4 (checked: kit uses Draft 2020-12), notes.md#d4 (evidence and fallback); assumption removed |
| F13 | Major | fresh reader | Phases: the table maps no requirements to phases | fixed: Phases table (Delivers column) |
| F14 | Major | fresh reader | D7: the rejected alternative is unreadable without notes.md | fixed: D7 (rejected alternative reworded) |
| F15 | Major | fresh reader | Terms: which discovery mode the server ships in is not stated | fixed: Terms (eager / dynamic discovery: ships dynamic) |
| F16 | Major | fresh reader | R14: its scenario tests a rule the requirement doesn't state | fixed: R14 (adoption changes nothing by itself); pins stay in D1 and P01 1.1 |
| F17 | Major | fresh reader | Terms, R1, R10: scopes, enable flags, tokens, `--no-auth`, stdio trust undefined | fixed: Terms (access rules), R10 |
| F18 | Major | fresh reader | Summary, D3, Risks: "builder", the main safeguard, is undefined | fixed: Terms (reply model and builder, result summary) |
| F19 | Nit | codebase fit, zoom out | D6: `server_error` has no next action though `details.next_action` is "always" | fixed: notes.md#d6 (server_error next action) |
| F20 | Nit | zoom out | D6: `finish()` clashes with `files/transfer_routes.py` `finish` | fixed: D6, notes.md#d6, P02 3.1 (tool_result) |
| F21 | Nit | zoom out | P02 1.1: fixture normalization misses ports and pytest temp paths (would commit the username) | fixed: notes.md#d7 (recorded fixtures), P02 1.1 |
| F22 | Nit | zoom out | P02 4.1 vs P03 1.1: two overlapping lifecycle tests | fixed: notes.md#d7, P02 4.1 (harness check only) |
| F23 | Nit | zoom out | D9: `main` reports 0.1.0 with schemas between phase merges | fixed: D9, notes.md#d9, P02 5.1 (version at the end of phase 02) |
| F24 | Nit | codebase fit, zoom out | P03 2.1: `scripts/` is outside mypy `files` | fixed: P03 2.1 (scripts added to mypy files) |
| F25 | Nit | codebase fit | P03 2.2: decision log already uses D1–D12 | fixed: P03 2.2 (numbered after the log's last entry) |
| F26 | Nit | codebase fit | Impact: omits `service.py` and `files/` | fixed: Impact (service.py, files/) |
| F27 | Nit | codebase fit | D3, R4: `float` fields turn backend ints into floats ("60.0 s") | fixed: D3, notes.md#d3 (int | float), notes.md#d7 (integer-valued case) |
| F28 | Nit | codebase fit | P02 4.2, 4.4: extend the existing parity and scope tests rather than duplicate | fixed: notes.md#d7, P02 4.2, 4.4 (extend existing tests) |
| F29 | Nit | codebase fit | notes.md#audit: `describe_backend` `model`, `model_version`, `max_audio_seconds` are nullable, not marked | fixed: notes.md#audit (describe_backend nullables) |
| F30 | Nit | fresh reader | Summary: "both" twice, "verified live" unexplained, diagram names undefined types and lacks `server_error` | fixed: Summary and diagram |
| F31 | Nit | fresh reader | Terms: job view, gone job, transcript mode, mutation check undefined; "owner token" vs the owner | fixed: Terms (job view, gone job, transcript mode; all-scopes token) |
| F32 | Nit | fresh reader | Requirements: R1, R5, R7, R8, R10–R12, R14, R15 hold more than one rule | fixed: R1, R5 (exact-name first moved to R12), R7, R8, R10, R11, R14, R15 reworded |
| F33 | Nit | fresh reader | Readability: Risk 2 reads inverted; "for no reader"; D6 compressed; "BREAKING (additive)" unexplained; "migration" twofold; Why "needs prose" | fixed: Risks, D3, D6, What changes (BREAKING explained), Assumptions and Links (upgrade vs migration), Why |
| F34 | Nit | fresh reader | Risks: "~40 s per Python" implies a CI matrix not mentioned | fixed: Risks (Python 3.12, 3.13) |
| F35 | Nit | fresh reader | R13: how the code list is generated isn't said | fixed: R13 scenario |
| F36 | Nit | fresh reader | R15: the scenario checks only the version, not the notes | fixed: R15 second scenario |
| F37 | Nit | fresh reader | Assumptions: the last bullet is a process decision, not an assumption | contested: impl-plan requires the review-depth and trigger reasoning under Assumptions |

## 2026-12-12 · approved · plan
Approved by the owner after design-review round 1 (passed: every Blocker and Major fixed or contested). The owner declined the optional round 2. Phases 01, 02 and 03 are approved with the plan: each one's design review passed.
