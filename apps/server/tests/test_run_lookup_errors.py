"""
GET /api/v1/runs/{run_id} falls back to evidence on disk. Only a missing run is a 404;
unreadable evidence is reported as such instead of being disguised as "not found".
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from arl.core.storage.models import Base
from arl.server.db import engine
from arl.server.main import app


@pytest.fixture(autouse=True)
async def prepare_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncGenerator[None, None]:
    """Empty database tables, and a working directory whose .arl/ the test controls."""
    monkeypatch.chdir(tmp_path)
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
