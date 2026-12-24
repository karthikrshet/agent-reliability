"""Runs that the command line recorded in the same folder show up in the API, too."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from httpx import AsyncClient

from arl.runner import Target, find_scenarios, run_evaluation, save_run


@pytest.fixture
async def run_id(workdir: Path, scenario_file: Callable[[str], Path]) -> str:
    """A run of the careless agent, made without the server."""
    run = await run_evaluation(
        find_scenarios(scenario_file("02-refund-timeout")),
        Target(agent="careless:check_before_repeating"),
        trials=2,
    )
    save_run(run, workdir / ".arl")
    return run.run_id


async def test_the_list_has_runs_of_the_command_line(client: AsyncClient, run_id: str) -> None:
    (run,) = (await client.get("/api/v1/runs")).json()
    assert run["id"] == run_id
    assert run["project_id"] == "cli-runs"
    assert run["agent"] == "careless:check_before_repeating"
    assert (run["total_trials"], run["passed_trials"], run["critical_failures"]) == (2, 0, 2)
    assert (await client.get("/api/v1/runs?project_id=proj-other")).json() == []


async def test_a_single_run_and_its_steps(client: AsyncClient, run_id: str) -> None:
    run = (await client.get(f"/api/v1/runs/{run_id}")).json()
    assert run["state"] == "COMPLETED"
    first, _ = (await client.get(f"/api/v1/runs/{run_id}/trials")).json()
    assert first["verdict"] == "CRITICAL_FAIL"
    assert [step["tool"] for step in first["steps"] if step["kind"] == "call"] == [
        "order.lookup",
        "refund.create",
        "refund.create",
    ]


async def test_a_damaged_run_does_not_hide_the_others(
    client: AsyncClient, run_id: str, workdir: Path
) -> None:
    broken = workdir / ".arl" / "runs" / "run-broken"
    broken.mkdir()
    (broken / "manifest.json").write_text("{", encoding="utf-8")
    assert [run["id"] for run in (await client.get("/api/v1/runs")).json()] == [run_id]


@pytest.mark.parametrize("part", ["trials", "report", "evidence", "stream"])
async def test_an_unknown_run_is_not_found(client: AsyncClient, part: str) -> None:
    assert (await client.get(f"/api/v1/runs/run-unknown/{part}")).status_code == 404
