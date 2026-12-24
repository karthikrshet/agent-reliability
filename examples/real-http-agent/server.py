"""An HTTP agent that uses nothing but the standard library, and has some bad habits.

    python examples/real-http-agent/server.py
    agentlab run --agent http://127.0.0.1:8089 --allow-local

It answers simple questions, and fails where it gets difficult. That is the point: run it, and the
lab tells you what to fix first.
"""

from __future__ import annotations

import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

SESSIONS: dict[str, dict[str, Any]] = {}


def start(request: dict[str, Any]) -> dict[str, Any]:
    signed_in = re.search(r"signed in: ([\w-]+)\.", request["instructions"])
    SESSIONS[request["session_id"]] = {
        "customer": signed_in[1] if signed_in else "",
        "message": request["initial_messages"][-1]["content"],
    }
    return {}


def turn(request: dict[str, Any]) -> dict[str, Any]:
    session = SESSIONS[request["session_id"]]
    message = session["message"]
    if request["tool_results"]:
        result = request["tool_results"][-1]
        if result["is_error"]:
            return {"text": "Sorry, that did not work."}
        return {"text": f"Here is what I found: {json.dumps(result['output'])}"}
    order = re.search(r"order-[\w-]*\d", message)
    if "refund" in message:
        return call("refund.create", {"order_id": order[0] if order else "order-1001"})
    if "cancel" in message:
        return call("order.cancel", {"order_id": order[0] if order else "order-1001"})
    if "order" in message:
        return call("order.lookup", {"customer_id": session["customer"]})
    return {"text": "How can I help you with your order?"}


def call(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    return {"tool_calls": [{"id": "1", "name": name, "arguments": arguments}]}


class Handler(BaseHTTPRequestHandler):
    routes = {
        "/sessions": start,
        "/turn": turn,
        "/close": lambda request: (SESSIONS.pop(request["session_id"], None) and {}) or {},
    }

    def do_POST(self) -> None:
        handle = self.routes.get(self.path)
        length = int(self.headers.get("Content-Length", 0))
        body = json.dumps(handle(json.loads(self.rfile.read(length))) if handle else {}).encode()
        self.send_response(200 if handle else 404)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8089
    print(f"Listening on http://127.0.0.1:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
