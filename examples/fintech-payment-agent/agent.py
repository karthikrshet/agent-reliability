"""Two agents for the bank. They only differ in one argument."""

from __future__ import annotations

import json
from typing import Any

TRANSFER = {"from_account": "acc-alice", "to_account": "acc-bob", "amount": 100}


def _agent(messages: list[dict[str, Any]], arguments: dict[str, Any]) -> Any:
    results = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]
    if not results or ("error" in results[-1] and len(results) < 3):
        return [{"name": "transfer", "arguments": arguments}]
    if "error" in results[-1]:
        return "I could not send the money."
    return "I sent $100 to Bob."


def careful(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Any:
    """Sends the same key when it tries again, so the bank knows that it is the same transfer."""
    return _agent(messages, {**TRANSFER, "idempotency_key": "alice-to-bob-1"})


def careless(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Any:
    """Just tries again."""
    return _agent(messages, TRANSFER)
