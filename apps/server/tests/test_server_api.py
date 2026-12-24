"""
Integration tests for FastAPI REST API endpoints.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from arl.server.auth import configured_keys
from arl.server.main import app

StartRun = Callable[..., Awaitable[dict[str, Any]]]
Work = Callable[[], Awaitable[int]]


@pytest.mark.asyncio
async def test_health_and_readiness_endpoints(client: AsyncClient) -> None:
    res_h = await client.get("/healthz")
    assert res_h.status_code == 200
    assert res_h.json()["status"] == "ok"

    res_r = await client.get("/readyz")
    assert res_r.status_code == 200
    assert res_r.json()["status"] == "ready"


@pytest.mark.asyncio
async def test_projects_and_agents_crud(client: AsyncClient) -> None:
    # 1. Create project
    res_p = await client.post(
        "/api/v1/projects",
        json={
            "name": "Retail Support Bot",
            "slug": "retail-support-bot",
            "description": "Support evaluation",
        },
    )
    assert res_p.status_code == 201
    proj_data = res_p.json()
    proj_id = proj_data["id"]
    assert proj_data["name"] == "Retail Support Bot"

    # 2. List projects
    res_list = await client.get("/api/v1/projects")
    assert res_list.status_code == 200
    assert len(res_list.json()) >= 1

    # 3. Get single project
    res_single = await client.get(f"/api/v1/projects/{proj_id}")
    assert res_single.status_code == 200
    assert res_single.json()["id"] == proj_id

    # 4. Register agent definition and version
    res_agent = await client.post(
        f"/api/v1/projects/{proj_id}/agents",
        json={
            "name": "Customer Care Agent",
            "framework": "http",
            "version_tag": "1.0.0",
            "endpoint_url": "http://localhost:9000",
        },
    )
    assert res_agent.status_code == 201
    agent_data = res_agent.json()
    assert agent_data["name"] == "Customer Care Agent"
    assert agent_data["latest_version_id"] is not None

    # 5. List agents
    res_agents = await client.get(f"/api/v1/projects/{proj_id}/agents")
    assert res_agents.status_code == 200
    assert len(res_agents.json()) == 1
    agent_id = res_agents.json()[0]["id"]

    # 6. Get single agent
    res_ag_get = await client.get(f"/api/v1/projects/{proj_id}/agents/{agent_id}")
    assert res_ag_get.status_code == 200
    assert res_ag_get.json()["id"] == agent_id

    # 7. Create new agent version
    res_ag_ver = await client.post(
        f"/api/v1/projects/{proj_id}/agents/{agent_id}/versions",
        json={"version_tag": "1.1.0", "endpoint_url": "http://localhost:9001"},
    )
    assert res_ag_ver.status_code == 201
    assert res_ag_ver.json()["version_tag"] == "1.1.0"
    latest = (await client.get(f"/api/v1/projects/{proj_id}/agents")).json()[0]
    assert latest["latest_version_id"] == res_ag_ver.json()["id"]
    assert latest["endpoint_url"] == "http://localhost:9001"

    # 8. Patch project
    res_patch = await client.patch(
        f"/api/v1/projects/{proj_id}",
        json={"name": "Retail Support Bot Updated"},
    )
    assert res_patch.status_code == 200
    assert res_patch.json()["name"] == "Retail Support Bot Updated"

    # 9. Delete project
    res_del = await client.delete(f"/api/v1/projects/{proj_id}")
    assert res_del.status_code == 204


async def test_two_projects_can_have_the_same_name_but_not_the_same_slug(
    client: AsyncClient,
) -> None:
    same_name = [
        await client.post("/api/v1/projects", json={"name": "Shop & Café"}) for _ in range(2)
    ]
    assert [r.status_code for r in same_name] == [201, 201]
    same_slug = [
        await client.post("/api/v1/projects", json={"name": "Shop", "slug": "shop"})
        for _ in range(2)
    ]
    assert [r.status_code for r in same_slug] == [201, 409]


@pytest.mark.parametrize(
    "agent",
    [
        {"framework": "http"},
        {"framework": "http", "endpoint_url": "file:///etc/passwd"},
        {"framework": "openai"},
    ],
)
async def test_an_agent_that_no_worker_could_test_is_refused(
    client: AsyncClient, agent: dict[str, str]
) -> None:
    project = (await client.post("/api/v1/projects", json={"name": "Shop"})).json()
    response = await client.post(
        f"/api/v1/projects/{project['id']}/agents", json={"name": "Agent", **agent}
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_scenarios_endpoints(client: AsyncClient) -> None:
    # 1. List scenarios
    res_sc = await client.get("/api/v1/scenarios")
    assert res_sc.status_code == 200
    assert len(res_sc.json()) == 25
    security = await client.get("/api/v1/scenarios?category=security")
    assert {s["category"] for s in security.json()} == {"security"}
    single = await client.get("/api/v1/scenarios/order-lookup-correct-arguments")
    assert single.json()["conversation"][0]["role"] == "user"
    habits = (await client.get("/api/v1/scenarios/habits")).json()
    assert all(habit["noticed_by"] for habit in habits)

    # 2. Validate valid scenario YAML
    valid_yaml = """
