"""Real-time co-editing of notes and live presence on notebooks (ADR-043).

- ``awareness``: reads and writes y-protocols awareness updates (who is in a
  note, where their cursor is), so the server can stamp each one with the
  signed-in name instead of trusting the browser.
- ``hub``: one in-memory hub per note being edited. It merges every Yjs
  update into a pycrdt document, relays updates and awareness to the other
  editors and saves the merged document (``note_collab``) and its text (the
  note's content).
- ``presence``: who has a notebook open right now, from heartbeats.

Everything lives in the memory of one API process: co-editing needs a single
API process (or sticky routing per note) in front of it.
"""
