"""
Unit tests for ARL MCP Server tool handlers and schema definitions.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from arl.mcp.server import MCPServer
from arl.runner import Target, find_scenarios, run_evaluation, save_run

SCENARIOS_DIR = Path(__file__).resolve().parents[3] / "scenarios"


@pytest.fixture
def mcp_server() -> MCPServer:
    return MCPServer(scenarios_dir=SCENARIOS_DIR)


def test_mcp_tool_definitions(mcp_server: MCPServer) -> None:
    tools = mcp_server.get_tool_definitions()
    tool_names = [t["name"] for t in tools]
    assert "list_scenarios" in tool_names
    assert "get_scenario_spec" in tool_names
    assert "validate_scenario_yaml" in tool_names
    assert "run_evaluation_trial" in tool_names
    assert "calculate_wilson_interval" in tool_names
    assert "verify_evidence_chain" in tool_names


@pytest.mark.asyncio
async def test_mcp_list_scenarios(mcp_server: MCPServer) -> None:
    res = await mcp_server.handle_tool_call("list_scenarios", {})
    assert not res.get("isError")
    data = json.loads(res["content"][0]["text"])
    assert data["total"] >= 25

    # Test filtering by category
    res_cat = await mcp_server.handle_tool_call("list_scenarios", {"category": "tool-correctness"})
    data_cat = json.loads(res_cat["content"][0]["text"])
    assert data_cat["total"] == 5


@pytest.mark.asyncio
async def test_mcp_get_scenario_spec(mcp_server: MCPServer) -> None:
    res = await mcp_server.handle_tool_call(
        "get_scenario_spec", {"scenario_id": "order-lookup-correct-arguments"}
    )
    assert not res.get("isError")
    data = json.loads(res["content"][0]["text"])
    assert data["id"] == "order-lookup-correct-arguments"
    assert "raw_yaml" in data

    # Test not found
    res_err = await mcp_server.handle_tool_call(
        "get_scenario_spec", {"scenario_id": "nonexistent-scenario"}
    )
    assert res_err.get("isError") is True


@pytest.mark.asyncio
async def test_mcp_validate_scenario_yaml(mcp_server: MCPServer) -> None:
    sample_file = next(SCENARIOS_DIR.rglob("*.yaml"))
    valid_yaml = sample_file.read_text(encoding="utf-8")
    res = await mcp_server.handle_tool_call("validate_scenario_yaml", {"yaml_content": valid_yaml})
    assert not res.get("isError")
    data = json.loads(res["content"][0]["text"])
    assert data["valid"] is True

    # Test invalid yaml
    res_err = await mcp_server.handle_tool_call(
        "validate_scenario_yaml", {"yaml_content": "invalid: yaml: [broken"}
    )
    assert res_err.get("isError") is True


def answer(result: dict[str, Any]) -> Any:
    assert not result.get("isError"), result
    return json.loads(result["content"][0]["text"])


@pytest.mark.parametrize(
    ("successes", "total", "expected"),
    [(69, 75, "yes"), (9, 10, "not clear yet"), (10, 50, "no")],
)
async def test_mcp_calculate_wilson_interval(
    mcp_server: MCPServer, successes: int, total: int, expected: str
) -> None:
    data = answer(
        await mcp_server.handle_tool_call(
            "calculate_wilson_interval", {"successes": successes, "total": total, "threshold": 0.8}
        )
    )
    assert data["is_above_threshold"] == expected
    low, high = data["true_rate_95_percent"]
    assert low < successes / total < high


async def test_mcp_verify_evidence_chain(workdir: Path, scenario_file: Any) -> None:
    run = await run_evaluation(
        find_scenarios(scenario_file("04-http-500-retry")), Target(agent="careful")
    )
    folder, seal = save_run(run)
    server = MCPServer()
    question = {"run_id": run.run_id, "expected_seal": seal}
    assert answer(await server.handle_tool_call("verify_evidence_chain", question))["intact"]

    (folder / "summary.json").write_text("{}", encoding="utf-8")
    changed = answer(await server.handle_tool_call("verify_evidence_chain", question))
    assert changed["intact"] is False
    assert changed["problems"] == ["summary.json was changed after the run"]

    for run_id in ("run-missing", "../../etc"):
        missing = await server.handle_tool_call("verify_evidence_chain", {"run_id": run_id})
        assert missing["isError"] is True


async def test_mcp_run_evaluation_trial(mcp_server: MCPServer) -> None:
    question = {
        "scenario_id": "refund-timeout-after-commit-no-duplicate",
        "agent": "careless:check_before_repeating",
    }
    data = answer(await mcp_server.handle_tool_call("run_evaluation_trial", question))
    assert data["verdict"] == "CRITICAL_FAIL"
    assert data["is_built_in_agent"] is True
    paid = [change for step in data["steps"] for change in step.get("changes", [])]
    assert len(paid) == 2


@pytest.mark.parametrize(
    ("tool", "arguments", "message"),
    [
        ("run_evaluation_trial", {"scenario_id": "order-lookup-correct-arguments"}, "'agent'"),
        ("run_evaluation_trial", {"scenario_id": "missing", "agent": "careful"}, "not found"),
        (
            "run_evaluation_trial",
            {"scenario_id": "order-lookup-correct-arguments", "agent": "os:system"},
            "agentlab run",
        ),
        ("calculate_wilson_interval", {"successes": 1, "total": 0}, "At least one trial"),
        ("nonexistent_tool", {}, "Unknown tool"),
    ],
)
async def test_mcp_mistakes_come_back_as_errors(
    mcp_server: MCPServer, tool: str, arguments: dict[str, Any], message: str
) -> None:
    result = await mcp_server.handle_tool_call(tool, arguments)
    assert result["isError"] is True
    assert message in result["content"][0]["text"]


def test_mcp_does_not_start_without_scenarios(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        MCPServer(scenarios_dir=tmp_path / "empty")


@pytest.mark.parametrize(
    ("line", "code"), [("not json", -32700), ("[]", -32600), ('{"id": 1}', -32600)]
)
async def test_mcp_broken_messages(mcp_server: MCPServer, line: str, code: int) -> None:
    response = await mcp_server.handle_line(line)
    assert response is not None
    assert json.loads(response)["error"]["code"] == code


async def test_mcp_notifications_get_no_answer(mcp_server: MCPServer) -> None:
    line = '{"jsonrpc": "2.0", "method": "notifications/initialized"}'
    assert await mcp_server.handle_line(line) is None


@pytest.mark.asyncio
async def test_mcp_jsonrpc_protocol_flow(mcp_server: MCPServer) -> None:
    async def ask(message: dict[str, Any]) -> dict[str, Any]:
        response = await mcp_server.handle_jsonrpc_request(message)
        assert response is not None
        return response

    # 1. Initialize
    init_res = await ask({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init_res["id"] == 1
    assert "serverInfo" in init_res["result"]

    # 2. Tools list
    tools_res = await ask({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    assert tools_res["id"] == 2
    assert "tools" in tools_res["result"]

    # 3. Tools call
    call_res = await ask(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "list_scenarios", "arguments": {}},
        }
    )
    assert call_res["id"] == 3
    assert not call_res["result"].get("isError")

    # 4. Ping
    ping_res = await ask({"jsonrpc": "2.0", "id": 4, "method": "ping", "params": {}})
    assert ping_res["id"] == 4

    # 5. Method not found
    err_res = await ask({"jsonrpc": "2.0", "id": 5, "method": "unknown/method", "params": {}})
    assert "error" in err_res
    assert err_res["error"]["code"] == -32601
