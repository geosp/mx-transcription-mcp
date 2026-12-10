# Real-backend run

Backend http://127.0.0.1:8020; media from MXT_DEMO_MEDIA (synthetic speech, see README.md).

## stdio

Server: `mx-transcription-mcp --mode stdio`, file roots = the media folder, backend http://127.0.0.1:8020.

Advertised tools (dynamic discovery): ['call_tool', 'get_instructions', 'search_tools']

### 1. describe_backend


`stdio` **describe_backend**({}) in 0.0 s
```
mx-transcription 0.1.0 (API v1, transcript schema 1.0), ready.
Default engine faster-whisper; running: faster-whisper.
Uploads up to 2147483648 bytes and 21600 s of media.
Next action: Call transcribe_media with a file and, if needed, a language the engine supports.
```
```json
{
 "name": "faster-whisper",
 "state": "running",
 "model": "base",
 "model_version": "ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66",
 "capabilities_source": "engine"
}
```
languages: 100, detection True, word timestamps True, options ['beam_size', 'initial_prompt', 'temperature', 'vad_filter']
- PASS: the engine is running and its live capabilities are shown

### 2. transcribe_media, language detection, wait, repeat


`stdio` **transcribe_media**({
 "path": "<media>/lighthouse.mp3",
 "wait_s": 60
}) in 0.0 s
```
transcription:b6c9a202f79349efba2e3d063ae3bc06: an identical earlier transcription, complete.
Next action: Read it with get_transcript(ref='transcription:b6c9a202f79349efba2e3d063ae3bc06'), or save a file with get_artifact(ref='transcription:b6c9a202f79349efba2e3d063ae3bc06', format='srt'|'vtt'|'txt'|'json').
```
language en (detected, p=0.9726164937019348), 13 segments, 64.249188 s, inference 1.805 s
- PASS: detected English and completed

`stdio` **transcribe_media**({
 "path": "<media>/lighthouse.mp3"
}) in 0.0 s
```
transcription:b6c9a202f79349efba2e3d063ae3bc06: an identical earlier transcription, complete.
Next action: Read it with get_transcript(ref='transcription:b6c9a202f79349efba2e3d063ae3bc06'), or save a file with get_artifact(ref='transcription:b6c9a202f79349efba2e3d063ae3bc06', format='srt'|'vtt'|'txt'|'json').
```
- PASS: the same call returned the same job without uploading again

### 3. explicit language with word timestamps


`stdio` **transcribe_media**({
 "path": "<media>/mercado.wav",
 "language": "es",
 "word_timestamps": true,
 "wait_s": 60
}) in 0.0 s
```
transcription:1f63ec6fe54b434fb4ff18bb6656e806: an identical earlier transcription, complete.
Next action: Read it with get_transcript(ref='transcription:1f63ec6fe54b434fb4ff18bb6656e806'), or save a file with get_artifact(ref='transcription:1f63ec6fe54b434fb4ff18bb6656e806', format='srt'|'vtt'|'txt'|'json').
```
- PASS: the Spanish file completed

`stdio` **get_transcript**({
 "ref": "transcription:1f63ec6fe54b434fb4ff18bb6656e806",
 "include_words": true,
 "limit": 2
}) in 0.0 s
```
transcription:1f63ec6fe54b434fb4ff18bb6656e806: language es, 21.932188 s, 4 segments, 53 words.
Segments 1-2 of 4 (0.0-13.4 s) are in `segments`.
Next action: For the next piece call get_transcript(ref='transcription:1f63ec6fe54b434fb4ff18bb6656e806', cursor='eyJqIjoiMWY2M2VjNmZlNTRiNDM0ZmI0ZmYxOGJiNjY1NmU4MDYiLCJtIjoic2VnbWVudHMiLCJvIjoyLCJ3Ijp0cnVlLCJuIjoyfQ').
```
```json
{
 "index": 0,
 "start_seconds": 0.0,
 "end_seconds": 6.26,
 "text": "Buenos días a todos. Hoy vamos a hablar en el mercado del pueblo, que a recana sábano por la",
 "words": [
  {
   "text": "Buenos",
   "start_seconds": 0.0,
   "end_seconds": 0.32,
   "probability": 0.40413132309913635
  },
  {
   "text": "días",
   "start_seconds": 0.32,
   "end_seconds": 0.6,
   "probability": 0.9600021243095398
  },
  {
   "text": "a",
   "start_seconds": 0.6,
   "end_seconds": 0.88,
   "probability": 0.9943441152572632
  },
  {
   "text": "todos.",
   "start_seconds": 0.88,
   "end_seconds": 1.22,
   "probability": 0.9991682767868042
  },
  {
   "text": "Hoy",
   "start_seconds": 1.74,
   "end_seconds": 1.94,
   "probability": 0.9710572361946106
  },
  {
   "text": "vamos",
   "start_seconds": 1.94,
   "end_seconds": 2.24,
   "probability": 0.9911165237426758
  },
  {
   "text": "a",
   "start_seco
…(cut)
```
- PASS: segments carry word timings and the requested language