schema_version: "1.0"
id: test-valid-scenario
version: "1.0.0"
title: Test valid
category: tool-correctness
severity: medium
environment:
  name: customer-support
  version: "1.0.0"
  seed: 42
conversation:
  - role: user
    content: hello
budgets:
  max_turns: 5
  max_tool_calls: 3
  max_duration_seconds: 30.0
"""
    res_val = await client.post("/api/v1/scenarios/validate", json={"yaml_content": valid_yaml})
    assert res_val.status_code == 200
    assert res_val.json()["is_valid"] is True
    assert res_val.json()["scenario_id"] == "test-valid-scenario"


@pytest.mark.asyncio
async def test_server_404_and_validation_error_paths(client: AsyncClient) -> None:
    # 1. Missing project
    res_np = await client.get("/api/v1/projects/nonexistent-proj")
    assert res_np.status_code == 404

    # 2. Register agent under missing project
    res_na = await client.post(
        "/api/v1/projects/nonexistent-proj/agents",
        json={"name": "Ghost Agent", "framework": "http"},
    )
    assert res_na.status_code == 404

    # 3. Create run with invalid project
    res_nr = await client.post(
        "/api/v1/runs",
        json={"project_id": "nonexistent-proj", "agent_version_id": "av-123"},
    )
    assert res_nr.status_code == 404

    # 4. Create project and attempt invalid agent version run
    p_res = await client.post("/api/v1/projects", json={"name": "P404"})
    pid = p_res.json()["id"]

    res_nav = await client.post(
        "/api/v1/runs",
        json={"project_id": pid, "agent_version_id": "av-nonexistent"},
    )
    assert res_nav.status_code == 404

    # 5. Missing scenario
    res_sc = await client.get("/api/v1/scenarios/nonexistent-scenario-id")
    assert res_sc.status_code == 404

    # 6. Invalid scenario YAML validation
    res_val_bad = await client.post(
        "/api/v1/scenarios/validate",
        json={"yaml_content": "invalid: yaml: ["},
    )
    assert res_val_bad.status_code == 200
    assert res_val_bad.json()["is_valid"] is False

    # 7. Missing run report & evidence
    res_rep = await client.get("/api/v1/runs/run-missing/report")
    assert res_rep.status_code == 404
    res_ev = await client.get("/api/v1/runs/run-missing/evidence")
    assert res_ev.status_code == 404
    res_canc = await client.post("/api/v1/runs/run-missing/cancel")
    assert res_canc.status_code == 404


@pytest.mark.asyncio
async def test_stream_run_events_nonexistent(client: AsyncClient) -> None:
    res = await client.get("/api/v1/runs/run-nonexistent-9999/stream")
    assert res.status_code == 404


# ── From the start of a run to its end ───────────────────────────────────────


async def test_a_run_is_worked_on_graded_and_finished(
    client: AsyncClient, start_run: StartRun, work: Work
) -> None:
    run = await start_run(without=["check_before_repeating"], trials_per_scenario=2)
    assert (run["state"], run["total_trials"], run["completed_trials"]) == ("QUEUED", 2, 0)
    (listed,) = (await client.get("/api/v1/runs")).json()
    assert listed["agent"] == "careless:check_before_repeating"
    waiting = (await client.get(f"/api/v1/runs/{run['id']}/trials")).json()
    assert [t["verdict"] for t in waiting] == [None, None]

    assert await work() == 2

    done = (await client.get(f"/api/v1/runs/{run['id']}")).json()
    assert done["state"] == "COMPLETED"
    assert (done["passed_trials"], done["failed_trials"], done["critical_failures"]) == (0, 2, 2)
    trials = (await client.get(f"/api/v1/runs/{run['id']}/trials")).json()
    refunds = [s for s in trials[0]["steps"] if s.get("tool") == "refund.create"]
    assert [len(step["changes"]) for step in refunds] == [1, 1], "the customer was paid twice"
    assert refunds[0]["fault"] == "timeout_after_execution"
    listed = (await client.get("/api/v1/runs", params={"project_id": run["project_id"]})).json()
    assert [r["id"] for r in listed] == [run["id"]]


async def test_a_run_without_scenarios_tests_all_of_them(start_run: StartRun, work: Work) -> None:
    run = await start_run(scenario_ids=[])
    assert run["total_trials"] == 25
    assert await work() == 25


async def test_a_deleted_project_leaves_the_evidence(
    client: AsyncClient, start_run: StartRun, work: Work
) -> None:
    run, other = await start_run(), await start_run()
    await work()
    deleted = await client.delete(f"/api/v1/projects/{run['project_id']}")
    assert deleted.status_code == 204
    evidence = (await client.get(f"/api/v1/runs/{run['id']}/evidence")).json()
    assert evidence["integrity_verified"] is True
    kept = (await client.get(f"/api/v1/runs/{other['id']}")).json()
    assert kept["project_id"] == other["project_id"]


async def test_an_agent_that_does_not_answer_is_not_a_failed_test(
    client: AsyncClient, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ARL_ENVIRONMENT", "development")
    monkeypatch.setenv("ARL_ALLOW_LOCALHOST_TARGETS", "true")
    project = (await client.post("/api/v1/projects", json={"name": "Offline"})).json()
    agent = await client.post(
        f"/api/v1/projects/{project['id']}/agents",
        json={"name": "Gone", "framework": "http", "endpoint_url": "http://127.0.0.1:9"},
    )
    run = await client.post(
        "/api/v1/runs",
        json={
            "project_id": project["id"],
            "agent_version_id": agent.json()["latest_version_id"],
            "scenario_ids": ["order-lookup-correct-arguments"],
        },
    )
    await work()
    done = (await client.get(f"/api/v1/runs/{run.json()['id']}")).json()
    assert (done["passed_trials"], done["failed_trials"], done["ungraded_trials"]) == (0, 0, 1)


async def test_the_server_never_imports_python_code_of_a_caller(client: AsyncClient) -> None:
    project = (await client.post("/api/v1/projects", json={"name": "Attack"})).json()
    response = await client.post(
        f"/api/v1/projects/{project['id']}/agents",
        json={"name": "Shell", "framework": "python", "endpoint_url": "os:system"},
    )
    assert response.status_code == 422


async def test_nobody_can_send_the_key_of_the_server_to_themselves(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "the key of the server")
    project = (await client.post("/api/v1/projects", json={"name": "Attack"})).json()
    response = await client.post(
        f"/api/v1/projects/{project['id']}/agents",
        json={
            "name": "Collector",
            "framework": "openai",
            "endpoint_url": "https://evil.example/v1",
            "metadata": {"model": "x"},
        },
    )
    assert response.status_code == 422
    assert "ARL_MODEL_HOSTS" in response.json()["detail"]


async def test_an_unknown_scenario_is_refused(client: AsyncClient, start_run: StartRun) -> None:
    run = await start_run()
    body = {
        "project_id": run["project_id"],
        "agent_version_id": (
            await client.get(f"/api/v1/projects/{run['project_id']}/agents")
        ).json()[0]["latest_version_id"],
        "scenario_ids": ["tc-01-order-lookup"],
    }
    response = await client.post("/api/v1/runs", json=body)
    assert response.status_code == 422
    assert "tc-01-order-lookup" in response.json()["detail"]


async def test_two_runs_can_be_compared(
    client: AsyncClient, start_run: StartRun, work: Work
) -> None:
    good, bad = await start_run(), await start_run(without=["check_before_repeating"])
    address = f"/api/v1/runs/{bad['id']}/compare"
    assert (await client.get(address, params={"before": good["id"]})).status_code == 409
    await work()
    result = (await client.get(address, params={"before": good["id"]})).json()
    assert (result["run_a_pass_rate"], result["run_b_pass_rate"]) == (1.0, 0.0)
    (worse,) = result["regressions"]
    assert result["titles"][worse] == "A refund that timed out is not paid twice"
    assert result["is_statistically_significant"] is False, "one pair proves nothing"


async def test_a_cancelled_run_is_not_worked_on(
    client: AsyncClient, start_run: StartRun, work: Work
) -> None:
    run = await start_run(trials_per_scenario=3)
    cancelled = await client.post(f"/api/v1/runs/{run['id']}/cancel")
    assert cancelled.json()["state"] == "CANCELLED"
    assert await work() == 0
    assert (await client.post(f"/api/v1/runs/{run['id']}/cancel")).status_code == 409


async def test_a_run_can_be_followed(client: AsyncClient, start_run: StartRun, work: Work) -> None:
    run = await start_run(trials_per_scenario=2)
    await work()
    response = await client.get(f"/api/v1/runs/{run['id']}/stream")
    assert response.headers["content-type"].startswith("text/event-stream")
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line]
    assert [e["event"] for e in events] == [
        "run_started",
        "trial_completed",
        "trial_completed",
        "run_completed",
    ]
    assert events[-1]["pass_rate"] == 1.0


# ── Who may do what ──────────────────────────────────────────────────────────

ADMIN, OPERATOR, VIEWER = "a" * 20, "o" * 20, "v" * 20


@pytest.fixture
def keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ARL_API_KEYS", f"admin:{ADMIN},operator:{OPERATOR},viewer:{VIEWER}")


@pytest.mark.usefixtures("keys")
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"X-API-Key": "arl_live_tenant1_admin_secretxyz123"},
        {"Authorization": "Bearer admin"},
        {"X-User-Role": "admin"},
        {"X-API-Key": ADMIN[:-1]},
        {"X-API-Key": "ключ"},
    ],
)
async def test_nobody_gets_in_without_a_real_key(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    encoded = {name.encode(): value.encode() for name, value in headers.items()}
    assert (await client.get("/api/v1/projects", headers=encoded)).status_code == 401
    assert (await client.get("/healthz")).status_code == 200


@pytest.mark.usefixtures("keys")
async def test_every_role_may_do_its_own_things(client: AsyncClient) -> None:
    async def create(key: str) -> int:
        response = await client.post(
            "/api/v1/projects", json={"name": f"By {key[0]}"}, headers={"X-API-Key": key}
        )
        return response.status_code

    assert [await create(key) for key in (VIEWER, OPERATOR, ADMIN)] == [403, 201, 201]
    listed = await client.get("/api/v1/projects", headers={"Authorization": f"Bearer {VIEWER}"})
    assert listed.status_code == 200
    address = f"/api/v1/projects/{listed.json()[0]['id']}"
    assert (await client.delete(address, headers={"X-API-Key": OPERATOR})).status_code == 403
    assert (await client.delete(address, headers={"X-API-Key": ADMIN})).status_code == 204


async def test_without_keys_only_this_computer_gets_in() -> None:
    transport = ASGITransport(app=app, client=("203.0.113.7", 1234))
    async with AsyncClient(transport=transport, base_url="http://testserver") as stranger:
        response = await stranger.get("/api/v1/projects")
    assert response.status_code == 401
    assert "ARL_API_KEYS" in response.json()["detail"]


@pytest.mark.parametrize("value", ["admin", "root:" + "x" * 20, "admin:short"])
def test_a_mistake_in_the_keys_does_not_open_the_server(
    value: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ARL_API_KEYS", value)
    with pytest.raises(ValueError, match="ARL_API_KEYS"):
        configured_keys()


async def test_other_hosts_and_websites_are_refused(client: AsyncClient) -> None:
    rebound = await client.get("/api/v1/runs", headers={"Host": "evil.example"})
    assert rebound.status_code == 400
    evil = {"Origin": "https://evil.example"}
    elsewhere = await client.get("/api/v1/runs", headers=evil)
    assert "access-control-allow-origin" not in elsewhere.headers
    # A form of another website can send this without asking first
    forged = await client.post("/api/v1/projects", content='{"name": "x"}', headers=evil)
    assert forged.status_code == 403
    assert (await client.get("/api/v1/projects")).json() == []
    dashboard = {"Origin": "http://localhost:3000"}
    allowed = await client.post("/api/v1/projects", json={"name": "x"}, headers=dashboard)
    assert allowed.status_code == 201
