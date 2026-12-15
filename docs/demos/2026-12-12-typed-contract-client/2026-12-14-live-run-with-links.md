# Contract client: live run, 2026-12-14

- mx-transcription-mcp 3bc0cd0, mx-transcription f189bae
- Media: mercado.wav (22 s of synthetic Spanish speech), and broken.mp4 (the first 4 KiB of mercado.mp4), made as [the demos README](../README.md) says

## Contract client: stdio, eager mode

Server: mx-transcription 0.2.1.

### Discovery

- describe_backend: tools/list; outputSchema with 13 properties
- transcribe_media: tools/list; outputSchema with 25 properties
- transcribe_url: tools/list; outputSchema with 23 properties
- get_work_status: tools/list; outputSchema with 21 properties
- list_transcriptions: tools/list; outputSchema with 7 properties
- get_transcript: tools/list; outputSchema with 17 properties
- get_artifact: tools/list; outputSchema with 9 properties
- cancel_transcription: tools/list; outputSchema with 20 properties
- PASS: the server is in eager mode; tools are called directly

### Submit and wait

- PASS: describe_backend: backend 0.1.0, default engine faster-whisper, transport stdio
- transcribe_media(mercado.wav): transcription:e4545bd500234ac79cdb098e50cbf59b, complete, reused True, replayed False
- transcribe_media(broken.mp4): transcription:fa1f6ff99d8e41fab403fc5d960716fb, queued, reused False, replayed False
- PASS: transcription:e4545bd500234ac79cdb098e50cbf59b is complete
- PASS: list_transcriptions: 5 of 35, next offset 5

### Link

- link: https://youtu.be/By_HHhNTX_U
- transcribe_url: transcription:75385ce77aac4e1aa0c838a739295260, queued, reused False, replayed False
- PASS: transcription:75385ce77aac4e1aa0c838a739295260 (from a link) is complete
- PASS: segments: all 171, in order, read in 86 pieces of at most 2
- PASS: transcribe_url with the same link again: the same ref, reused

### Read every piece by cursor

- PASS: segments: all 7, in order, read in 4 pieces of at most 2
- PASS: text: all 347 characters, as summary.character_count says, read in 2 pieces of at most 200 with no gap or overlap

### Artifact

- PASS: srt saved at <output>/mercado-e4545bd5.srt: its size and SHA-256 match the reply

### A failed job is a reply, not an error

- PASS: get_work_status(transcription:fa1f6ff99d8e41fab403fc5d960716fb): isError false, status failed, the job's error.code media_invalid

### A coded error

- PASS: get_transcript(transcription:fa1f6ff99d8e41fab403fc5d960716fb): isError true, error.code not_ready, details keys ['next_action']

### Cancel, delete and configure

- delete_transcription: tools/list; outputSchema with 3 properties
- configure_engines: tools/list; outputSchema with 4 properties
- transcribe_media(mercado.wav): transcription:9fe41b1136354c8881c4b6b88b3a7a31, queued, reused False, replayed False
- PASS: cancel_transcription(transcription:9fe41b1136354c8881c4b6b88b3a7a31): complete (it finished before the cancellation reached it)
- PASS: delete_transcription(transcription:9fe41b1136354c8881c4b6b88b3a7a31): deleted
- PASS: get_work_status of the deleted job: status not_found
- PASS: configure_engines: the default engine stays faster-whisper, and the enabled engines stay faster-whisper

### Result

109 replies from 10 tools validated against their outputSchema; 0 failed check(s).

## Contract client: stdio, dynamic mode

Server: mx-transcription 0.2.1.

### Discovery

- describe_backend: first hit of search_tools; outputSchema with 13 properties
- transcribe_media: first hit of search_tools; outputSchema with 25 properties
- transcribe_url: first hit of search_tools; outputSchema with 23 properties
- get_work_status: first hit of search_tools; outputSchema with 21 properties
- list_transcriptions: first hit of search_tools; outputSchema with 7 properties
- get_transcript: first hit of search_tools; outputSchema with 17 properties
- get_artifact: first hit of search_tools; outputSchema with 9 properties
- cancel_transcription: first hit of search_tools; outputSchema with 20 properties
- PASS: the server is in dynamic mode; tools are called through call_tool

### Submit and wait

- PASS: describe_backend: backend 0.1.0, default engine faster-whisper, transport stdio
- transcribe_media(mercado.wav): transcription:e4545bd500234ac79cdb098e50cbf59b, complete, reused True, replayed False
- transcribe_media(broken.mp4): transcription:2d06baff7c5a414d9038161d72494298, queued, reused False, replayed False
- PASS: transcription:e4545bd500234ac79cdb098e50cbf59b is complete
- PASS: list_transcriptions: 5 of 37, next offset 5

### Link

- link: https://youtu.be/By_HHhNTX_U
- transcribe_url: transcription:75385ce77aac4e1aa0c838a739295260, complete, reused True, replayed False
- PASS: transcription:75385ce77aac4e1aa0c838a739295260 (from a link) is complete
- PASS: segments: all 171, in order, read in 86 pieces of at most 2
- PASS: transcribe_url with the same link again: the same ref, reused

