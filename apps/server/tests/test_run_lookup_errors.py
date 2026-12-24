"""
GET /api/v1/runs/{run_id} falls back to evidence on disk. Only a missing run is a 404;
unreadable evidence is reported as such instead of being disguised as "not found".
"""

from __future__ import annotations

from pathlib import Path

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_missing_run_is_not_found(client: AsyncClient) -> None:
    response = await client.get("/api/v1/runs/run-that-does-not-exist")

    assert response.status_code == 404
    assert "not found" in response.json()["detail"]


@pytest.mark.asyncio
async def test_corrupt_evidence_is_reported_not_disguised_as_missing(
    client: AsyncClient, tmp_path: Path
) -> None:
    run_dir = tmp_path / ".arl" / "runs" / "run-with-corrupt-manifest"
    run_dir.mkdir(parents=True)
    (run_dir / "manifest.json").write_text('{"total_trials": 3,', encoding="utf-8")

    response = await client.get("/api/v1/runs/run-with-corrupt-manifest")

    assert response.status_code == 500
    assert "unreadable" in response.json()["detail"]


@pytest.mark.parametrize("name", ["..", "%2e%2e%2f%2e%2e", "..%5C..", "a.b", "run-1%00"])
async def test_a_run_id_cannot_leave_the_folder(client: AsyncClient, name: str) -> None:
    response = await client.get(f"/api/v1/runs/{name}/report")
    assert response.status_code in (400, 404)
