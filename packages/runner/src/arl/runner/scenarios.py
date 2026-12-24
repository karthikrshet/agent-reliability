"""
Agent Reliability Lab — Finding scenarios.
"""

from __future__ import annotations

from pathlib import Path

from arl.core.errors import ScenarioValidationError
from arl.scenario_engine.loader import load_scenario
from arl.scenario_engine.schema import ParsedScenario


def scenarios_dir() -> Path:
    """The 25 scenarios that come with the lab."""
    packaged = Path(__file__).parent / "scenarios"
    if packaged.is_dir():
        return packaged
    for parent in Path(__file__).resolve().parents:  # a checkout of the repository
        if (parent / "scenarios").is_dir() and (parent / "packages").is_dir():
            return parent / "scenarios"
    raise FileNotFoundError("The scenarios of Agent Reliability Lab are not installed")


def find_scenarios(path: Path | None = None) -> list[tuple[Path, ParsedScenario]]:
    """Load one file, or every YAML file below a folder.

    A scenario that is not valid stops the run. Skipping it would silently test less.
    """
    root = path or scenarios_dir()
    if not root.exists():
        raise FileNotFoundError(f"There is no {root}")
    files = (
        [root]
        if root.is_file()
        else sorted(p for e in ("yaml", "yml") for p in root.rglob(f"*.{e}"))
    )
    if not files:
        raise FileNotFoundError(f"There are no scenarios in {root}")
    found: dict[str, tuple[Path, ParsedScenario]] = {}
    for file in files:
        scenario = load_scenario(file)[0]
        if scenario.id in found:
            raise ScenarioValidationError(
                path=str(file), errors=[f"{found[scenario.id][0]} has the same id {scenario.id!r}"]
            )
        found[scenario.id] = (file, scenario)
    return list(found.values())
