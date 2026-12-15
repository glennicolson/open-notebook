"""Tool permission levels and agent settings.

Every tool has a risk class:

- ``read``: reads the library or produces something only shown to the person
  (search the library, read a source, draft an email, make an ICS file);
- ``write``: changes the library (create a note, start a Studio artifact);
- ``send``: sends something on the person's behalf (email);
- ``external``: calls a service outside the app (web search, reading or
  browsing a page, CalDAV, MCP servers, plugin tools unless they say
  otherwise).

The level of a tool is ``always`` (run it), ``ask`` (show an approval card
first) or ``never``. Unless the person chose otherwise, ``read`` tools are
``always`` and every other risk class is ``ask``.
"""

from typing import Any, ClassVar, Dict, Optional

from pydantic import Field

from open_notebook.domain.base import RecordModel

LEVELS = ("always", "ask", "never")
RISKS = ("read", "write", "send", "external")
DEFAULT_LEVEL_BY_RISK = {
    "read": "always",
    "write": "ask",
    "send": "ask",
    "external": "ask",
}


class AgentSettings(RecordModel):
    record_id: ClassVar[str] = "open_notebook:agent_settings"
    permissions: Optional[Dict[str, str]] = Field(
        default_factory=dict, description="Tool name -> always | ask | never"
    )
    browse_enabled: Optional[bool] = Field(
        False, description="Allow the read-only headless browser skill"
    )
    default_model_id: Optional[str] = Field(
        None, description="Model for agent mode (falls back to the tools model)"
    )


def default_level(risk: str) -> str:
    return DEFAULT_LEVEL_BY_RISK.get(risk, "ask")


def level_for(tool_name: str, risk: str, permissions: Optional[Dict[str, Any]]) -> str:
    level = str((permissions or {}).get(tool_name) or "")
    return level if level in LEVELS else default_level(risk)


async def load_settings() -> AgentSettings:
    settings: Any = await AgentSettings.get_instance()
    return settings
