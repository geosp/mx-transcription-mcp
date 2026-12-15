I read only /home/geo/develop/mx-transcription-mcp/docs/plans/2026-12-14-transcribe-url/plan.md, and opened no linked files. For Pass 1 I read only the Summary (lines 15-34), then the whole file.

## From the Summary

The change adds a `transcribe_url` tool. It hands a media link (YouTube or anything yt-dlp supports) to a new backend endpoint, and the backend downloads the media, so neither this server nor the user's machine fetches anything. It is also urgent: the backend that added this endpoint creates jobs whose source fields can be null, and v0.2.0 of this server fails a whole job list when one is present. So the plan widens every tool to accept such jobs and ships 0.3.0. Repeat calls are de-duplicated only through the backend's `Idempotency-Key`. The main risk is that if this server normalizes URLs differently from the backend, the same link produces a different key and a second job.

## From the whole plan

The plan pins the server to backend commit `c173370` and teaches its backend client about URL jobs: `submit_url`, nullable source file fields, `source.url`, and the `url_ingestion` capability. It adds `transcribe_url` (scope `write`, same reply on both transports), checks the capability before sending, and maps backend refusals to error categories. Idempotency works by deriving the key from the normalized URL plus settings, with a resubmit chain for failed or cancelled jobs. Every job-showing tool, the failure guidance, discovery text, docs and contracts are updated, and links must never be logged. The motivation has two parts. Agents currently cannot use links without running a downloader locally. And the backend's new URL jobs already break v0.2.0's list, reuse-scan and wait paths. Released as 0.3.0.

## How the existing system works, per this plan

The server (v0.2.0) is an MCP front end to the mx-transcription backend, over two transports (one is HTTP with token scopes; the other is implied to be local). `transcribe_media` submits files: locally it seems to upload directly, and over HTTP it returns an upload link. Before uploading it runs a "reuse scan" of recent jobs to avoid re-uploading an identical file. It also has a resubmit chain keyed on the failed job's id. Every reply is a typed, schema-validated contract, and the server's schemas are never stricter than its backend client. The backend client currently requires non-null `filename`, `size_bytes` and `sha256`, so one URL job makes `list_transcriptions` fail with `backend_incompatible`, silently stops the reuse scan, and makes waits skip that job's events. The server fetches backend capabilities (for `check_submission`). Error text passes through `scrub`, which removes URLs.

## Summary vs plan

- Major · Summary: it says only that "the server rejects a whole job list". Why says the breakage also silently stops `transcribe_media`'s reuse scan and makes waits skip events. Those quieter failures are the stronger reason to ship.
- Major · Summary / Rollout & rollback: the Summary does not say rollback is one-way. Rollout says that once a URL job exists, v0.2.0 is broken and you must fix forward. Taken together, the backend is said to have shipped today, so v0.2.0 may already be broken in production. The Summary names the key mismatch as the main risk and skips this one.
- Major · Summary / What changes / D6: the Summary does not mention that the schema change is labelled **BREAKING** for clients that validate against a pinned 0.2.0 schema.
- Major · Summary / R8: R8 changes `transcribe_media`, which must now reject a link in `path` or `file_names` with `invalid`. Neither the Summary nor What changes lists this behaviour change to an existing tool.
- Nit · Summary: the capability gate (refuse without sending when `url_ingestion` is absent or disabled, R4) appears only in the diagram, not in the text.
- Nit · Summary: the "secrets in signed links" concern (R9, Risks) is a second real risk and is not mentioned.
- Nit · Summary: "through the backend's `Idempotency-Key` alone": "alone" only makes sense as a contrast with the file reuse scan, which the Summary never mentions.

## Sections I couldn't paraphrase

No section was impossible to paraphrase. The nearest is Phases: it lists one phase with "0/10" tasks, but the tasks are not in the plan and the phase document is not linked. I can say that there are ten tasks, not what they are or in what order. This is logged as Major under item 6 rather than as a Blocker.

## Undefined project-specific terms

