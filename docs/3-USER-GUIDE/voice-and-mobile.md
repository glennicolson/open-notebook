# Voice, Mobile and Quick Capture

Talk to Open Notebook, hear its answers, record meetings into a notebook, and use it from a phone as an installed app.

## Before you start

- **Speech models.** Dictation, voice mode, recordings and the "Ask the hosts" feature need a **speech-to-text** model; spoken answers need a **text-to-speech** model. Set them as defaults in **Settings → Models** (see [API Configuration](api-configuration.md)). A local server works: see [Local Speech-to-Text](../5-CONFIGURATION/local-stt.md) and [Local Text-to-Speech](../5-CONFIGURATION/local-tts.md).
- **HTTPS.** Browsers only allow the microphone, installing the app and sharing to it on an `https://` address (or `http://localhost`). Over plain HTTP from another machine the microphone buttons report that recording is not possible. See [Reverse Proxy](../5-CONFIGURATION/reverse-proxy.md).
- **Microphone permission.** The first time, the browser asks to use the microphone. If you refused, allow it again in the browser's site settings.

## Dictation

Every chat box has a **microphone** button: notebook chat, source chat, Library Chat and Ask. Click it, speak, click it again (it shows the time while recording). The text appears in the box for you to check and send. With **Send dictated messages at once** on (**Settings → Voice**), it is sent straight away.

One dictated message can be up to 2 minutes long (`OPEN_NOTEBOOK_VOICE_CLIP_MAX_SECONDS`); recording stops by itself at the limit and is transcribed.

The dictation language is detected by the model unless you set one in **Settings → Voice** (a code such as `en`, `fr` or `de`).

## Spoken answers

- The **speaker** button under each answer reads it aloud; click it again to stop. Citations, code blocks and links are skipped.
- **Read answers aloud**, above the chat box (and in **Settings → Voice**), reads every new answer when it is complete. This switch is kept in the browser.
- The voice is chosen in **Settings → Voice**, from the voices your text-to-speech model offers. The sample button plays it.

Long answers start playing after their first sentence; the rest is prepared while it plays.

## Voice mode (hands-free)

The **waveform** button next to the microphone starts voice mode: speak, pause, and your question is sent; the answer is read aloud; then it listens again. Talking while an answer is being read stops it and takes your new question. **End voice mode** closes the microphone.

Tips:

- A short pause (about a second) ends a question. Very noisy rooms can be taken for speech; a headset helps, and it also stops the answer from being heard as you talking.
- Voice mode uses the same chat, model and context as typing; the questions and answers appear in the chat.

## Ask the hosts (interactive podcast)

While a podcast episode plays, click **Ask the hosts**. The episode pauses; type or dictate a question. The hosts answer in their own voices from the notebook's sources and the episode so far, then the episode carries on. **Close and resume** skips the answer.

The answer uses the default chat model and each host's voice from the episode's speaker profile. An episode made without a notebook can only use its transcript.

## Recording meetings, lectures and voice notes

**Record** (in the sidebar, or the bottom bar on a phone):

1. Choose the notebook.
2. Choose **Meeting or lecture** (transcript plus a note with a summary, decisions, action items and open questions) or **Transcript only**.
3. **Start recording**. Pause and resume as needed; **Stop and save** sends it for transcription. Keep the page open while recording.

The recording is uploaded in parts (every 5 minutes) while it goes on, so a dropped connection loses at most the part in progress, and transcription starts as soon as you stop. Progress shows under **Recent recordings**. The result is:

- a **source** with the full transcript, each line with its time (`[00:12:34] Speaker 1: …`), and the segments stored with their start and end times;
- for a meeting, a **note** in the notebook with the summary, decisions and action items.

**Upload a file** does the same for an existing recording (audio, or video with sound), up to 100 MB. Long files are cut into pieces for the speech model when ffmpeg is available.

**Speaker labels** appear only when the speech-to-text provider returns them, for example Deepgram. Whisper-based servers give timestamps without speakers.

A recording can be up to 4 hours (`OPEN_NOTEBOOK_RECORDING_MAX_MINUTES`). If transcription fails (for example the model was unreachable), **Try again** re-runs it; parts already transcribed are not sent again.

## Quick capture

**Quick capture** saves something to a notebook in a few taps:

- **Link**: a web page, added as a source.
- **Text**: typed or dictated.
- **Photo**: take a photo with the camera or choose files (documents, images); each becomes a source.
- **Voice**: record a voice note straight into the notebook as a source.

The last notebook you used is chosen for you next time.

## Installing the app

- **Android, Chrome, Edge**: use the **Install** prompt Open Notebook shows, or the browser menu's **Install app** / **Add to Home screen**.
- **iPhone and iPad**: in Safari, tap the **Share** button, then **Add to Home Screen**.
- **Desktop Safari** (macOS 14+): **File → Add to Dock**.

The installed app opens without the browser's address bar and has shortcuts to Quick capture, Record and Ask. When the server cannot be reached it shows an offline page; nothing from your notebooks is stored on the device by the app (see [Security](../5-CONFIGURATION/security.md#installed-app-and-service-worker)).

## Sharing to Open Notebook from other apps

On Android (and desktop Chrome or Edge), once installed, Open Notebook appears in the share sheet. Share a page, text, a photo or a file to it: Quick capture opens with it filled in; choose the notebook and **Add to notebook**.

iPhone and iPad do not let web apps receive shares. There, copy the link and use Quick capture, or make a Shortcut that opens `https://your-address/capture?url=` followed by the link.

## On a phone

Below tablet width the sidebar is replaced by a bottom bar with Notebooks, Ask, Quick capture, Record and **More** (everything else). In a notebook, the sources, notes and chat are tabs.

## Privacy

Audio goes only to the speech models you configured, through your Open Notebook server; the browser never sends it anywhere else. With local-only mode on, a speech model on another network is refused, and every speech request is listed on the **Privacy** page (feature `voice_input`, `voice_reply`, `voice_recording` or `podcast_ask`). Recording parts are deleted from the server once transcribed; a copy of the whole recording is kept with the source unless **Settings → Content Processing** deletes files after processing. See [Privacy](../5-CONFIGURATION/privacy.md#voice-and-recordings).