### 4. a video file (MP4)


`stdio` **transcribe_media**({
 "path": "<media>/mercado.mp4",
 "wait_s": 60
}) in 0.0 s
```
transcription:bd25d4e8a0814c2baa50f83333ecfa18: an identical earlier transcription, complete.
Next action: Read it with get_transcript(ref='transcription:bd25d4e8a0814c2baa50f83333ecfa18'), or save a file with get_artifact(ref='transcription:bd25d4e8a0814c2baa50f83333ecfa18', format='srt'|'vtt'|'txt'|'json').
```
- PASS: the MP4 completed and the backend saw its video stream

### 5. get_transcript in bounded pieces, and a time range


`stdio` **get_transcript**({
 "ref": "transcription:b6c9a202f79349efba2e3d063ae3bc06",
 "mode": "text",
 "max_chars": 400
}) in 0.0 s
```
transcription:b6c9a202f79349efba2e3d063ae3bc06: language en, 64.249188 s, 13 segments, None words.
395 characters of text (0.0-28.400000000000002 s) are in `text`.
Next action: For the next piece call get_transcript(ref='transcription:b6c9a202f79349efba2e3d063ae3bc06', cursor='eyJqIjoiYjZjOWEyMDJmNzkzNDllZmJhMmUzZDA2M2FlM2JjMDYiLCJtIjoidGV4dCIsIm8iOjUsImsiOjQ5LCJjIjo0MDB9').
```
- PASS: piece 2 holds 400 <= 400 characters
- PASS: piece 3 holds 184 <= 400 characters
- PASS: 3 text pieces rebuild the backend's transcript text exactly (979 characters)

`stdio` **get_transcript**({
 "ref": "transcription:b6c9a202f79349efba2e3d063ae3bc06",
 "limit": 4
}) in 0.0 s
```
transcription:b6c9a202f79349efba2e3d063ae3bc06: language en, 64.249188 s, 13 segments, None words.
Segments 1-4 of 13 (0.0-16.2 s) are in `segments`.
Next action: For the next piece call get_transcript(ref='transcription:b6c9a202f79349efba2e3d063ae3bc06', cursor='eyJqIjoiYjZjOWEyMDJmNzkzNDllZmJhMmUzZDA2M2FlM2JjMDYiLCJtIjoic2VnbWVudHMiLCJvIjo0LCJuIjo0fQ').
```
- PASS: segments come 4 at a time with a cursor

`stdio` **get_transcript**({
 "ref": "transcription:b6c9a202f79349efba2e3d063ae3bc06",
 "start_seconds": 20,
 "end_seconds": 35
}) in 0.0 s
```
transcription:b6c9a202f79349efba2e3d063ae3bc06: language en, 64.249188 s, 13 segments, None words.
Segments 1-3 of 3 (16.2-35.400000000000006 s) are in `segments`.
Next action: That is the end. Save a file with get_artifact(ref, format='srt'|'vtt'|'txt') if the user wants one.
```
segments overlapping 20-35 s: [(16.2, 21.96), (21.96, 28.400000000000002), (28.400000000000002, 35.400000000000006)]
- PASS: every segment returned overlaps the range

### 6. get_artifact SRT and VTT (saved files)


