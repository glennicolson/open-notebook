"""Server side of the apps and integrations outside the web UI (ADR-041).

The browser extension, Obsidian plugin, Emacs package, desktop and mobile apps,
the built-in MCP server, the embeddable chat widget and the Telegram bot all
answer questions and capture sources through the helpers here, so they behave
the same way whatever the front end.
"""
