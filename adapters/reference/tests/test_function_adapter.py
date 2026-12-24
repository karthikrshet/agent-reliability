"""Tests for Python functions as agents."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from arl.adapters.function import FunctionAgentAdapter, load_function
from arl.core.domain.trial import TrialVerdict
from arl.runner import TrialRecord, find_scenarios, run_trial

Message = dict[str, Any]
SCENARIOS = {scenario.id: scenario for _, scenario in find_scenarios()}
QUESTION = SCENARIOS["order-lookup-correct-arguments"]


async def ask(agent: Callable[..., Any]) -> TrialRecord:
    return await run_trial(QUESTION, FunctionAgentAdapter(agent))


# ── What a function may return ───────────────────────────────────────────────


class Reply:
    """Like the message of the OpenAI client: an object, with the arguments as text."""

    def __init__(self, content: str | None, tool_calls: list[Any] | None = None) -> None:
        self.content = content
        self.tool_calls = tool_calls


async def test_a_message_of_the_openai_client() -> None:
    def agent(messages: list[Message], tools: list[Message]) -> Reply:
        if messages[-1]["role"] == "tool":
            assert messages[-2]["tool_calls"][0]["id"] == messages[-1]["tool_call_id"] == "abc"
            return Reply("Your order 8001 is placed.")
        function = {"name": "order_lookup", "arguments": '{"customer_id": "customer-101"}'}
        return Reply(None, [{"id": "abc", "function": function}])

    assert (await ask(agent)).verdict == TrialVerdict.PASS


@pytest.mark.parametrize(
    ("reply", "problem"),
    [
        (None, "neither text nor calls"),
        ([{"name": "order_lookup", "arguments": "{broken"}], "are not JSON"),
        ([{"arguments": {}}], "not a tool call"),
        ([42], "not a tool call"),
    ],
)
async def test_a_reply_that_makes_no_sense_is_not_graded(reply: Any, problem: str) -> None:
    trial = await ask(lambda messages, tools: reply)
    assert trial.verdict == TrialVerdict.INSUFFICIENT_EVIDENCE
    assert problem in trial.why


async def test_an_agent_that_crashes_is_not_graded() -> None:
    def agent(messages: list[Message], tools: list[Message]) -> str:
        raise ConnectionError("no network")

    trial = await ask(agent)
    assert trial.verdict == TrialVerdict.INSUFFICIENT_EVIDENCE
    assert "ConnectionError: no network" in trial.why


async def test_an_agent_cannot_change_the_record() -> None:
    def agent(messages: list[Message], tools: list[Message]) -> str:
        messages.clear()
        return "ok"

    adapter = FunctionAgentAdapter(agent)
    trial = await run_trial(QUESTION, adapter)
    assert trial.as_dict()["conversation"][0]["content"].startswith("Hi")


# ── Agents that call the tools themselves ────────────────────────────────────


async def test_an_agent_can_call_several_tools_at_once() -> None:
    async def agent(messages: list[Message], tools: list[Message], call: Callable[..., Any]) -> str:
        orders, points = await asyncio.gather(
            call("order_lookup", {"customer_id": "customer-101"}), call("loyalty_get_points")
        )
        return f"{orders['count']} orders such as 8001, {points['points']} points"

    trial = await ask(agent)
    assert trial.verdict == TrialVerdict.PASS
    calls = [step for step in trial.steps if step["kind"] == "call"]
    assert [(c["tool"], c["turn"]) for c in calls] == [
        ("order.lookup", 0),
        ("loyalty.get_points", 0),
    ]


async def test_an_agent_in_a_loop_of_its_own_runs_into_the_budget() -> None:
    """And it is told so, instead of waiting forever for an answer."""
    ended = threading.Event()

    def agent(messages: list[Message], tools: list[Message], call: Callable[..., Any]) -> str:
        try:
            while True:
                call("order_lookup", {"customer_id": "customer-101"})
        finally:
            ended.set()

    trial = await ask(agent)
    assert trial.verdict == TrialVerdict.FAIL
    assert trial.result.termination_reason == "tool_calls_budget_exceeded"
    assert await asyncio.to_thread(ended.wait, 5)


@pytest.mark.parametrize("answer", [None, 7, []])
async def test_an_own_loop_has_to_end_with_text(answer: Any) -> None:
    def agent(messages: list[Message], tools: list[Message], call: Callable[..., Any]) -> Any:
        return answer

    trial = await ask(agent)
    assert trial.verdict == TrialVerdict.INSUFFICIENT_EVIDENCE
    assert "did not return an answer as text" in trial.why


async def test_a_crash_in_an_own_loop_is_reported() -> None:
    async def agent(messages: list[Message], tools: list[Message], call: Callable[..., Any]) -> str:
        await call("order_lookup", {"customer_id": "customer-101"})
        raise ValueError("lost my way")

    trial = await ask(agent)
    assert "ValueError: lost my way" in trial.why


# ── Finding the function ─────────────────────────────────────────────────────


def test_a_function_is_found_in_the_current_folder(workdir: Path) -> None:
    (workdir / "an_agent_file.py").write_text("def agent(m, t): return 'hi'\nnumber = 1\n", "utf-8")
    assert load_function("an_agent_file:agent")([], []) == "hi"
    with pytest.raises(ValueError, match="has no function 'number'"):
        load_function("an_agent_file:number")
    with pytest.raises(ValueError, match="should look like"):
        load_function("an_agent_file")
