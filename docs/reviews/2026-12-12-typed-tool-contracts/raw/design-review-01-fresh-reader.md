I reviewed `/home/geo/develop/mx-transcription-mcp/docs/plans/2026-12-12-typed-tool-contracts/plan.md`. I opened no other file. In Pass 1 I read lines 1-41 and stopped where "## Why" begins; the Summary is lines 15-33, including the mermaid diagram.

**Overall:** I could paraphrase every section, so there are no Blockers. The most important problems are:
- `error.code` means two different things depending on the reply.
- D5 adds a new way for a call that works today to fail, and the plan doesn't count it as a change.
- R2's scope, the list of tools, and the content of the phases are all outside this file.

## From the Summary

All ten tools on the server already return structured JSON, but none of them publishes a schema for it. Errors come back as text only, starting with a `[category]` tag, so a program has to hard-code reply shapes and parse that text. A consumer, mx-knowledge#9, needs a typed contract it can pin. The plan upgrades to mcp-service-kit v0.4.0, which checks replies against their schema on the server. Every tool gets a schema built from typed reply models, success payloads stay exactly as they are, failures gain `error.code` set to the existing category, and the work ends with a v0.2.0 release. The main risk is a model that doesn't match what a tool actually sends: the kit would then turn a good reply into `output_validation_failed`.

After Pass 1 I could not tell:
- what "one builder per reply produces both" refers to;
- what "both modes" means;
- what an "edge reply" is;
- what "eager and dynamic discovery" means.

## From the whole plan

The server adopts kit v0.4.0 and caps FastMCP below 4.3. A new `replies.py` holds one Pydantic model per reply shape. Each tool declares `output_schema=` from its model:
- `transcribe_media` and `get_artifact` advertise the schema for the server's transport.
- Replies that vary per call use one flat model with JSON Schema `if`/`then` clauses.
- Builders set exactly the keys today's code sets and dump with `exclude_unset`, so the success payloads don't change.

Tool failures gain an error envelope in `structuredContent`, built by a shared `finish()`. Its `code` is the existing category, or `server_error` for unexpected exceptions, which also hides the exception's message. Failed or cancelled transcription jobs are still reported as successful replies.

Tests run in both discovery modes and over the in-process, HTTP and stdio harnesses. The work also adds a contract client that uses no LLM, a generated `docs/tool-contracts.md` with a drift test, a changelog, and a v0.2.0 tag. The reason is that mx-knowledge#9 wants to find tools by exact name, validate their output and branch on codes without parsing prose, and today there is no release it could pin.

## How the existing system works, per this plan

The server is built on mcp-service-kit (v0.3.0, which only the Rollback line reveals) on top of FastMCP, and it fronts a backend called mx-transcription. It has ten tools; `check_upload` exists only over HTTP, and the delete and admin tools are behind enable flags. Each handler returns a hand-built `ToolResult`: the text block equals `message`, and `structuredContent` contains `message` and `next_action`. No tool publishes an `outputSchema`.

Errors are text only and start with one of 11 categories. Some errors also carry a finer backend code such as `job_active`. A failed or cancelled job is reported as a success.

Reply shapes vary by transport (HTTP returns `download_url`, stdio returns `path`) and by call. Tests run against a stateful fake backend that is checked against a pinned OpenAPI contract. The server reports version 0.1.0, but nothing has ever been tagged.

## Summary vs plan

