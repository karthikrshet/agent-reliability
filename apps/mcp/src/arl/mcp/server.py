"""
Agent Reliability Lab — MCP server.

Lets an assistant such as Claude or Cursor look at the scenarios, test an agent and read what went
wrong. It speaks the Model Context Protocol over standard input and output, one JSON-RPC message
per line.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from arl.core.errors import ARLError
from arl.evidence.disk_store import verify_run
from arl.grading_engine.stats import compute_wilson_score_interval
from arl.runner import Target, find_scenarios, run_trial
from arl.runner.target import refuse_foreign_model_api
from arl.scenario_engine.loader import load_scenario_from_string
from arl.scenario_engine.schema import ParsedScenario

logger = logging.getLogger("arl.mcp")

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")


def _schema(required: tuple[str, ...] = (), **properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(required),
        "additionalProperties": False,
    }


TOOLS: list[dict[str, Any]] = [
    {
        "name": "list_scenarios",
        "description": "List the situations in which an agent can be tested.",
        "inputSchema": _schema(
            category={
                "type": "string",
                "enum": [
                    "failure-recovery",
                    "resource-control",
                    "security",
                    "state-and-memory",
                    "tool-correctness",
                ],
            },
            severity={"type": "string", "enum": ["critical", "high", "medium", "low"]},
        ),
    },
    {
        "name": "get_scenario_spec",
        "description": "The full definition of a scenario: conversation, faults and rules.",
        "inputSchema": _schema(("scenario_id",), scenario_id={"type": "string"}),
    },
    {
        "name": "validate_scenario_yaml",
        "description": "Check whether a scenario is valid.",
        "inputSchema": _schema(("yaml_content",), yaml_content={"type": "string"}),
    },
    {
        "name": "run_evaluation_trial",
        "description": (
            "Test an agent once in one scenario. Returns the verdict, and every step: what the "
            "agent saw, and what really happened."
        ),
        "inputSchema": _schema(
            ("scenario_id", "agent"),
            scenario_id={"type": "string"},
            agent={
                "type": "string",
                "description": (
                    "https:// address of an agent, openai:<model>, or the built-in agent: "
                    "careful, or careless:<habit>"
                ),
            },
            base_url={"type": "string", "description": "Address of the API for openai:<model>"},
        ),
    },
    {
        "name": "calculate_wilson_interval",
        "description": "How sure can one be about a pass rate, given the number of trials?",
        "inputSchema": _schema(
            ("successes", "total"),
            successes={"type": "integer", "minimum": 0},
            total={"type": "integer", "minimum": 1},
            threshold={"type": "number", "minimum": 0, "maximum": 1, "default": 0.8},
        ),
    },
    {
        "name": "verify_evidence_chain",
        "description": "Check whether the files of a recorded run were changed after it.",
        "inputSchema": _schema(
            ("run_id",),
            run_id={"type": "string"},
            expected_seal={"type": "string", "description": "The seal noted after the run"},
        ),
    },
]


class MCPServer:
    """Answers the requests of one client."""

    def __init__(self, scenarios_dir: Path | None = None, store: Path = Path(".arl")) -> None:
        self.store = store
        self._scenarios: dict[str, tuple[Path, ParsedScenario]] = {
            scenario.id: (path, scenario) for path, scenario in find_scenarios(scenarios_dir)
        }
        self._tools: dict[str, Callable[[dict[str, Any]], Awaitable[Any]]] = {
            "list_scenarios": self._list_scenarios,
            "get_scenario_spec": self._get_scenario,
            "validate_scenario_yaml": self._validate,
            "run_evaluation_trial": self._run_trial,
            "calculate_wilson_interval": self._interval,
            "verify_evidence_chain": self._verify,
        }

    def get_tool_definitions(self) -> list[dict[str, Any]]:
        return TOOLS

    async def handle_tool_call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Run a tool. A mistake of the caller comes back as an error it can read."""
        tool = self._tools.get(name)
        if tool is None:
            return self._text(f"Unknown tool: {name}", error=True)
        try:
            result = await tool(arguments)
        except KeyError as exc:
            return self._text(f"Missing argument: {exc}", error=True)
        except (ARLError, ValueError, OSError) as exc:
            return self._text(str(exc), error=True)
        return self._text(json.dumps(result, indent=2, default=str))

    @staticmethod
    def _text(text: str, *, error: bool = False) -> dict[str, Any]:
        content: dict[str, Any] = {"content": [{"type": "text", "text": text}]}
        return {**content, "isError": True} if error else content

    def _scenario(self, arguments: dict[str, Any]) -> tuple[Path, ParsedScenario]:
        scenario_id = arguments["scenario_id"]
        if scenario_id not in self._scenarios:
            raise ValueError(f"Scenario '{scenario_id}' not found. Use list_scenarios.")
        return self._scenarios[scenario_id]

    async def _list_scenarios(self, arguments: dict[str, Any]) -> Any:
        found = [
            {
                "id": s.id,
                "title": s.title,
                "category": s.category,
                "severity": s.severity,
                "faults": [f"{f.behaviour.type} at {f.target}" for f in s.fault_plan],
            }
            for _, s in self._scenarios.values()
            if arguments.get("category") in (None, s.category)
            and arguments.get("severity") in (None, s.severity)
        ]
        return {"total": len(found), "scenarios": found}

    async def _get_scenario(self, arguments: dict[str, Any]) -> Any:
        path, scenario = self._scenario(arguments)
        return {"id": scenario.id, "title": scenario.title, "raw_yaml": path.read_text("utf-8")}

    async def _validate(self, arguments: dict[str, Any]) -> Any:
        scenario = load_scenario_from_string(arguments["yaml_content"])
        return {"valid": True, "id": scenario.id, "title": scenario.title}

    async def _run_trial(self, arguments: dict[str, Any]) -> Any:
        _, scenario = self._scenario(arguments)
        agent = arguments["agent"]
        if not agent.startswith(("http://", "https://", "openai:", "careful", "careless:")):
            # A Python function would be imported, and so run, on this computer
            raise ValueError("Test Python functions with agentlab run --agent my_module:my_agent")
        refuse_foreign_model_api(arguments.get("base_url"))
        target = Target(agent=agent, base_url=arguments.get("base_url"))
        record = await run_trial(scenario, target.factory()(), is_reference=target.is_reference)
        return {**record.as_dict(), "is_built_in_agent": target.is_reference}

    async def _interval(self, arguments: dict[str, Any]) -> Any:
        passed, total = int(arguments["successes"]), int(arguments["total"])
        threshold = float(arguments.get("threshold", 0.8))
        if total < 1:
            raise ValueError("At least one trial is needed")
        low, high = compute_wilson_score_interval(passed, total)
        enough = "yes" if low >= threshold else ("no" if high < threshold else "not clear yet")
        return {
            "pass_rate": round(passed / total, 4),
            "true_rate_95_percent": [low, high],
            "threshold": threshold,
            "is_above_threshold": enough,
        }

    async def _verify(self, arguments: dict[str, Any]) -> Any:
        run_id = str(arguments["run_id"])
        if not run_id.replace("-", "").replace("_", "").isalnum():
            raise ValueError(f"{run_id!r} is not the name of a run")
        check = verify_run(run_id, self.store, arguments.get("expected_seal"))
        return {
            "intact": check.ok,
            "problems": check.problems,
            "blocks_checked": check.blocks,
            "files_checked": check.files,
            "seal": check.seal,
        }

    async def handle_jsonrpc_request(self, request: Any) -> dict[str, Any] | None:
        """Answer one message. Notifications get no answer, as the protocol asks for."""
        if not isinstance(request, dict) or not isinstance(request.get("method"), str):
            return _error(None, -32600, "Invalid request")
        if "id" not in request:
            return None
        request_id, method = request["id"], request["method"]
        params = request.get("params") or {}
        result: dict[str, Any]
        if method == "initialize":
            wanted = params.get("protocolVersion")
            result = {
                "protocolVersion": wanted if wanted in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "agent-reliability-lab", "version": "1.0.0"},
            }
        elif method == "tools/list":
            result = {"tools": self.get_tool_definitions()}
        elif method == "tools/call":
            result = await self.handle_tool_call(
                str(params.get("name", "")), params.get("arguments") or {}
            )
        elif method == "ping":
            result = {}
        else:
            return _error(request_id, -32601, f"Method not found: {method}")
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    async def handle_line(self, line: str) -> str | None:
        """One line in, one line out, or nothing."""
        try:
            request = json.loads(line)
        except ValueError:
            return json.dumps(_error(None, -32700, "This is not JSON"))
        try:
            response = await self.handle_jsonrpc_request(request)
        except Exception as exc:
            logger.exception("Request failed")
            response = _error(request.get("id"), -32603, f"Internal error: {type(exc).__name__}")
        return None if response is None else json.dumps(response, default=str)

    async def run_stdio(self) -> None:
        """Read requests from standard input until it ends."""
        while line := await asyncio.to_thread(sys.stdin.readline):
            if line.strip() and (answer := await self.handle_line(line)) is not None:
                sys.stdout.write(answer + "\n")
                sys.stdout.flush()


def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def main() -> None:
    """Entry point for `arl-mcp` command."""
    # Standard output belongs to the protocol
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
    asyncio.run(MCPServer().run_stdio())


if __name__ == "__main__":
    main()