`stdio` **get_artifact**({
 "ref": "transcription:b6c9a202f79349efba2e3d063ae3bc06",
 "format": "srt",
 "overwrite": true
}) in 0.0 s
```
Saved srt of transcription:b6c9a202f79349efba2e3d063ae3bc06 to /tmp/tmp16yur87x/out/lighthouse-b6c9a202.srt (1412 bytes, SHA-256 verified).
Next action: Give the user the path.
```
- PASS: srt: the saved file's size and SHA-256 match the backend's listing

`stdio` **get_artifact**({
 "ref": "transcription:b6c9a202f79349efba2e3d063ae3bc06",
 "format": "vtt",
 "overwrite": true
}) in 0.0 s
```
Saved vtt of transcription:b6c9a202f79349efba2e3d063ae3bc06 to /tmp/tmp16yur87x/out/lighthouse-b6c9a202.vtt (1533 bytes, SHA-256 verified).
Next action: Give the user the path.
```
- PASS: vtt: the saved file's size and SHA-256 match the backend's listing

`stdio` **get_artifact**({
 "ref": "transcription:b6c9a202f79349efba2e3d063ae3bc06",
 "format": "srt"
}) refused:
```
[invalid] lighthouse-b6c9a202.srt already exists in the output folder; nothing was written
Next action: Call again with overwrite=true to replace it, or choose another save_as.
```
- PASS: an existing file is not overwritten without overwrite=true

### 7. cancellation

A 43-minute file, cancelled once the engine is transcribing.

`stdio` **transcribe_media**({
 "path": "<media>/verylong.mp3"
}) in 0.1 s
```
transcription:877474fa97a04e0aad4704bff43c059d: a new transcription, queued (queued, 0%).
Next action: Wait for it with get_work_status(ref='transcription:877474fa97a04e0aad4704bff43c059d', wait_s=60).
```

before cancelling: running, transcribing, 13%

`stdio` **cancel_transcription**({
 "ref": "transcription:877474fa97a04e0aad4704bff43c059d",
 "wait_s": 60
}) in 6.1 s
```
transcription:877474fa97a04e0aad4704bff43c059d is cancelled.
Next action: The transcription was cancelled. To transcribe it anyway, call transcribe_media again with the same file and settings and resubmit=true; it submits a new job and leaves transcription:877474fa97a04e0aad4704bff43c059d as it is.
```
- PASS: the running job was cancelled

`stdio` **get_transcript**({
 "ref": "transcription:877474fa97a04e0aad4704bff43c059d"
}) refused:
```
[not_ready] transcription:877474fa97a04e0aad4704bff43c059d is cancelled; it has no transcript
Next action: get_work_status(ref='transcription:877474fa97a04e0aad4704bff43c059d') shows why and what to do.
```
- PASS: a cancelled job has no transcript: not_ready

`stdio` **delete_transcription**({
 "ref": "transcription:877474fa97a04e0aad4704bff43c059d",
 "confirm_ref": "transcription:877474fa97a04e0aad4704bff43c059d"
}) in 0.0 s
```
Deleted transcription:877474fa97a04e0aad4704bff43c059d.
Next action: Nothing more to do.
```
- PASS: the demo's cancelled job was deleted

