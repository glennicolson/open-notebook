"""The agents' run_data_analysis tool runs in the Studio code sandbox.

run_python is replaced by a fake; the real container is covered by
tests/test_sandbox.py.
"""

import base64
from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import AsyncMock, patch

import pytest

from open_notebook.agents import tools as agent_tools
from open_notebook.agents.tools import ToolContext
from open_notebook.exceptions import ConfigurationError, InvalidInputError
from open_notebook.sandbox import SandboxResult, agent_analysis

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


def _settings(enabled: bool) -> AsyncMock:
    return AsyncMock(return_value=SimpleNamespace(sandbox_enabled=enabled))


@pytest.fixture(autouse=True)
def no_plugin_runner():
    agent_tools.register_analysis_runner(None)
    yield
    agent_tools.register_analysis_runner(None)


def test_the_tool_uses_the_outputs_sandbox():
    assert agent_tools.analysis_runner() is agent_analysis.agent_analysis_runner


@pytest.mark.asyncio
async def test_refuses_while_the_sandbox_is_off():
    with patch(
        "open_notebook.artifacts.settings.load_output_settings", _settings(False)
    ):
        with pytest.raises(ConfigurationError):
            await agent_analysis.agent_analysis_runner(
                ToolContext(), {"task": "sum", "code": "print(1)"}
            )
        tool = next(
            t for t in agent_tools.BUILTIN_TOOLS if t.name == "run_data_analysis"
        )
        reason = await agent_tools.unavailable_reason(tool)
        assert reason and "Studio outputs" in reason


@pytest.mark.asyncio
async def test_needs_code():
    with patch(
        "open_notebook.artifacts.settings.load_output_settings", _settings(True)
    ):
        with pytest.raises(InvalidInputError):
            await agent_analysis.agent_analysis_runner(ToolContext(), {"task": "x"})


@pytest.mark.asyncio
async def test_runs_code_with_data_and_shows_charts_inline():
    calls: List[Dict[str, Any]] = []

    async def fake_run(code: str, files: Dict[str, bytes], **kwargs: Any):
        calls.append({"code": code, "files": files, **kwargs})
        return SandboxResult(
            ok=True,
            stdout="total 7\n",
            images={"chart.png": PNG, "huge.png": PNG + b"\x00" * (4 * 1024 * 1024)},
            table={"columns": ["k", "v"], "rows": [["a", "3"], ["b", "4"]]},
        )

    ctx = ToolContext()
    with (
        patch("open_notebook.artifacts.settings.load_output_settings", _settings(True)),
        patch("open_notebook.sandbox.service.run_python", fake_run),
    ):
        tool = next(
            t for t in agent_tools.BUILTIN_TOOLS if t.name == "run_data_analysis"
        )
        assert await agent_tools.unavailable_reason(tool) is None
        text = await agent_tools.run_data_analysis(
            ctx,
            {"task": "Chart the totals", "code": "print(1)", "data": "k,v\na,3\nb,4"},
        )

    assert calls[0]["files"] == {"data.csv": b"k,v\na,3\nb,4"}
    assert calls[0].get("wait_s", 0) == 0  # interactive: a busy sandbox is a 409
    assert "total 7" in text and "a | 3" in text
    assert "chart.png" in text and "huge.png" not in text
    [chart] = ctx.attachments
    assert chart["kind"] == "chart" and chart["title"] == "Chart the totals"
    assert base64.b64decode(chart["png_base64"]) == PNG


@pytest.mark.asyncio
async def test_json_data_and_failures_reach_the_model():
    async def fake_run(code: str, files: Dict[str, bytes], **kwargs: Any):
        assert files == {"data.json": b'[{"a": 1}]'}
        return SandboxResult(ok=False, error="NameError: x", stderr="Traceback")

    with (
        patch("open_notebook.artifacts.settings.load_output_settings", _settings(True)),
        patch("open_notebook.sandbox.service.run_python", fake_run),
    ):
        text = await agent_analysis.agent_analysis_runner(
            ToolContext(), {"task": "t", "code": "x", "data": '[{"a": 1}]'}
        )
    assert "The code failed: NameError: x" in text and "Traceback" in text
