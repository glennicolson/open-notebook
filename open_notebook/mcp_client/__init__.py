"""Use external MCP servers as tools (official ``mcp`` Python SDK).

Servers are rows of the ``mcp_server`` table (``store``). A session is opened
per operation (``client.open_session``): list the tools, or call one. Tools
the person enabled become agent tools named ``mcp__<server>__<tool>``
(``open_notebook.agents.tools``).
"""
