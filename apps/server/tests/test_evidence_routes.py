"""Reports and evidence over the API."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient

StartRun = Callable[..., Awaitable[dict[str, Any]]]
Work = Callable[[], Awaitable[int]]


@pytest.fixture
async def finished(start_run: StartRun, work: Work) -> str:
    run = await start_run(without=["check_before_repeating"])
    await work()
    return str(run["id"])


async def test_a_run_that_is_not_finished_has_no_report(
    client: AsyncClient, start_run: StartRun
) -> None:
    run = await start_run()
    for part in ("report", "evidence"):
        response = await client.get(f"/api/v1/runs/{run['id']}/{part}")
        assert response.status_code == 409
        assert "queued" in response.json()["detail"]


@pytest.mark.parametrize(
    ("format", "type", "text"),
    [
        ("json", "application/json", '"intact": true'),
        ("markdown", "text/markdown", "# Agent reliability report"),
        ("html", "text/html", "Content-Security-Policy"),
        ("sarif", "application/json", "sarif-2.1.0"),
    ],
)
async def test_every_format(
    client: AsyncClient, finished: str, format: str, type: str, text: str
) -> None:
    response = await client.get(f"/api/v1/runs/{finished}/report", params={"format": format})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith(type)
    assert text in response.text


async def test_an_unknown_format_is_refused(client: AsyncClient, finished: str) -> None:
    response = await client.get(f"/api/v1/runs/{finished}/report?format=pdf")
    assert response.status_code == 422


async def test_the_evidence_is_checked_again_on_every_request(
    client: AsyncClient, finished: str, workdir: Path
) -> None:
    address = f"/api/v1/runs/{finished}/evidence"
    intact = (await client.get(address)).json()
    assert intact["integrity_verified"] is True
    assert intact["total_blocks"] == 2
    assert (await client.get(address, params={"expect": intact["seal"]})).json()["problems"] == []

    trials = workdir / ".arl" / "runs" / finished / "trials.json"
    trials.write_text(trials.read_text("utf-8").replace("CRITICAL_FAIL", "PASS"), encoding="utf-8")

    changed = (await client.get(address)).json()
    assert changed["integrity_verified"] is False
    assert changed["problems"] == ["trials.json was changed after the run"]