- **Major · Summary vs R8/D6:** The Summary says failures get `error.code` set to "the existing category". The plan also adds `server_error`, which is not one of the 11 categories, with a new text format (`<tool> failed (<Class>)`) that has no `[category]` prefix. A consumer reading only the Summary would not expect that code.
- **Major · Summary vs R9:** The Summary leaves out that job failures stay successful replies, and that those success replies also carry an `error.code` (e.g. `media_invalid`). Read alone, the Summary suggests that every failure gets `isError` plus the category.
- **Major · Summary vs D5:** The Summary says success replies stay "key for key". D5 types the "result summary" with a backend model so that drift becomes `backend_incompatible`. That can turn a reply that succeeds today into an error. Neither the Summary nor "What changes" lists it.
- **Nit · Summary:** "one builder per reply produces both" never says what "both" are. The plan suggests the payload and the summary text, or perhaps the schema.
- **Nit · Summary:** "both modes" is unclear when transports have also just been mentioned.
- **Nit · Summary:** "All ten tools" doesn't say that stdio exposes only 9 (R1).
- **Nit · Summary:** Leaves out the FastMCP cap (D1).
- **Nit · Summary:** Leaves out the generated docs page and its drift test (R13, D8).
- **Nit · Summary:** Leaves out that visibility and authorization don't change (R10).
- **Nit · Summary:** Leaves out the "BREAKING (additive)" label and the rollback.
- **Nit · Summary:** "(verified live)" is never explained.
- **Nit · Summary diagram:** `TaskError / BackendError` appear nowhere else in the plan, and the diagram has no `server_error` path.

## Sections I couldn't paraphrase (Blockers)

None. Every section could be paraphrased at least at surface level. The near-misses are listed below: D7's rejected alternative, and the Phases table, which gives only titles.

## Terms used but never explained

