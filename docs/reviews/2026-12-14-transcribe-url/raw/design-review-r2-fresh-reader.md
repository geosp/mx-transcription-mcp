I read `/home/geo/develop/mx-transcription-mcp/docs/plans/2026-12-14-transcribe-url/plan.md` and nothing else. For Pass 1 I read only lines 1-37, which end at the Summary and its flowchart. For Pass 2 I read the whole file.

# Pass 1

## From the Summary
A new `transcribe_url` tool hands a link (YouTube, or any site yt-dlp supports) to a new backend route, `from-url`. The backend downloads the media, so this server never touches the link and the user installs nothing. Calling again with the same link (compared exactly) returns the same job, the way file submissions already work. The backend change that added this route also breaks the current server, v0.2.0: a URL job has no file name, size or hash. So every tool is updated to handle URL jobs, `transcribe_media` refuses links, and the release is 0.3.0, which is breaking for clients that validate against the old schemas. The main risks are that a link containing an access token is visible to every client, and that v0.2.0 breaks if anyone submits a link before 0.3.0 is deployed. Rollback is one-way once a URL job exists.

# Pass 2

## From the whole plan
The server gains a `write`-scoped `transcribe_url` tool. It checks the link (http(s) only, has a host, at most 2048 characters) and checks that the backend's capabilities advertise `url_ingestion`. Then it forwards the link to `POST /api/v1/transcriptions/from-url` under an idempotency key built from the trimmed link and the settings. A reuse scan that matches `source.url` exactly finds earlier jobs, and `resubmit=true` replaces a failed or cancelled job. The backend client and every reply model change so that `filename`, `size_bytes` and `sha256` can be null and `source.url` appears on URL jobs. `transcribe_media` refuses links, and failure guidance covers the new error codes. Links are shown to all clients but never logged. The release is 0.3.0. The rollout keeps the backend's fetcher off until 0.3.0 is deployed.

## How the existing system works, per this plan
v0.2.0 is a stateless MCP server in front of the mx-transcription backend.
- **Transports and discovery:** it runs over stdio (local) or HTTP (bearer tokens with read/write/delete/admin scopes), with eager or dynamic tool discovery.
- **Submitting:** `transcribe_media` takes a local path, or over HTTP returns an upload link. Every submission passes `check_submission`, which reads the backend's capabilities and the engine's features.
- **Duplicates and retries:** a reuse scan over the newest 200 jobs finds an identical earlier job. An `Idempotency-Key` derived from the file and settings makes lost replies safe to retry. A resubmit chain derives a new key from a failed job's id. Write tools can wait up to 60 s.
- **Typed replies:** each tool's reply is a typed model whose JSON Schema is its `outputSchema`, and a contracts page is generated from these models.
- **What breaks:** the backend client requires `filename`, `size_bytes` and `sha256`. That is why URL jobs break listing, reuse and waits.