- Major · Terms (last bullet): "Job view, reply model, category, backend code, error envelope, edge reply, eager / dynamic discovery" are all deferred to the earlier plan. Category and backend code can be guessed from use (`invalid`, `conflict` / `ingestion_disabled`). "Edge reply" and "error envelope" are never used in this plan.
- Major · R10: "both transports in both modes" is never defined. The transports are never named (HTTP is implied in D1 and R8; the other is presumably local, from `TranscribeMediaLocalReply`). "Modes" presumably means eager/dynamic discovery, but the plan never says so.
- Major · D4: `check_submission` is never explained.
- Major · D5: `waited_out` is never explained. It implies `transcribe_url` can wait on the job, but no wait input is described.
- Nit · Risks: `scrub` is never introduced.
- Nit · R2: "ref" ("the reply has the same ref") is never defined.
- Nit · Summary diagram / R6: "wait" (a tool? a parameter?) is never defined.
- Nit · What changes / R10: "the contract client", "the contracts page" and "contract pin" are never defined.
- Nit · Assumptions: "the live run" is never defined.
- Nit · Why / D2: "file reuse scan" is only partly explained, inside a Rejected clause in D2.
- Nit · Terms / D2 / Links: "decision-log entry 4/16/17": the meaning comes only from short parentheticals in Links. Entry 17's rule ("never stricter than the backend client") is needed to follow D3.
- Nit · R8: "scope `write`" and HTTP token scopes are not explained.
- Nit · R6/R10: "the fake backend" and "recorded reply scenarios" are not explained.

## Disconnects

- Blocker · D2 / Terms "the key" / R2: the tool's inputs are never listed. "Settings" is used throughout (R2, D2, the diagram), and the key is built from "the same material the backend fingerprints", with "Details: notes.md#d2". The main-risk mechanism (the key composition) therefore cannot be implemented or checked from this document. R2 depends on it too.
- Major · Terms "resubmit chain" / R3 / D2: resubmitting "derives the next key from that job's id", but D2 rules out any reuse scan for links. The plan never says how `transcribe_url` learns the failed job's id. Presumably it submits under the original key, gets the replayed failed job, derives a new key from it, and repeats along the chain. That mechanism is not described, and neither is how it terminates.
- Major · D2 / Assumptions / Risks: the plan never explains why the client's normalization has to match the backend's exactly, or what happens if it is coarser. If two different requests share one key, does the backend reject or conflict? The plan says "only a second job, never a wrong one", which holds only if the backend refuses a known key with a different request. The Terms entry describes only the same-request case.
- Major · Phases: there is one phase with 10 tasks, no task list and no link to the phase document, so a person cannot follow the work order from this plan.
- Major · What changes / D6: What changes labels the change **BREAKING**. D6 calls it "widen[ing] a type" and justifies 0.3.0 only by "it adds a tool". The version rationale ignores the breaking part.
- Nit · Terms `url_ingestion`: `max_bytes` and `max_duration_seconds` are introduced but nothing uses them (no pre-check, only shown by `describe_backend`).
- Nit · R5: the 2048-character limit has no stated source (is it the backend's limit or the server's choice?).
- Nit · R5 / R9: the backend's 422 "reason" for a URL with credentials is passed back to the agent. The plan does not say whether it goes through `scrub` or could echo the credentials.
- Nit · Assumptions: the plan says "Not `security`" while R9 exists to protect secrets in signed links. The reasoning covers only SSRF.
- Nit · Rollout & rollback: deploy ordering against a backend that is already live (the plan says it shipped today) is not addressed.

## Readability

- Major · R5: the requirement holds several rules: scheme, host, length, and mapping the backend's 422 to `invalid`. The 422 scenario tests a different rule from the title, and "no host" has no scenario.
- Major · R8: three unrelated rules in one requirement: discovery ranking, `transcribe_media` rejecting links, and scope hiding.
- Nit · R6: one requirement covers four behaviours (list, status, reuse scan, waits).
- Nit · Summary: I had to reread "The same backend change also breaks v0.2.0 as soon as one URL job exists: its source fields are null ... and the server rejects a whole job list holding one" (about 40 words). It is unclear whether "its" means the job's or v0.2.0's, and what "holding one" refers to.
- Nit · Why: "Its URL jobs carry null `filename`, `size_bytes` and `sha256`, which v0.2.0's backend client requires: one such job makes ..." is about 45 words. "Its" refers back to mx-transcription#3, and "requires" means "requires to be non-null". I had to reread it.
- Nit · D2: "Rejected: the reuse scan files use (it exists because ...)" is a garden path ("files" reads as a verb) and about 40 words long.
- Nit · D3: "the backend's change is the floor": I had to reread it to infer that it means the schema must be at least as permissive as the backend.
- Nit · D1: "upload link" (HTTP `transcribe_media`'s reply) clashes with the defined term "link" (the user's media URL).
- Nit · R7: "the next action is that code's" is vague: whose guidance, with what content?
- Nit · Summary / Why / Terms / D3 / R6: "source file fields null until the download lands, and for good if it fails" is stated four or five times.
- Nit · Summary / R1 / Non-goals / Assumptions: "the server opens no connection to the link's host" is stated four times.
- Nit · Summary / D2 / Assumptions / Risks: the normalization-drift risk is stated four times in slightly different words.
