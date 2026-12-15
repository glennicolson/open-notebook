# ADR-040: Voice runs through the configured speech models; recordings are uploaded in self-contained parts; the service worker caches the app shell only

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: [ADR-020](ADR-020-privacy-ledger-and-local-only.md) (privacy ledger and local-only mode), [ADR-004](ADR-004-background-workers.md) (background workers), [PDR-002](PDR-002-provider-agnostic-core.md) (provider-agnostic core)

## Context

Open Notebook already had speech-to-text and text-to-speech models (for audio
sources and podcasts) but no way to speak to it, hear it, record into it or
use it comfortably from a phone. Adding that raises four questions: where the
audio goes, how a long recording survives a phone's flaky connection, how the
"listen, answer, listen" loop decides when someone has stopped talking, and
what an installable app may keep on the device.

## Decision

**All audio goes to the configured models, through the API.** Dictation
(`POST /api/voice/transcribe`), spoken replies (`POST /api/voice/speak`),
recordings and the podcast hosts' answers use the default speech-to-text and
text-to-speech models from **Models** (a podcast host uses its speaker
profile's voice and model). The browser never talks to a speech provider, and
no browser speech engine (Web Speech API, which sends audio to the browser
vendor) is used. Every call goes through `model_manager`, so local-only mode
refuses a remote model and each call is a `stt`/`tts` row in the privacy
ledger with its feature (`voice_input`, `voice_reply`, `voice_recording`,
`podcast_ask`). Sizes, lengths and text length are capped server-side
(`open_notebook/voice/limits.py`, environment variables listed in the
environment reference).

**A long recording is a series of complete files.** MediaRecorder with a
`timeslice` produces chunks only the first of which carries the container
header, so a chunk alone cannot be transcribed and a lost chunk ruins the
rest. The browser instead restarts the recorder every
`OPEN_NOTEBOOK_RECORDING_PART_SECONDS` (default 300 s), starting the next
recorder before stopping the previous one, and uploads each part
(`PUT /api/voice/recordings/{id}/parts/{index}`, idempotent per index) while
recording continues, with retries. Each part knows its start time on the
recording's timeline (pauses excluded). The worker
(`process_voice_recording`) transcribes part by part, offsets the segments,
caches each part's result on the record so a retry does not repay finished
parts, and saves a source with `transcript_segments`
(`[{start, end, text, speaker}]`, migration 55) plus, for a meeting, a note
with summary, decisions and action items. An uploaded file is one part; when
it is longer than `OPEN_NOTEBOOK_STT_CHUNK_SECONDS` or larger than a part may
be, it is cut with ffmpeg (from `imageio-ffmpeg`), and sent whole when ffmpeg
is missing. Speaker labels appear only when the provider returns them
(Deepgram's diarisation); nothing guesses speakers.

**Voice activity is detected in the browser from loudness.** Voice mode uses
an RMS level per 50 ms frame against a noise floor that follows the room
(`src/lib/voice/vad.ts`): speech starts after a short time above the floor
and ends after about a second of silence. While a reply plays, the
microphone stays open with the browser's echo cancellation, and speech over
the reply stops it (barge-in) and becomes the next question. The loop is a
plain class with its browser parts injected (`conversation.ts`) so it is unit
tested. A neural VAD model would be more robust in noise, but it means
shipping model weights to the browser; the simple detector works with any
local STT/TTS and can be swapped later.

**Spoken replies are synthesised sentence groups, prefetched.** The answer's
Markdown is reduced to speakable text (no citations, code or links) and split
into pieces of whole sentences, the first one short. Each piece is one
`/speak` request; the next is requested while the current one plays. This
starts speech quickly with any TTS provider, without needing a streaming TTS
API. One app-wide player means starting a reply stops the previous one.

**The service worker caches the app shell, never data.** `public/sw.js`
caches Next's hashed static files, the icons, the manifest and an offline
page. It passes `/api/*`, `/feeds/*`, `/config`, page data (RSC), other
origins, non-GET requests and anything with an `Authorization` header straight
to the network and checks again before every cache write (`no-store`,
`private`, `Set-Cookie` and non-200 answers are not stored). Pages are always
fetched from the network, with the offline page as fallback. These rules are
unit tested against the shipped file. The worker also receives the Web Share
Target POST, keeps the shared title, text, link and files in a cache only this
origin can read, and redirects to Quick capture, which reads and clears it; a
fallback route (`/share-target`) handles a share that arrives before the
worker runs (files are then dropped, with a message).

**The microphone is allowed for this origin only.** `Permissions-Policy`
changes from `microphone=()` to `microphone=(self)`; the camera stays off,
because taking a photo uses `<input type="file" capture>`, which the policy
does not govern.

## Consequences

- No audio reaches a provider the user did not configure, and local-only mode
  covers voice with no extra code.
- A recording is safe up to the last uploaded part if the tab or the network
  dies; the user can finish later or retry.
- Diarisation depends on the provider. Most local Whisper servers return no
  speakers, so meeting transcripts from them have timestamps but no names.
- The loudness detector can mistake loud steady noise for speech and needs
  echo cancellation for barge-in; a headset helps. It does not run on the
  server.
- iOS has no Web Share Target: on iPhone the app is reached from the home
  screen and Quick capture, not from the share sheet.
- Service workers need HTTPS (or localhost); over plain HTTP the app is not
  installable and the share target does not work. Microphone access has the
  same requirement.