### Read every piece by cursor

- PASS: segments: all 7, in order, read in 4 pieces of at most 2
- PASS: text: all 347 characters, as summary.character_count says, read in 2 pieces of at most 200 with no gap or overlap

### Artifact

- PASS: srt saved at <output>/mercado-e4545bd5.srt: its size and SHA-256 match the reply

### A failed job is a reply, not an error

- PASS: get_work_status(transcription:2d06baff7c5a414d9038161d72494298): isError false, status failed, the job's error.code media_invalid

### A coded error

- PASS: get_transcript(transcription:2d06baff7c5a414d9038161d72494298): isError true, error.code not_ready, details keys ['next_action']

### Cancel, delete and configure

- delete_transcription: first hit of search_tools; outputSchema with 3 properties
- configure_engines: first hit of search_tools; outputSchema with 4 properties
- transcribe_media(mercado.wav): transcription:228e991f351743a698eeeb1d9261904f, queued, reused False, replayed False
- PASS: cancel_transcription(transcription:228e991f351743a698eeeb1d9261904f): complete (it finished before the cancellation reached it)
- PASS: delete_transcription(transcription:228e991f351743a698eeeb1d9261904f): deleted
- PASS: get_work_status of the deleted job: status not_found
- PASS: configure_engines: the default engine stays faster-whisper, and the enabled engines stay faster-whisper

### Result

108 replies from 10 tools validated against their outputSchema; 0 failed check(s).

## Contract client: http, eager mode

Server: mx-transcription 0.2.1.

### Discovery

- describe_backend: tools/list; outputSchema with 13 properties
- transcribe_media: tools/list; outputSchema with 10 properties
- transcribe_url: tools/list; outputSchema with 23 properties
- get_work_status: tools/list; outputSchema with 21 properties
- list_transcriptions: tools/list; outputSchema with 7 properties
- get_transcript: tools/list; outputSchema with 17 properties
- get_artifact: tools/list; outputSchema with 11 properties
- cancel_transcription: tools/list; outputSchema with 20 properties
- check_upload: tools/list; outputSchema with 6 properties
- PASS: the server is in eager mode; tools are called directly

### Submit and wait

- PASS: describe_backend: backend 0.1.0, default engine faster-whisper, transport http
- transcribe_media(file_names): upload 5a84bd47fa6fbc52, http://127.0.0.1:8331/uploads/<token>, expires in 900 s
- PASS: PUT mercado.wav: 200
- PASS: PUT broken.mp4: 200
- check_upload: done, {"broken.mp4": {"job_status": "queued", "ref": "transcription:88c3c0383a704ab88af4f081d6649b4d", "replayed": false, "size_bytes": 4096, "status": "done"}, "mercado.wav": {"job_status": "queued", "ref": "transcription:46d3073fbb5949ea930e0a1bc5a79d0d", "replayed": false, "size_bytes": 819040, "status": "done"}}
- PASS: mercado.wav became a job
- PASS: broken.mp4 became a job
- PASS: transcription:46d3073fbb5949ea930e0a1bc5a79d0d is complete
- PASS: list_transcriptions: 5 of 39, next offset 5

### Link

- link: https://youtu.be/By_HHhNTX_U
- transcribe_url: transcription:75385ce77aac4e1aa0c838a739295260, complete, reused True, replayed False
- PASS: transcription:75385ce77aac4e1aa0c838a739295260 (from a link) is complete
- PASS: segments: all 171, in order, read in 86 pieces of at most 2
- PASS: transcribe_url with the same link again: the same ref, reused

### Read every piece by cursor

- PASS: segments: all 7, in order, read in 4 pieces of at most 2
- PASS: text: all 347 characters, as summary.character_count says, read in 2 pieces of at most 200 with no gap or overlap

### Artifact

- PASS: srt downloaded from http://127.0.0.1:8331/files/<token>/mercado-46d3073f.srt: its size and SHA-256 match the reply

### A failed job is a reply, not an error

- PASS: get_work_status(transcription:88c3c0383a704ab88af4f081d6649b4d): isError false, status failed, the job's error.code media_invalid

### A coded error

- PASS: get_transcript(transcription:88c3c0383a704ab88af4f081d6649b4d): isError true, error.code not_ready, details keys ['next_action']

### Cancel, delete and configure

- delete_transcription: tools/list; outputSchema with 3 properties
- configure_engines: tools/list; outputSchema with 4 properties
- transcribe_media(file_names): upload 25de3d7cb7522832, http://127.0.0.1:8331/uploads/<token>, expires in 900 s
- PASS: PUT mercado.wav: 200
- check_upload: done, {"mercado.wav": {"job_status": "queued", "ref": "transcription:d6e63a6bacd647e68bf418feab74c74f", "replayed": false, "size_bytes": 819040, "status": "done"}}
- PASS: mercado.wav became a job
- PASS: cancel_transcription(transcription:d6e63a6bacd647e68bf418feab74c74f): complete (it finished before the cancellation reached it)
- PASS: delete_transcription(transcription:d6e63a6bacd647e68bf418feab74c74f): deleted
- PASS: get_work_status of the deleted job: status not_found
- PASS: configure_engines: the default engine stays faster-whisper, and the enabled engines stay faster-whisper

