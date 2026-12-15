# ADR-034: Every Studio output keeps its versions

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: [ADR-033](ADR-033-studio-outputs-beyond-text.md)

## Context

Regenerating an artifact replaced its content. Users want to ask for a change ("shorter", "add a slide") without losing what they had, compare the two, and go back.

## Decision

- **Table `artifact_version`** (migration 48, schemaless, unique index on `artifact, number`): one row per completed generation with title, content, files, meta, options, instructions, the revision instruction, `restored_from`, model and an optional `created_by` string (accounts are added separately). An event deletes the versions when their artifact is deleted.
- **`generated_artifact` keeps the current version** inline (`content`, `files`, `meta`, `version`), so lists, exports, bundles and the existing UI read one record as before.
- **Revise** (`POST /api/artifacts/{id}/revise`) stores the instruction on the artifact and queues the normal job; the prompt then carries the previous output and the change request, and the model returns the whole new output (validated and repaired like any other). Comic and infographic producers reuse previous image files whose prompt is unchanged (file names carry a hash of the prompt).
- **Restore** (`POST /api/artifacts/{id}/versions/{n}/restore`) appends a new version copying version *n* (`restored_from`), so history is never rewritten. Files are shared with the old version, not copied.
- **Compare** is a line diff in the browser between two versions' content.

## Consequences

- Storage grows with every version, files included; deleting the artifact is the only cleanup. A per-artifact cap could be added later.
- Bundles carry only the current version.

## Alternatives considered

- **Keeping only the previous version**: covers undo, not "go back to the first one" or comparing several attempts.
- **Storing versions inside the artifact record**: records would grow without bound and every list query would carry the history.
