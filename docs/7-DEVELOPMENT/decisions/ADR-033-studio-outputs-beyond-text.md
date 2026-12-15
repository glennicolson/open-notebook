# ADR-033: Studio outputs beyond text: producers, files, an image model type and a code sandbox

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: [ADR-034](ADR-034-studio-output-versions.md), [ADR-017](ADR-017-login-sessions.md) (usage attribution)

## Context

Studio artifacts were declarative types (prompt, output format, JSON schema, renderer) whose output was the validated model text. Infographics, comics, narrated videos, interactive pages, Excalidraw diagrams, data analysis and file edits need work after the model answers: drawing, calling an image model, text-to-speech, ffmpeg, running code, editing a document. They also produce binary files.

## Decision

- **Producers keyed by renderer.** `open_notebook/artifacts/producers.py` maps a renderer id (`infographic`, `comic`, `video`, `site`, `diagram`, `analysis`, `file_edit`) to an async producer; every other renderer keeps the old path (validated text only). The single `generate_artifact` command calls the producer, so types stay declarative: a user type with renderer `comic` is produced like the built-in one. Model output is still validated against the type's schema and repaired once; passage links are now attached to every top-level list whose item schema has a `quote`.
- **Files beside the database.** Produced files live in `data/artifacts/<artifact key>/v<version>/` and the artifact stores `{name, media_type, size, path, role}` with a path relative to that folder; every read resolves and checks containment (like podcast audio). The folder is a backup root and is carried in notebook bundles (`studio-files/`). Deleting an artifact deletes its folder.
- **Image generation is a model type** (`image_generation`) in the existing model/credential system, with a `default_image_model` slot, so Settings → Models, credentials, discovery and the connection test cover it. Esperanto has no image API, so `open_notebook/ai/image_generation.py` calls the providers over HTTP: OpenAI `/images/generations`, Google Imagen `:predict` and Gemini image `:generateContent`, and any OpenAI-compatible server. Calls go through local-only enforcement and the privacy ledger (kind `image`).
- **Video without a system ffmpeg**: frames are drawn with Pillow, narration uses the existing TTS models, and the MP4 is muxed with the ffmpeg binary that `imageio-ffmpeg` ships.
- **Interactive pages** are stored with a no-network CSP injected first in `<head>` and shown in `iframe sandbox="allow-scripts"` via `srcdoc` (no same origin).
- **AI-written code runs only in a throwaway Docker container** (`open_notebook/sandbox/`): no network, read-only root, tmpfs work dir, non-root user, CPU/memory/pids/time limits, inputs passed on stdin with no mounts, image built from a pinned `python:3.12-slim` Dockerfile in the repo. Off by default (`OutputSettings.sandbox_enabled`, record `open_notebook:output_settings`); refused when Docker or the image is missing. Never run on the host.
- **File edits produce a new file**: python-docx with `w:ins`/`w:del` tracked changes, openpyxl with formulas preserved, pypdf for form fields. The original is copied in and never written.

## Consequences

- New dependencies: pillow, python-docx, openpyxl, pypdf, fpdf2, imageio-ffmpeg (about 30 MB with its ffmpeg binary).
- Data analysis needs Docker reachable from the worker; Docker socket access is root-equivalent (documented in security.md).
- Image and video generation are slow and can cost money at the provider; they run in the background with progress on the artifact.
- Openpyxl may drop charts and images when saving an edited workbook; the UI says so.

## Alternatives considered

- **A separate command per output type**: more registry entries and duplicated status handling for no gain; one command with a dispatch table keeps regenerate/revise uniform.
- **Rendering video in the sandbox container**: would make video depend on Docker; imageio-ffmpeg runs anywhere the app runs.
- **Embedding the Excalidraw editor**: a large React dependency; the server renders an SVG for viewing and the `.excalidraw` file opens in Excalidraw or Obsidian.
- **Running analysis code with RestrictedPython or a subprocess on the host**: not a security boundary for pandas/matplotlib code.
