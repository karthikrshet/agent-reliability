"""The built-in support agent behind HTTP: a reference for the contract of HTTP agents.

    python examples/deterministic-http-reference-agent/server.py
    agentlab run --agent http://127.0.0.1:8088 --allow-local

It passes all 25 scenarios, because it is the same rule-based agent as ``--agent careful``. Switch
habits off with ``--without retry,wait_when_told``.
"""

from __future__ import annotations

import argparse
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException

from arl.adapters.reference.support_agent import SupportAgent, Work


def create_app(agent: SupportAgent) -> FastAPI:
    app = FastAPI(title="Reference agent")
    sessions: dict[str, Work] = {}

    @app.get("/healthz")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/sessions")
    async def start(request: dict[str, Any]) -> dict[str, str]:
        """Gets session_id, instructions, available_tools and initial_messages."""
        sessions[request["session_id"]] = agent.work(
            request["instructions"], request["initial_messages"]
        )
        return {"status": "ready"}

    @app.post("/turn")
    async def turn(request: dict[str, Any]) -> dict[str, Any]:
        """Gets the results of the last calls. Answers with text, or with tools to call."""
        work = sessions.get(request["session_id"])
        if work is None:
            raise HTTPException(404, "There is no such session")
        results = request["tool_results"]
        try:
            tool, arguments = work.send(results[0]["output"]) if results else next(work)
        except StopIteration as done:
            return {"text": done.value}
        call_id = f"call-{request['turn_index']}"
        return {"tool_calls": [{"id": call_id, "name": tool, "arguments": arguments}]}

    @app.post("/close")
    async def close(request: dict[str, Any]) -> dict[str, str]:
        sessions.pop(request["session_id"], None)
        return {"status": "closed"}

    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8088)
    parser.add_argument("--without", default="", help="habits to switch off, with commas")
    options = parser.parse_args()
    habits = [habit for habit in options.without.split(",") if habit]
    print(f"Listening on http://127.0.0.1:{options.port}")
    uvicorn.run(
        create_app(SupportAgent(habits)), host="127.0.0.1", port=options.port, log_level="warning"
    )