- **Major · R1, R10:** "delete and admin tools on", "enable flags", "scopes", "owner token", "reader token", "stdio trust" and `--no-auth`. R1 and R10 can't be checked without knowing which tools these flags gate and what each scope allows.
- **Major · Summary, Risks, D3:** "builder" is the main safeguard against the main risk, but it is not in Terms. Is it one function per reply model, or per tool?
- **Major · D5:** "result summary" and "the boundary": it is unclear which object gets the typed backend model, and where it is checked.
- **Nit · D6:** `tool_errors`, the thing `finish()` sits "beside", is undefined.
- **Nit · Diagram:** `TaskError` and `BackendError` are undefined.
- **Nit · Summary, What changes, Rollout, Assumptions, Open questions:** "live", "live runbook", "live check" and "owner's live run": live against what?
- **Nit · General:** "the owner" means a person in some places and a token scope ("owner token") in others.
- **Nit · D7:** `LiveServer` harness.
- **Nit · D3:** "job view".
- **Nit · D4:** "a gone job". Is it the same as R2's "deleted job"?
- **Nit · D4:** "an upload file's outcome".
- **Nit · R2, D4:** transcript `mode` and "text-mode". Which other modes exist?
- **Nit · R4:** "bounds" and "artifact delivery".
- **Nit · D5:** `stage` and "readiness" vocabularies.
- **Nit · D5:** "no contract for counts".
- **Nit · Risks:** "mutation checks".
- **Nit · Non-goals:** "fencing", and "adapters" (mx-knowledge's).
- **Nit · Assumptions:** "cache-flush migration step".
- **Nit · Frontmatter, Assumptions:** "triggers" and `rigorous` versus `standard` review.
- **Nit · Impact:** `results.py`, `features/`, `tasks/`. `tasks/` is easily confused with plan tasks.
- **Nit · Links:** "0.3 migration".
- **Nit · General:** "contract" is overloaded: tool contract, OpenAPI contract, CONTRACT.md, contract client, contract tests, contract matrix.

## Places where the parts don't connect

- **Major · Terms (category, job failure), R7, R9, R12:** `error.code` means a category in error envelopes but a backend job code in `get_work_status` success replies. R12 tells clients to branch on `error.code`. The plan never says a client must check `isError` first, or how the success schema's `error` property relates to the envelope.
- **Major · D5 vs R4, What changes, Risks:** The typed backend model is a mechanism without a requirement. It can turn today's successes into `backend_incompatible`. That contradicts "success wire doesn't change" and is missing from the BREAKING list and from Risks.
- **Major · R1, Summary:** The ten tools are never listed. It is also unclear whether `get_instructions`, `search_tools` and `call_tool` count as "every tool this server registers" and so need an `outputSchema`. The plan names only about 7 server tools, and the admin tools are unnamed.
- **Major · R2:** "Every edge reply" is defined only in notes.md#d7. Without it, nobody can tell when R2 is met.
- **Major · D4 vs Assumptions:** R3 relies on `if`/`then` working in `jsonschema` and in the kit validator. That is still "to verify in phase 02, task 2.1", and there is no fallback if it fails. Task 2.1 is not in this file.
- **Major · Phases:** Only titles and task counts are given. There is no mapping from requirements to phases and no task content, so the plan can't be followed from this file alone.
- **Major · D7:** The rejected alternative, "a contract matrix alone", can't be understood without notes.md#d7.
- **Major · Terms (eager/dynamic):** "(the kit's default)" is ambiguous. The plan never says which discovery mode the server runs in today or after the change, which matters for R10, R14 and the consumer.
- **Major · R14:** The rule asks for pinned versions and recorded migration steps. Its scenario instead tests that kit v0.4.0 alone changes no behaviour, a rule the requirement never states.
- **Nit · Terms (category) vs R8:** "every error text starts with [category]" is false for `server_error` text.
- **Nit · R3:** The plan doesn't say whether schemas are closed (`additionalProperties`). That decides whether "holding another branch's shape" can fail.
- **Nit · R2:** Edge replies are validated "in both modes", but D4's schemas depend on transport, and R2 doesn't mention transports.
- **Nit · Risks:** "~40 s per Python" implies a Python version matrix that the plan never mentions. D7 doesn't discuss CI time.
- **Nit · Rollback:** It doesn't say what happens to a v0.2.0 tag that mx-knowledge has already pinned. v0.3.0 is mentioned only here.
- **Nit · R13:** It doesn't say how the error-code list is "generated from the models".
- **Nit · R14, R15, D8:** The kit-adoption migration and the client migration notes are both called "migration".
- **Nit · R15:** The scenario checks only the version, not the shipped notes.
- **Nit · R6:** `_meta` parity appears only here.
- **Nit · Why:** "today that needs prose (notes.md#audit)" can't be read without notes.md.

## Readability

No sentence passes 40 words. The longest are in the Summary (about 37 words) and in the Terms entries for "the kit" and "category".

- **Nit · Summary:** I had to reread the last sentence, which uses "both" twice with different meanings.
- **Nit · Summary:** I had to reread "This plan pins … existing category" (about 37 words, three actions).
- **Nit · Why:** "today that needs prose" needed a reread.
- **Nit · D5:** "drift is `backend_incompatible` at the boundary" needed a reread.
- **Nit · D3:** "changes the wire for no reader" needed a reread.
- **Nit · D6:** "Rejected: backend codes as code (owner: ~25 values that grow)" is too compressed.
- **Nit · Risks bullet 2:** "sends a value the schema enumerates" reads as the opposite of the risk; presumably it means a value the schema doesn't list.
- **Nit · Risks bullet 4:** Two separate risks are packed into one bullet.
- **Nit · Terms (the kit):** The entry also defines FastMCP.
- **Nit · Terms (category):** The entry also defines "backend code".
- **Nit · Terms, What changes, D6:** The error envelope is described three times, with slightly different detail.
- **Nit · Terms, R9:** "Job failures are successes" is stated twice.
- **Nit · What changes, D1, R14:** The version pin is stated three times.
- **Nit · General:** "mode" means both discovery mode and transcript `mode`.
- **Nit · What changes:** "BREAKING (additive)" contradicts itself without an explanation.
- **Nit · Assumptions:** The last bullet is a process decision, not an assumption.
- **Nit · Requirements with more than one rule:**
  - R1: typed schema, plus "never an open object".
  - R5: equal entries, plus exact-name result first.
  - R7: `isError`, plus unchanged text, plus envelope.
  - R8: four separate rules.
  - R10: five behaviours.
  - R11: both modes, plus three clients.
  - R12: five capabilities.
  - R14: pin, plus record.
  - R15: version, plus notes.
