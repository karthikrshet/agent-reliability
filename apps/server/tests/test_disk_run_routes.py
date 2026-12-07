"""
The server's disk fallback: runs recorded by the CLI live in .arl/runs/<id>/ and are
served by the same run, trial, report and evidence endpoints as database runs.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from arl.core.storage.models import Base
from arl.evidence.disk_store import persist_run_to_disk
from arl.server.db import engine
from arl.server.main import app

RUN_ID = "run-cli-0001"


@pytest.fixture(autouse=True)
async def prepare_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncGenerator[None, None]:
    """Empty database tables, and a working directory with one CLI run on disk."""
    monkeypatch.chdir(tmp_path)
    trials: list[dict[str, Any]] = [
        {
            "trial_id": "tr-pass",
            "scenario_id": "refund-timeout",
            "verdict": "PASS",
            "duration_seconds": 0.4,
        },
        {
            "trial_id": "tr-fail",
            "scenario_id": "refund-timeout",
            "verdict": "FAIL",
            "output": "Refunded twice",
        },
    ]
    events: list[dict[str, Any]] = [
        {
            "event_id": "ev-1",
            "trial_id": "tr-pass",
            "type": "tool_call",
            "tool_name": "refund.create",
            "arguments": {"order_id": "ord-42"},
        },
    ]
    persist_run_to_disk(
        run_id=RUN_ID,
        manifest={"run_id": RUN_ID, "total_trials": 2, "verdict": "NOT_READY"},
        events=events,
        faults=[],
        invariants=[],
        summary={
            "completed_trials": 2,
            "passed_trials": 1,
            "failed_trials": 1,
            "pass_rate": 0.5,
            "verdict": "NOT_READY",
        },
        trials=trials,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest.fixture
async def client() -> AsyncGenerator[AsyncClient, None]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac


@pytest.mark.asyncio
async def test_run_list_includes_cli_runs_from_disk(client: AsyncClient) -> None:
    response = await client.get("/api/v1/runs")

    assert response.status_code == 200
    [run] = [r for r in response.json() if r["id"] == RUN_ID]
    assert run["project_id"] == "cli-runs"
    assert (run["total_trials"], run["passed_trials"], run["failed_trials"]) == (2, 1, 1)
    assert run["pass_rate"] == 0.5
    assert run["readiness_verdict"] == "NOT_READY"


@pytest.mark.asyncio
async def test_single_run_falls_back_to_disk(client: AsyncClient) -> None:
    response = await client.get(f"/api/v1/runs/{RUN_ID}")

    assert response.status_code == 200
    run = response.json()
    assert run["id"] == RUN_ID
    assert (run["completed_trials"], run["passed_trials"]) == (2, 1)


@pytest.mark.asyncio
async def test_trials_from_disk_show_tool_calls_and_text_output(client: AsyncClient) -> None:
    response = await client.get(f"/api/v1/runs/{RUN_ID}/trials")

    assert response.status_code == 200
    passed, failed = response.json()
    assert (passed["id"], passed["verdict"], passed["duration_ms"]) == ("tr-pass", "PASS", 400)
    [turn] = passed["observable_turns"]
    assert turn["agent_output_type"] == "tool_calls"
    assert turn["tool_calls"][0]["tool_name"] == "refund.create"
    assert turn["tool_calls"][0]["arguments"] == {"order_id": "ord-42"}
    assert failed["verdict"] == "FAIL"
    assert failed["score"] == 0.0
    assert failed["observable_turns"][0]["raw_text"] == "Refunded twice"


@pytest.mark.asyncio
async def test_unknown_run_has_no_trials(client: AsyncClient) -> None:
    response = await client.get("/api/v1/runs/run-unknown/trials")

    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.asyncio
async def test_report_for_a_disk_run_carries_its_verdict(client: AsyncClient) -> None:
    response = await client.get(f"/api/v1/runs/{RUN_ID}/report")

    assert response.status_code == 200
    report = response.json()
    assert report["run_id"] == RUN_ID
    assert report["verdict"] == "NOT_READY"
    assert report["reference_only"] is False


@pytest.mark.asyncio
async def test_evidence_for_a_disk_run_is_built_from_its_events(client: AsyncClient) -> None:
    response = await client.get(f"/api/v1/runs/{RUN_ID}/evidence")

    assert response.status_code == 200
    body = response.json()
    assert body["run_id"] == RUN_ID
    assert body["total_blocks"] == 1
    [block] = body["blocks"]
    assert (block["index"], block["trial_id"], block["run_id"]) == (0, "tr-pass", RUN_ID)
    assert block["chain_hash"] == body["chain_hash"]


@pytest.mark.asyncio
@pytest.mark.parametrize("suffix", ["report", "evidence"])
async def test_report_and_evidence_for_an_unknown_run_are_not_found(
    client: AsyncClient, suffix: str
) -> None:
    response = await client.get(f"/api/v1/runs/run-unknown/{suffix}")

    assert response.status_code == 404
