"""An empty server for every test: no runs, no projects, and an own folder for the evidence."""

from __future__ import annotations

from collections.abc import AsyncGenerator, Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from arl.core.storage.models import Base
from arl.server.db import DATABASE_URL, engine
from arl.server.main import app
from arl.worker.main import ExecutionWorker

StartRun = Callable[..., Awaitable[dict[str, Any]]]


@pytest.fixture(autouse=True)
async def prepare_database(workdir: Path) -> AsyncGenerator[None, None]:
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    yield
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
    await engine.dispose()  # its connections belong to the event loop of this test


@pytest.fixture
async def client() -> AsyncGenerator[AsyncClient, None]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as http:
        yield http


@pytest.fixture
def start_run(client: AsyncClient) -> StartRun:
    """Registers an agent and starts a run of it."""

    async def start(without: list[str] | None = None, **run: Any) -> dict[str, Any]:
        project = (await client.post("/api/v1/projects", json={"name": "Shop"})).json()
        agent = await client.post(
            f"/api/v1/projects/{project['id']}/agents",
            json={
                "name": "Support agent",
                "framework": "reference",
                "metadata": {"without": without or []},
            },
        )
        assert agent.status_code == 201, agent.text
        body = {
            "project_id": project["id"],
            "agent_version_id": agent.json()["latest_version_id"],
            "scenario_ids": ["refund-timeout-after-commit-no-duplicate"],
            **run,
        }
        response = await client.post("/api/v1/runs", json=body)
        assert response.status_code == 201, response.text
        return dict(response.json())

    return start


@pytest.fixture
def work() -> Callable[[], Awaitable[int]]:
    """Does what a worker does, until there is nothing left. Returns the number of trials."""

    async def until_done() -> int:
        worker = ExecutionWorker(DATABASE_URL, worker_id="test-worker")
        done = 0
        async with worker.session_factory() as session:
            while (trial := await worker.lease_manager.acquire_trial_lease(session)) is not None:
                await worker._process_trial(session, trial.id)
                done += 1
        await worker.engine.dispose()
        return done

    return until_done
