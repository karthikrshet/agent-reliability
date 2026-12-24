"""An opt-in check of another project of the same author: the MCP server of Career-Agents.

It needs Node.js and a checkout of https://github.com/karthikrshet/Career-Agents:

    ARL_CAREER_AGENTS_ROOT=../career-agents pytest tests/test_career_agents_reliability.py
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(os.getenv("ARL_CAREER_AGENTS_ROOT", "not-configured"))
SERVER = ROOT / "career-agents-mcp" / "index.js"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(
    not SERVER.is_file() or NODE is None,
    reason="Set ARL_CAREER_AGENTS_ROOT to a checkout of Career-Agents, and install Node.js",
)


class McpClient:
    """Sends one JSON-RPC message per line, and reads one answer."""

    def __init__(self, process: subprocess.Popen[str]) -> None:
        self.process = process
        self.number = 0

    def ask(self, method: str, **params: Any) -> dict[str, Any]:
        self.number += 1
        message = {"jsonrpc": "2.0", "id": self.number, "method": method, "params": params}
        assert self.process.stdin is not None
        assert self.process.stdout is not None
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()
        answer = json.loads(self.process.stdout.readline())
        assert answer["id"] == self.number
        return dict(answer)


@pytest.fixture
def client() -> Iterator[McpClient]:
    with subprocess.Popen(  # noqa: S603
        [str(NODE), str(SERVER)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
    ) as process:
        client = McpClient(process)
        client.ask(
            "initialize",
            protocolVersion="2024-11-05",
            capabilities={},
            clientInfo={"name": "agent-reliability-lab", "version": "1.0.0"},
        )
        yield client
        process.kill()


def test_every_agent_in_the_catalog_is_complete() -> None:
    agents = json.loads((ROOT / "career-agents.json").read_text(encoding="utf-8"))["agents"]
    assert len(agents) >= 150
    assert len({agent["id"] for agent in agents}) == len(agents)
    assert all(agent["name"] and agent["division"] for agent in agents)


def test_every_tool_describes_its_arguments(client: McpClient) -> None:
    tools = client.ask("tools/list")["result"]["tools"]
    assert {"search_agents", "recommend_agents"} <= {tool["name"] for tool in tools}
    assert all(tool["description"] and tool["inputSchema"]["type"] == "object" for tool in tools)


def test_a_recommendation_has_content(client: McpClient) -> None:
    result = client.ask("tools/call", name="recommend_agents", arguments={"role": "ai-engineer"})
    assert len(result["result"]["content"][0]["text"]) > 20


def test_a_wrong_call_is_an_error_and_the_server_survives_it(client: McpClient) -> None:
    refused = client.ask("tools/call", name="nonexistent_tool", arguments={})
    assert "error" in refused or refused["result"]["isError"]
    assert client.process.poll() is None
    assert client.ask("tools/list")["result"]["tools"]
