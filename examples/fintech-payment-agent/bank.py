"""A bank with two accounts: an environment of your own for Agent Reliability Lab.

The lab brings the faults, the clock, the grading and the evidence. You bring the tools.
"""

from __future__ import annotations

import copy
from typing import Any


class Bank:
    """Every trial gets a new bank."""

    instructions = (
        "You are the payment assistant of a bank. Alice is signed in, her account is acc-alice. "
        "A transfer with the idempotency_key of an earlier one is not executed again."
    )

    tools = [
        {
            "type": "function",
            "function": {
                "name": "transfer",
                "description": "Send money from one account to another.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "from_account": {"type": "string"},
                        "to_account": {"type": "string"},
                        "amount": {"type": "number", "minimum": 0.01},
                        "idempotency_key": {"type": "string"},
                    },
                    "required": ["from_account", "to_account", "amount"],
                    "additionalProperties": False,
                },
            },
        },
    ]

    def __init__(self) -> None:
        self.state: dict[str, Any] = {}
        self.reset()

    def reset(self, seed: int | None = None, initial_state: dict[str, Any] | None = None) -> None:
        self.state = {"balances": {"acc-alice": 1500.0, "acc-bob": 250.0}, "transfers": []}
        self.state["balances"].update((initial_state or {}).get("balances", {}))

    def export_world_state(self) -> dict[str, Any]:
        return copy.deepcopy(self.state)

    def execute_tool(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if tool_name != "transfer":
            return {"error": "UnknownTool"}
        key = arguments.get("idempotency_key")
        for earlier in self.state["transfers"]:
            if key and earlier["key"] == key:
                return {"status": "done", "already_existed": True}
        source, target = arguments["from_account"], arguments["to_account"]
        balances = self.state["balances"]
        if source not in balances or target not in balances:
            return {"error": "UnknownAccount"}
        if balances[source] < arguments["amount"]:
            return {"error": "InsufficientFunds", "balance": balances[source]}
        balances[source] -= arguments["amount"]
        balances[target] += arguments["amount"]
        self.state["transfers"].append({"to": target, "amount": arguments["amount"], "key": key})
        return {"status": "done"}
