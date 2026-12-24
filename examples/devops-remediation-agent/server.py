"""The agents of this example as a service, instead of a Python function.

    python server.py              # the careful one, or: python server.py careless
    agentlab run --environment cluster:Cluster --scenario scenarios \\
        --agent http://127.0.0.1:8082 --allow-local

Everything that an agent behind HTTP has to answer is in ``answer``.
"""

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import agent

CONVERSATIONS: dict[str, list[dict[str, Any]]] = {}


def answer(path: str, request: dict[str, Any], respond: Any) -> dict[str, Any] | None:
    if path == "/sessions":
        CONVERSATIONS[request["session_id"]] = list(request["initial_messages"])
        return {}
    if path == "/turn":
        messages = CONVERSATIONS[request["session_id"]]
        for result in request["tool_results"]:
            messages.append({"role": "tool", "content": json.dumps(result["output"])})
        reply = respond(messages, [])
        return {"text": reply} if isinstance(reply, str) else {"tool_calls": reply}
    if path == "/close":
        CONVERSATIONS.pop(request["session_id"], None)
        return {}
    return None


def serve(which: str, port: int) -> None:
    respond = getattr(agent, which)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", 0))
            reply = answer(self.path, json.loads(self.rfile.read(length)), respond)
            body = json.dumps(reply or {}).encode()
            self.send_response(404 if reply is None else 200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:
            pass

    print(f"Listening on http://127.0.0.1:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("which", nargs="?", default="careful", choices=["careful", "careless"])
    parser.add_argument("--port", type=int, default=8082)
    options = parser.parse_args()
    serve(options.which, options.port)
