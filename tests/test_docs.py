"""The documentation says what is true: links, commands, options, examples and the scenario table."""

from __future__ import annotations

import re
import shlex
from pathlib import Path

import pytest
import typer
import yaml

from arl.adapters.reference.support_agent import HABITS
from arl.cli.main import app
from arl.runner import find_scenarios
from arl.runner.selftest import TESTED_BY
from arl.scenario_engine.loader import load_scenario_from_string

ROOT = Path(__file__).parents[1]
PAGES = [
    page
    for page in sorted(ROOT.rglob("*.md"))
    if not {"node_modules", ".venv", ".github", ".pytest_cache"} & set(page.parts)
]
COMMANDS = typer.main.get_command(app).commands  # type: ignore[attr-defined]


def names(page: Path) -> str:
    return page.relative_to(ROOT).as_posix()


def anchors(page: Path) -> set[str]:
    """The addresses that GitHub gives to the headings of a page."""
    headings = re.findall(r"^#+ (.+)$", page.read_text("utf-8"), re.MULTILINE)
    return {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in headings}


@pytest.mark.parametrize("page", PAGES, ids=names)
def test_links_lead_somewhere(page: Path) -> None:
    for link in re.findall(r"\]\(([^)\s]+)\)", page.read_text("utf-8")):
        if link.startswith(("http://", "https://", "mailto:")):
            continue
        name, _, anchor = link.partition("#")
        target = (page.parent / name).resolve() if name else page
        assert target.exists(), link
        if anchor:
            assert anchor in anchors(target), link


def commands_in(page: Path) -> list[list[str]]:
    text = page.read_text("utf-8")
    lines = [
        line
        for block in re.findall(r"```sh\n(.*?)```", text, re.DOTALL)
        for line in block.splitlines()
    ]
    lines += re.findall(r"`(agentlab [^`]+)`", text)
    return [
        shlex.split(line[line.index("agentlab ") :], comments=True)
        for line in lines
        if re.search(r"(^|\s)agentlab [a-z]", line)
    ]


@pytest.mark.parametrize("page", [p for p in PAGES if p.name != "CHANGELOG.md"], ids=names)
def test_commands_exist(page: Path) -> None:
    for words in commands_in(page):
        command = COMMANDS.get(words[1])
        assert command is not None, " ".join(words)
        known = {option for parameter in command.params for option in parameter.opts}
        for option in (word for word in words[2:] if word.startswith("--")):
            assert option in known, " ".join(words)


def test_the_table_in_the_readme_is_complete() -> None:
    table = re.findall(
        r"^\| (.+?) \| (.+?) \|$", (ROOT / "README.md").read_text("utf-8"), re.MULTILINE
    )
    expected = [(s.title, HABITS[TESTED_BY[s.id][0]].without) for _, s in find_scenarios()]
    assert [row for row in table if row in expected] == expected


def test_the_scenario_in_the_guide_is_valid() -> None:
    guide = (ROOT / "docs" / "scenario-authoring.md").read_text("utf-8")
    blocks = [
        b for b in re.findall(r"```yaml\n(.*?)```", guide, re.DOTALL) if "schema_version" in b
    ]
    assert blocks
    for block in blocks:
        assert load_scenario_from_string(block).id


def test_the_version_is_the_same_everywhere() -> None:
    versions = {
        re.search(r'^version = "(.+)"$', file.read_text("utf-8"), re.MULTILINE)[1]  # type: ignore[index]
        for pattern in ("pyproject.toml", "*/*/pyproject.toml")
        for file in ROOT.glob(pattern)
    }
    dashboard = (ROOT / "apps/dashboard/package.json").read_text("utf-8")
    versions.add(re.search(r'"version": "(.+)"', dashboard)[1])  # type: ignore[index]
    changelog = (ROOT / "CHANGELOG.md").read_text("utf-8")
    versions.add(re.search(r"^## \[(.+)\]", changelog, re.MULTILINE)[1])  # type: ignore[index]
    assert len(versions) == 1, versions


def test_the_action_and_the_workflows_are_valid_yaml() -> None:
    for file in [ROOT / "action.yml", *(ROOT / ".github").rglob("*.yml")]:
        assert yaml.safe_load(file.read_text("utf-8")), file