## 3. Summary vs plan
- **Major** · Summary vs Why (refers to notes.md#breakage): the Summary says v0.2.0 "fails `list_transcriptions`, silently stops reusing identical file jobs, and lets waits run out". The plan never explains how a null file field causes the second and third effects. The Summary is the only place these three failures are named.
- **Major** · Summary flowchart vs R3: the flowchart shows a failed job with `resubmit` and an active or complete job, but not a failed job without `resubmit`. The plan doesn't specify that path anywhere either (see item 6).
- **Nit** · Summary "Rollback is one-way once a URL job exists" vs Rollout & rollback: the plan says rollback works "only while no URL job is among the jobs it lists or scans", which suggests it becomes possible again once URL jobs fall out of that window.
- **Nit** · Summary "**breaking** ... release is `0.3.0`": the Summary does not say why a breaking change is a minor bump. D7 doesn't make it clear either (see item 6).
- **Nit** · Summary: "v0.2.0" first appears without saying it is this server's current version. The backend also has a version (0.1.0, D4).

## 4. Sections I couldn't paraphrase (Blockers)
No findings. Every section can be paraphrased. One clause in D2, the "a link failed 3 times" rationale, could not be paraphrased; it is listed under item 6 rather than counted as a blocked section.

## 5. Terms used but never explained
- **Major** · D2: "salted as file keys are". The salt is never defined, and the key's exact construction is deferred to notes.md#d2.
- **Nit** · What changes / Terms "fake backend": "the backend pin" / "the pin" / "contract pin" (Impact) are not defined (presumably a pinned backend API spec).
- **Nit** · Risks: "spooled submissions" is not defined.
- **Nit** · Terms `check_submission`: "the engine's live features" ("engine" is undefined here; it is also an argument in D1).
- **Nit** · Assumptions: "uncoded 5xx" is not defined.
- **Nit** · Assumptions: "the live run" is not defined (presumably the contract client run against the real backend).
- **Nit** · R4/R8: "next action" and "resubmit hint" are reply fields from v0.2.0 that are not described.
- **Nit** · R4/R5/R6/D4: the server error codes (`invalid`, `conflict`, `backend_incompatible`) versus the "backend code" are not explained as two layers.
- **Nit** · R10 / What changes: the `file_names` parameter of `transcribe_media` is not explained.
- **Nit** · R7: "their text names the link" ("text" versus structured reply is not defined).
- **Nit** · Rollout: the fetcher and `FETCHER_URL` are backend configuration, and the plan does not say who operates the backend.
- **Nit** · D5: `TranscribeMediaLocalReply` and its `uploads` field are not described.
- **Nit** · D6: "Rejected (owner)" does not say who the owner is.

## 6. Places where parts don't connect
- **Major** · R3 / flowchart: the plan never says what happens when the newest job for a link is failed or cancelled and `resubmit` is false. Presumably the failed job is returned, but it is never stated or tested.
- **Major** · D2 and R3: "no scan (a link failed 3 times could never be resubmitted)" and R3's "failed three times in a row". Neither explains why three, or why resubmitting fails without a scan; D2 defers to notes.md#d2. The rejected-alternative rationale only makes sense with that outside detail.
- **Major** · Why / Summary: the breakage mechanism (why reuse silently stops and why waits run out) is only in notes.md#breakage. The Rollout ordering and R7's second and third scenarios depend on it.
- **Major** · D7: "widen output types, which a validating client pinned to 0.2.0 rejects ... that makes it a minor release." This assumes a versioning policy (breaking means a minor bump, presumably because the project is pre-1.0) that is never stated. "The contracts page's Versioning section gains the rule" does not say which rule.
- **Nit** · Risks: "(task 3.1)", but the Phases table has a single phase, 01, with 12 tasks, so there is no task 3.1.
- **Nit** · Terms "URL job" / D2 / R5: "trimmed of surrounding spaces" does not say who trims. If the backend trims and the reuse scan matches `source.url` exactly, the server must trim the same way. The plan also doesn't say whether R5's 2048-character limit applies before or after trimming.
- **Nit** · What changes vs R8: R8 includes `media_invalid`, but What changes lists only `media_unavailable`, `media_too_large` and `ingestion_disabled`. The plan doesn't say whether `media_invalid` is new or existing.
- **Nit** · R8 "never a file" vs R4's `ingestion_disabled` guidance ("transcribe a downloaded file with `transcribe_media`"): this is consistent only because one covers refusals and the other covers failed jobs, and the plan doesn't point that out.
- **Nit** · R7 fourth scenario: "named from the file name the backend gave the download" does not say what gets named (artifact file names?).
- **Nit** · Rollout step 2: "Against an older backend every tool keeps working" is a compatibility claim inside a deployment step and does not relate to the step's action.
- **Nit** · Rollback: the plan does not say whether URL jobs can be deleted, or how long they stay in the scan/list window. Without that, "fix forward" versus rollback can't be judged.
- **Nit** · Assumptions: "Resends follow the file rules ... at most 3×" is a mechanism R2 relies on, not an assumption.

## 7. Readability
- **Major** · R7: titled "Every tool shows a URL job", but it holds four rules. Two of them (the file reuse scan still works, and waits follow a URL job to completion) are about correct behaviour, not about showing a job. These are exactly the Summary's breakages and should be separate requirements.
- **Nit** · D2 first sentence (about 40 words, nested qualifiers): I had to reread it.
- **Nit** · D2 "Rejected:" sentence (about 40 words, two parentheticals): I had to reread it.
- **Nit** · D1 "Rejected: a `url` argument (a third reply shape ..., whose HTTP reply is an upload link, and a tool name that hides links)": I had to reread it.
- **Nit** · D4 "Missing: `backend_incompatible`. `enabled: false`: a `conflict` error ...": these fragments are hard to parse.
- **Nit** · D6 "Rejected (owner): the full link only to the submitter, with scheme, host and path elsewhere (...)": "elsewhere" means "to other clients", and I had to reread it to see that.
- **Nit** · D7 first sentence: I had to reread it to follow the jump from "breaking" to "minor".
- **Nit** · Summary "Repeat calls find or replay the same job": "find" versus "replay" means the reuse scan versus the idempotency key, which is unclear before Terms.
- **Nit** · Duplication: D4 restates R4's three cases almost word for word.
- **Nit** · Duplication: "breaking only on URL jobs" appears in What changes and again in D7.
- **Nit** · Duplication: "file fields null until the download lands" appears in Terms and again in What changes.
- **Nit** · R4 holds two rules: no `url_ingestion` gives `backend_incompatible`, and disabled ingestion (or a backend 409) gives `conflict`.
- **Nit** · R5 holds three checks: scheme, host and length.
- **Nit** · R11 holds two rules: hidden from listings and refused when called.
- **Nit** · R13 holds two rules: replies validate, and the contracts page has no drift (stated only in the scenario).
- **Nit** · R3 holds two rules: replace failed or cancelled jobs, return active or complete ones. There is also no scenario for a cancelled job.