A cancel sent right after submitting, while the job is still queued (mx-transcription#1, fixed in 8c229eb). resubmit=true, so an earlier cancelled job for the same file isn't returned instead.

`stdio` **transcribe_media**({
 "path": "<media>/long.mp3",
 "resubmit": true
}) in 0.0 s
```
transcription:b41145fa11f442cbaf74b482984055b8: a new transcription, queued (queued, 0%).
Next action: Wait for it with get_work_status(ref='transcription:b41145fa11f442cbaf74b482984055b8', wait_s=60).
```
- PASS: a new job was submitted

`stdio` **cancel_transcription**({
 "ref": "transcription:b41145fa11f442cbaf74b482984055b8",
 "wait_s": 60
}) in 1.0 s
```
transcription:b41145fa11f442cbaf74b482984055b8 is cancelled.
Next action: The transcription was cancelled. To transcribe it anyway, call transcribe_media again with the same file and settings and resubmit=true; it submits a new job and leaves transcription:b41145fa11f442cbaf74b482984055b8 as it is.
```
- PASS: a job cancelled while queued ends cancelled

### 8. failures


`stdio` **transcribe_media**({
 "path": "<media>/notes.mp3"
}) refused:
```
[invalid] file is not a supported audio or video format (WAV, MP3, FLAC, OGG/Opus, MP4/M4A/MOV, WebM/MKV, AVI, AIFF, WMA/WMV)
Next action: Send a supported audio or video file; describe_backend lists the extensions. Nothing was stored.
```
- PASS: a non-media file is refused by the backend as invalid, with a next action

`stdio` **transcribe_media**({
 "path": "<media>/lighthouse.mp3",
 "language": "xx"
}) refused:
```
[invalid] engine 'faster-whisper' does not support language 'xx'; describe_backend lists its languages
Next action: Fix the request and call again; nothing was changed.
```
- PASS: an unsupported language is refused before any upload

`stdio` **transcribe_media**({
 "path": "<media>/lighthouse.mp3",
 "options": {
  "beam_size": 99
 }
}) refused:
```
[invalid] option 'beam_size' must be at most 10
Next action: Fix the request and call again; nothing was changed.
```
- PASS: an out-of-range engine option is refused

`stdio` **transcribe_media**({
 "path": "/etc/hostname"
}) refused:
```
[invalid] '/etc/hostname' is outside the folders this server may read
Next action: Fix the request and call again; nothing was changed.
```
- PASS: a path outside the file roots is refused

### 9. configure_engines (a no-op patch)


`stdio` **configure_engines**({
 "default_engine": "faster-whisper"
}) in 0.0 s
```
Enabled: faster-whisper. Default: faster-whisper.
Next action: Check engine state with describe_backend.
```
- PASS: the admin key works; nothing changed

### 10. the backend's own replay

A second stdio server with MX_TRANSCRIPTION_MCP_REUSE_SCAN_LIMIT=0 (no list scan), so the same call reaches the backend, which answers it from the Idempotency-Key.

`stdio, no scan` **transcribe_media**({
 "path": "<media>/lighthouse.mp3"
}) in 0.1 s
```
transcription:b6c9a202f79349efba2e3d063ae3bc06: the original transcription (the backend recognised the request), complete.
Next action: Read it with get_transcript(ref='transcription:b6c9a202f79349efba2e3d063ae3bc06'), or save a file with get_artifact(ref='transcription:b6c9a202f79349efba2e3d063ae3bc06', format='srt'|'vtt'|'txt'|'json').
```
- PASS: the backend replayed the original job for the same key

## Streamable HTTP

Server: `mx-transcription-mcp --mode http --port <free port>` on 127.0.0.1, a token file with an owner (read, write) and a reader (read).

### 1. describe_backend


`http` **describe_backend**({}) in 0.0 s
```
mx-transcription 0.1.0 (API v1, transcript schema 1.0), ready.
Default engine faster-whisper; running: faster-whisper.
Uploads up to 2147483648 bytes and 21600 s of media.
Next action: Call transcribe_media with a file and, if needed, a language the engine supports.
```
- PASS: the HTTP server describes itself

### 2. an upload link, curl, check_upload (a WebM video)


`http` **transcribe_media**({
 "file_names": [
  "lighthouse.webm"
 ]
}) in 0.0 s
```
Upload lighthouse.webm at http://127.0.0.1:48725/uploads/<token> (a browser page) within 15 min, or with curl:
curl -T lighthouse.webm http://127.0.0.1:48725/uploads/<token>/
Engine faster-whisper, language auto, formats json, txt, srt, vtt.
Next action: Give the user the link or the curl command; it needs no token, so share it with care. Then call check_upload(upload_id='a2a483680d4fe62e', wait_s=60).
```
curl -T lighthouse.webm <upload_url>/ -> {"status":"done","ref":"transcription:b14c53dc0edd450f9eedd8bad072fdd3"}

`http` **check_upload**({
 "upload_id": "a2a483680d4fe62e",
 "wait_s": 10
}) in 0.0 s
```
Upload a2a483680d4fe62e: done.
lighthouse.webm: done transcription:b14c53dc0edd450f9eedd8bad072fdd3
Next action: Follow each with get_work_status(ref='transcription:b14c53dc0edd450f9eedd8bad072fdd3', wait_s=60).
```

`http` waited for transcription:b14c53dc0edd450f9eedd8bad072fdd3 with get_work_status(wait_s=60): complete after 3 s
- PASS: the WebM uploaded through the link completed

`http` **check_upload**({
 "upload_id": "a2a483680d4fe62e"
}) in 0.0 s
```
Upload a2a483680d4fe62e: done.
lighthouse.webm: done transcription:b14c53dc0edd450f9eedd8bad072fdd3
Next action: Follow each with get_work_status(ref='transcription:b14c53dc0edd450f9eedd8bad072fdd3', wait_s=60).
```
- PASS: check_upload again returns the same job
- PASS: the used link takes no second upload (404)

### 3. get_transcript over HTTP


`http` **get_transcript**({
 "ref": "transcription:b14c53dc0edd450f9eedd8bad072fdd3",
 "start_seconds": 10,
 "end_seconds": 20
}) in 0.0 s
```
transcription:b14c53dc0edd450f9eedd8bad072fdd3: language en, 64.249188 s, 13 segments, None words.
Segments 1-4 of 4 (5.28-21.96 s) are in `segments`.
Next action: That is the end. Save a file with get_artifact(ref, format='srt'|'vtt'|'txt') if the user wants one.
```
- PASS: a time-range read over HTTP

### 4. get_artifact SRT and VTT (download links)


`http` **get_artifact**({
 "ref": "transcription:b14c53dc0edd450f9eedd8bad072fdd3",
 "format": "srt"
}) in 0.0 s
```
Download lighthouse-b14c53dc.srt (1414 bytes): http://127.0.0.1:48725/files/<token>/lighthouse-b14c53dc.srt (valid for 15 min).
Next action: Give the user the link; it needs no token, so share it with care.
```
- PASS: srt: the download's size and SHA-256 match the backend's listing
- PASS: srt: a Range request returns 206 and the first 16 bytes

`http` **get_artifact**({
 "ref": "transcription:b14c53dc0edd450f9eedd8bad072fdd3",
 "format": "vtt"
}) in 0.0 s
```
Download lighthouse-b14c53dc.vtt (1535 bytes): http://127.0.0.1:48725/files/<token>/lighthouse-b14c53dc.vtt (valid for 15 min).
Next action: Give the user the link; it needs no token, so share it with care.
```
- PASS: vtt: the download's size and SHA-256 match the backend's listing
- PASS: vtt: a Range request returns 206 and the first 16 bytes

### 5. failures over HTTP


`http` **transcribe_media**({
 "path": "<media>/lighthouse.mp3"
}) refused:
```
[invalid] this server is remote and can't read paths on your machine; pass file_names instead to get an upload link
Next action: Fix the request and call again; nothing was changed.
```
- PASS: a local path is refused over HTTP

`http` **transcribe_media**({
 "file_names": [
  "notes.mp3"
 ]
}) in 0.0 s
```
Upload notes.mp3 at http://127.0.0.1:48725/uploads/<token> (a browser page) within 15 min, or with curl:
curl -T notes.mp3 http://127.0.0.1:48725/uploads/<token>/
Engine faster-whisper, language auto, formats json, txt, srt, vtt.
Next action: Give the user the link or the curl command; it needs no token, so share it with care. Then call check_upload(upload_id='07e643f5d2b35cc6', wait_s=60).
```
PUT notes.mp3 -> 422 {"status":"failed","category":"invalid","detail":"file is not a supported audio or video format (WAV, MP3, FLAC, OGG/Opus, MP4/M4A/MOV, WebM/MKV, AVI, AIFF, WMA/WMV)"}

`http` **check_upload**({
 "upload_id": "07e643f5d2b35cc6"
}) in 0.0 s
```
Upload 07e643f5d2b35cc6: failed.
notes.mp3: failed file is not a supported audio or video format (WAV, MP3, FLAC, OGG/Opus, MP4/M4A/MOV, WebM/MKV, AVI, AIFF, WMA/WMV)
Next action: Read the failures; call transcribe_media again for a new link.
```
- PASS: a non-media upload is reported with its code and a next action

`http reader` **transcribe_media**({
 "file_names": [
  "a.mp3"
 ]
}) refused:
```
Error calling tool 'call_tool': Unknown tool: 'transcribe_media'
```
- PASS: a read-only token cannot submit
reader's advertised tools: ['call_tool', 'get_instructions', 'search_tools']
- PASS: the HTTP server's log holds no key, token or link

## Result

0 failed check(s).
