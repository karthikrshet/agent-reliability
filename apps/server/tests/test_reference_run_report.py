"""A run of the built-in agent shows how the lab works. It must never read like a verdict."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from httpx import AsyncClient


async def test_a_perfect_run_of_the_built_in_agent_is_not_ready_for_production(
    client: AsyncClient,
    start_run: Callable[..., Awaitable[dict[str, Any]]],
    work: Callable[[], Awaitable[int]],
) -> None:
    run = await start_run(trials_per_scenario=30)
    await work()

    done = (await client.get(f"/api/v1/runs/{run['id']}")).json()
    assert done["pass_rate"] == 1.0
    assert done["reference_only"] is True
    assert done["readiness_verdict"] != "READY"
    assert "says nothing about yours" in done["verdict_reason"]

    report = await client.get(f"/api/v1/runs/{run['id']}/report?format=markdown")
    assert "Demo run of the built-in agent" in report.text
    assert "Ready for production" not in report.text
