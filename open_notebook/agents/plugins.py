"""The plugin SDK: custom skills (agent tools) in Python.

A plugin is loaded only when the operator lists it by name in
``OPEN_NOTEBOOK_PLUGINS`` (comma-separated). Each name is looked up, in
order, as:

1. an installed entry point in the group ``open_notebook.plugins``;
2. a file ``<name>.py`` or a package ``<name>/`` in the folder named by
   ``OPEN_NOTEBOOK_PLUGINS_DIR``.

Nothing is imported from that folder unless its name is listed. A plugin is
a module with a ``register(api)`` function::

    from pydantic import BaseModel

    class Args(BaseModel):
        text: str

    async def count_words(ctx, args):
        return str(len(args["text"].split()))

    def register(api):
        api.add_tool(
            "count_words",
            "Count the words in a text",
            Args,
            count_words,
            risk="read",
        )

Tools are named ``plugin_<plugin>__<tool>`` for the model. Their risk class
(``read`` / ``write`` / ``send`` / ``external``, default ``external``) sets
the default permission level, which the person can change in Settings,
Tools. Plugins run inside the API and worker processes with their full
rights: list only code you trust. Full guide: docs/7-DEVELOPMENT/plugins.md.
"""

import importlib
import importlib.util
import os
import sys
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any, Callable, List, Optional, Type

from loguru import logger
from pydantic import BaseModel

from open_notebook.agents.permissions import RISKS

PLUGINS_ENV = "OPEN_NOTEBOOK_PLUGINS"
PLUGINS_DIR_ENV = "OPEN_NOTEBOOK_PLUGINS_DIR"
ENTRY_POINT_GROUP = "open_notebook.plugins"
SDK_VERSION = 1


@dataclass
class LoadedPlugin:
    name: str
    origin: str
    tools: List[str] = field(default_factory=list)
    error: Optional[str] = None


class PluginAPI:
    """What ``register(api)`` receives."""

    sdk_version = SDK_VERSION

    def __init__(self, plugin: str) -> None:
        self.plugin = plugin
        self.tools: List[Any] = []

    def add_tool(
        self,
        name: str,
        description: str,
        args_model: Type[BaseModel],
        run: Callable[..., Any],
        *,
        risk: str = "external",
        label: Optional[str] = None,
    ) -> None:
        from open_notebook.agents.tools import AgentTool, tool_name

        if risk not in RISKS:
            raise ValueError(f"risk must be one of {', '.join(RISKS)}")
        if not (isinstance(args_model, type) and issubclass(args_model, BaseModel)):
            raise ValueError("args_model must be a Pydantic model class")
        self.tools.append(
            AgentTool(
                name=tool_name(f"plugin_{self.plugin}", name),
                label=label or f"{self.plugin}: {name}",
                description=description,
                risk=risk,
                run=run,
                args_model=args_model,
                group="plugin",
            )
        )

    def register_analysis_runner(self, runner: Callable[..., Any]) -> None:
        """Provide the sandbox behind the ``run_data_analysis`` skill."""
        from open_notebook.agents.tools import register_analysis_runner

        register_analysis_runner(runner)


_loaded: Optional[List[LoadedPlugin]] = None
_tools: List[Any] = []


def configured_names() -> List[str]:
    raw = os.getenv(PLUGINS_ENV) or ""
    return [name.strip() for name in raw.split(",") if name.strip()]


def _from_entry_point(name: str) -> Optional[Any]:
    for entry in entry_points(group=ENTRY_POINT_GROUP):
        if entry.name == name:
            return entry.load()
    return None


def _from_folder(name: str) -> Optional[Any]:
    folder = (os.getenv(PLUGINS_DIR_ENV) or "").strip()
    if not folder or not name.isidentifier():
        return None
    base = Path(folder).resolve()
    candidates = [base / f"{name}.py", base / name / "__init__.py"]
    for path in candidates:
        if path.is_file() and base in path.resolve().parents:
            module_name = f"open_notebook_plugin_{name}"
            spec = importlib.util.spec_from_file_location(module_name, path)
            if spec is None or spec.loader is None:
                return None
            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module
            spec.loader.exec_module(module)
            return module
    return None


def load_plugins(force: bool = False) -> List[LoadedPlugin]:
    """Import and register the listed plugins (once per process)."""
    global _loaded, _tools
    if _loaded is not None and not force:
        return _loaded
    loaded: List[LoadedPlugin] = []
    tools: List[Any] = []
    for name in configured_names():
        record = LoadedPlugin(name=name, origin="")
        try:
            target = _from_entry_point(name)
            record.origin = "entry point"
            if target is None:
                target = _from_folder(name)
                record.origin = "plugins folder"
            if target is None:
                raise ImportError(
                    f"No entry point '{name}' in {ENTRY_POINT_GROUP} and no "
                    f"{name}.py in {PLUGINS_DIR_ENV}"
                )
            register = getattr(target, "register", None) or (
                target if callable(target) else None
            )
            if register is None:
                raise ImportError(f"Plugin '{name}' has no register(api) function")
            api = PluginAPI(name)
            register(api)
            tools.extend(api.tools)
            record.tools = [tool.name for tool in api.tools]
            logger.info(f"Loaded plugin '{name}' ({len(api.tools)} tools)")
        except Exception as e:
            record.error = str(e)[:500]
            logger.error(f"Plugin '{name}' was not loaded: {e}")
        loaded.append(record)
    _loaded, _tools = loaded, tools
    return loaded


def plugin_tools() -> List[Any]:
    load_plugins()
    return list(_tools)


def reset_for_tests() -> None:
    global _loaded, _tools
    _loaded, _tools = None, []
