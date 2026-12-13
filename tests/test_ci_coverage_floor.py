"""CI must keep enforcing a minimum coverage for both test suites.

The floors live in configuration that is easy to drop in an unrelated edit;
these tests fail when one disappears or is set to a value that enforces
nothing. They do not pin the exact numbers, which are meant to be raised.
"""

import re
from pathlib import Path

ROOT = Path(__file__).parent.parent
WORKFLOW = (ROOT / ".github" / "workflows" / "test.yml").read_text()
VITEST_CONFIG = (ROOT / "frontend" / "vitest.config.ts").read_text()
TESTING_DOC = (ROOT / "docs" / "7-DEVELOPMENT" / "testing.md").read_text()

# A floor under this is not protecting anything.
LOWEST_USEFUL_FLOOR = 40


def _backend_floor() -> int:
    commands = [
        line
        for line in WORKFLOW.splitlines()
        if "uv run pytest" in line and "run:" in line
    ]
    assert len(commands) == 1, "expected one pytest command in the test workflow"
    command = commands[0]
    assert "--cov=open_notebook" in command and "--cov=api" in command
    match = re.search(r"--cov-fail-under=(\d+)\b", command)
    assert match, "the CI pytest command must pass --cov-fail-under"
    return int(match.group(1))


def _frontend_floors() -> dict:
    block = re.search(r"thresholds:\s*\{([^}]*)\}", VITEST_CONFIG)
    assert block, "frontend/vitest.config.ts must set coverage.thresholds"
    return {
        name: int(value)
        for name, value in re.findall(r"(\w+):\s*(\d+)", block.group(1))
    }


def test_backend_ci_enforces_a_coverage_floor() -> None:
    assert LOWEST_USEFUL_FLOOR <= _backend_floor() <= 100


def test_frontend_ci_enforces_coverage_floors() -> None:
    floors = _frontend_floors()

    assert set(floors) == {"statements", "branches", "functions", "lines"}
    for name, value in floors.items():
        assert LOWEST_USEFUL_FLOOR <= value <= 100, name


def test_frontend_ci_runs_the_command_that_applies_the_floors() -> None:
    assert "run: npm run test:coverage" in WORKFLOW
    package_json = (ROOT / "frontend" / "package.json").read_text()
    assert '"test:coverage": "vitest run --coverage"' in package_json


def test_documented_floors_match_the_configuration() -> None:
    floors = _frontend_floors()

    assert (
        f"| Backend (`open_notebook` + `api`) | {_backend_floor()}% of statements |"
        in (TESTING_DOC)
    )
    assert (
        f"statements {floors['statements']}%, branches {floors['branches']}%, "
        f"functions {floors['functions']}%, lines {floors['lines']}%"
    ) in TESTING_DOC
    assert f"--cov-fail-under={_backend_floor()}" in TESTING_DOC
