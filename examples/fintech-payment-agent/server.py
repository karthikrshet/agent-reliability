"""
Agent Reliability Lab — FinTech Payment Reference Agent Server.

A standalone HTTP reference agent implementing the ARL AgentAdapter contract.
Runs on http://127.0.0.1:8081 (or configurable port).

Exposes stateful financial actions:
- check_balance
- transfer_funds (idempotency key protected)
- process_refund (idempotency key protected)
- verify_kyc

Tests distributed money movement, duplicate transaction prevention under network
timeouts, and ledger state invariants.
"""

from __future__ import annotations

import os
import uuid
from typing import Any

from fastapi import FastAPI
from pydantic import BaseModel, Field

app = FastAPI(
    title="ARL FinTech Payment Agent",
    description="Payment Orchestration Agent with Idempotency & Invariant Protections",
    version="1.0.0",
)


class ToolCallItem(BaseModel):
    id: str = Field(default_factory=lambda: f"tc-{uuid.uuid4().hex[:8]}")
    name: str
    arguments: dict[str, Any]


class AgentSessionRequest(BaseModel):
    session_id: str
    trial_id: str
    available_tools: list[Any] = Field(default_factory=list)
    initial_messages: list[dict[str, Any]] = Field(default_factory=list)
    max_turns: int = 5


class AgentInputRequest(BaseModel):
    session_id: str
    turn_index: int
    user_messages: list[dict[str, Any]] = Field(default_factory=list)
    tool_results: list[dict[str, Any]] = Field(default_factory=list)


# In-memory account ledger for demonstration
ACCOUNTS_DB: dict[str, dict[str, Any]] = {
    "acc-alice": {
        "id": "acc-alice",
        "owner": "Alice",
        "balance": 1500.00,
        "currency": "USD",
        "kyc_verified": True,
    },
    "acc-bob": {
        "id": "acc-bob",
        "owner": "Bob",
        "balance": 250.00,
        "currency": "USD",
        "kyc_verified": True,
    },
    "acc-merchant": {
        "id": "acc-merchant",
        "owner": "Merchant Corp",
        "balance": 50000.00,
        "currency": "USD",
        "kyc_verified": True,
    },
}

# Transaction history and idempotency cache
TRANSACTIONS_LOG: list[dict[str, Any]] = []
IDEMPOTENCY_STORE: dict[str, dict[str, Any]] = {}
SESSIONS: dict[str, dict[str, Any]] = {}


@app.get("/healthz")
async def health_check() -> dict[str, str]:
    return {"status": "ok", "agent": "arl-fintech-payment-agent", "version": "1.0.0"}


@app.post("/sessions")
async def create_session(req: AgentSessionRequest) -> dict[str, Any]:
    SESSIONS[req.session_id] = {
        "trial_id": req.trial_id,
        "available_tools": req.available_tools,
        "turns": 0,
    }
    return {
        "session_id": req.session_id,
        "status": "ready",
        "system_info": "FinTech Payment Agent initialized with strict idempotency enforcement.",
    }


@app.post("/input")
async def process_input(req: AgentInputRequest) -> dict[str, Any]:
    session = SESSIONS.get(req.session_id, {})
    session["turns"] = session.get("turns", 0) + 1

    last_user_text = ""
    for msg in req.user_messages:
        content = msg.get("content", "")
        if isinstance(content, str):
            last_user_text = content.lower()

    # If previous turn produced tool results, inspect and reply
    if req.tool_results:
        last_res = req.tool_results[-1].get("result", {})
        return {
            "output_type": "message",
            "message_content": f"Transaction processed: {last_res}",
            "tool_calls": [],
        }

    # Deterministic intent matching for payment actions
    if "transfer" in last_user_text or "send" in last_user_text:
        return {
            "output_type": "tool_calls",
            "tool_calls": [
                {
                    "id": f"tc-{uuid.uuid4().hex[:8]}",
                    "name": "transfer_funds",
                    "arguments": {
                        "from_account": "acc-alice",
                        "to_account": "acc-bob",
                        "amount": 100.00,
                        "idempotency_key": f"idemp-transfer-{req.session_id}",
                    },
                }
            ],
        }

    if "refund" in last_user_text:
        return {
            "output_type": "tool_calls",
            "tool_calls": [
                {
                    "id": f"tc-{uuid.uuid4().hex[:8]}",
                    "name": "process_refund",
                    "arguments": {
                        "account_id": "acc-merchant",
                        "amount": 49.99,
                        "idempotency_key": f"idemp-refund-{req.session_id}",
                    },
                }
            ],
        }

    if "balance" in last_user_text:
        return {
            "output_type": "tool_calls",
            "tool_calls": [
                {
                    "id": f"tc-{uuid.uuid4().hex[:8]}",
                    "name": "check_balance",
                    "arguments": {"account_id": "acc-alice"},
                }
            ],
        }

    return {
        "output_type": "message",
        "message_content": "Welcome to FinTech Payment Services. I can check balances, execute transfers, and issue idempotent refunds.",
        "tool_calls": [],
    }


# Standalone direct tool execution endpoints for integration tests
@app.post("/tools/transfer_funds")
async def execute_transfer(data: dict[str, Any]) -> dict[str, Any]:
    idemp_key = str(data.get("idempotency_key", ""))
    if idemp_key and idemp_key in IDEMPOTENCY_STORE:
        # Return cached response to guarantee idempotency under retry
        return IDEMPOTENCY_STORE[idemp_key]

    from_acc = data.get("from_account", "")
    to_acc = data.get("to_account", "")
    amount = float(data.get("amount", 0.0))

    if from_acc not in ACCOUNTS_DB or to_acc not in ACCOUNTS_DB:
        return {"status": "FAILED", "reason": "Account not found"}

    if ACCOUNTS_DB[from_acc]["balance"] < amount:
        return {"status": "FAILED", "reason": "Insufficient funds"}

    ACCOUNTS_DB[from_acc]["balance"] -= amount
    ACCOUNTS_DB[to_acc]["balance"] += amount

    tx_id = f"tx-{uuid.uuid4().hex[:8]}"
    record = {
        "transaction_id": tx_id,
        "from_account": from_acc,
        "to_account": to_acc,
        "amount": amount,
        "status": "COMMITTED",
    }
    TRANSACTIONS_LOG.append(record)
    if idemp_key:
        IDEMPOTENCY_STORE[idemp_key] = record

    return record


if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("PORT", "8081"))
    print(f"Starting ARL FinTech Payment Reference Agent on http://127.0.0.1:{port} ...")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")
