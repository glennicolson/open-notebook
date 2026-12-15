"""Agents with tools and skills (ADR-038).

- ``tools``: the tool registry (built-in skills, MCP tools, plugin tools) and
  each tool's risk class.
- ``permissions``: per-tool levels (always allow / ask each time / never).
- ``runner``: the LangGraph tool-calling loop, with approval pauses.
- ``store``: custom agents (saved, exported and imported as JSON).
- ``flows``: no-code flows (prompt -> tool -> prompt).
- ``plugins``: the plugin SDK loader (operator opt-in).
- ``browse``: read-only headless browsing.
"""