### Result

109 replies from 11 tools validated against their outputSchema; 0 failed check(s).

## Contract client: http, dynamic mode

Server: mx-transcription 0.2.1.

### Discovery

- describe_backend: first hit of search_tools; outputSchema with 13 properties
- transcribe_media: first hit of search_tools; outputSchema with 10 properties
- transcribe_url: first hit of search_tools; outputSchema with 23 properties
- get_work_status: first hit of search_tools; outputSchema with 21 properties
- list_transcriptions: first hit of search_tools; outputSchema with 7 properties
- get_transcript: first hit of search_tools; outputSchema with 17 properties
- get_artifact: first hit of search_tools; outputSchema with 11 properties
- cancel_transcription: first hit of search_tools; outputSchema with 20 properties
- check_upload: first hit of search_tools; outputSchema with 6 properties
- PASS: the server is in dynamic mode; tools are called through call_tool

### Submit and wait

- PASS: describe_backend: backend 0.1.0, default engine faster-whisper, transport http
- transcribe_media(file_names): upload 09dd1e2a59be0fb1, http://127.0.0.1:8331/uploads/<token>, expires in 900 s
- PASS: PUT mercado.wav: 200
- PASS: PUT broken.mp4: 200
- check_upload: done, {"broken.mp4": {"job_status": "queued", "ref": "transcription:471aa53f15354b45a80db087e1fb38ec", "replayed": false, "size_bytes": 4096, "status": "done"}, "mercado.wav": {"job_status": "queued", "ref": "transcription:9ced356e28df48c4becfedc9f1e0605f", "replayed": false, "size_bytes": 819040, "status": "done"}}
- PASS: mercado.wav became a job
- PASS: broken.mp4 became a job
- PASS: transcription:9ced356e28df48c4becfedc9f1e0605f is complete
- PASS: list_transcriptions: 5 of 41, next offset 5

### Link

- link: https://youtu.be/By_HHhNTX_U
- transcribe_url: transcription:75385ce77aac4e1aa0c838a739295260, complete, reused True, replayed False
- PASS: transcription:75385ce77aac4e1aa0c838a739295260 (from a link) is complete
- PASS: segments: all 171, in order, read in 86 pieces of at most 2
- PASS: transcribe_url with the same link again: the same ref, reused

### Read every piece by cursor

- PASS: segments: all 7, in order, read in 4 pieces of at most 2
- PASS: text: all 347 characters, as summary.character_count says, read in 2 pieces of at most 200 with no gap or overlap

### Artifact

- PASS: srt downloaded from http://127.0.0.1:8331/files/<token>/mercado-9ced356e.srt: its size and SHA-256 match the reply

### A failed job is a reply, not an error

- PASS: get_work_status(transcription:471aa53f15354b45a80db087e1fb38ec): isError false, status failed, the job's error.code media_invalid

### A coded error

- PASS: get_transcript(transcription:471aa53f15354b45a80db087e1fb38ec): isError true, error.code not_ready, details keys ['next_action']

### Cancel, delete and configure

- delete_transcription: first hit of search_tools; outputSchema with 3 properties
- configure_engines: first hit of search_tools; outputSchema with 4 properties
- transcribe_media(file_names): upload 9c95eab55ad2d14c, http://127.0.0.1:8331/uploads/<token>, expires in 900 s
- PASS: PUT mercado.wav: 200
- check_upload: done, {"mercado.wav": {"job_status": "queued", "ref": "transcription:b6e6b7f8a2314ae687ca3588056b57a2", "replayed": false, "size_bytes": 819040, "status": "done"}}
- PASS: mercado.wav became a job
- PASS: cancel_transcription(transcription:b6e6b7f8a2314ae687ca3588056b57a2): cancelled
- PASS: delete_transcription(transcription:b6e6b7f8a2314ae687ca3588056b57a2): deleted
- PASS: get_work_status of the deleted job: status not_found
- PASS: configure_engines: the default engine stays faster-whisper, and the enabled engines stay faster-whisper

### Result

109 replies from 11 tools validated against their outputSchema; 0 failed check(s).

## Sign-off

I ran the four runs above against a real mx-transcription stack. Each ends with 0 failed checks,
so every reply was validated against its tool's outputSchema, over stdio and HTTP, in both
discovery modes. The Link step carried the link through `transcribe_url`, waited out the download
and the job, read the 171-segment transcript in 86 cursor pieces, and a repeat of the same link
returned the same job. The leak check found no token, key or local path in this record.

Signed off: Geovanny Fajardo, 2026-12-15
