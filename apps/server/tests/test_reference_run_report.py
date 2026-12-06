"""
Runs made with the deterministic reference agent are persisted with the verdict
NON_PRODUCTION_REFERENCE. Their report must load, and keep saying they carry no
production readiness verdict, as the aggregator's policy does.
"""

from __future__ import annotations

import json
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
async def test_reference_run_report_loads_without_a_production_verdict(
    client: AsyncClient, tmp_path: Path
) -> None:
    run_dir = tmp_path / ".arl" / "runs" / "reference-run"
    run_dir.mkdir(parents=True)
    (run_dir / "manifest.json").write_text(
        json.dumps({"total_trials": 3, "verdict": "NON_PRODUCTION_REFERENCE"}), encoding="utf-8"
    )
    (run_dir / "summary.json").write_text(
        json.dumps(
            {"completed_trials": 3, "passed_trials": 3, "verdict": "NON_PRODUCTION_REFERENCE"}
        ),
        encoding="utf-8",
    )

    response = await client.get("/api/v1/runs/reference-run/report")

    assert response.status_code == 200
    report = response.json()
    assert report["verdict"] == "NON_PRODUCTION_REFERENCE"
    assert report["reference_only"] is True
    assert report["verdict_reason"].startswith("NON_PRODUCTION_REFERENCE:")
