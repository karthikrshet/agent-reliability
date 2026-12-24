"""The same agent, connected in every way that the lab offers, gets the same verdicts.

An adapter that loses something on the way would show up here: tool results, fault messages, the
system prompt, or the roles of the conversation. The agent keeps nothing between two turns. It has
to work out where it is from what the adapter sends.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from arl.adapters.crewai.adapter import CrewAIAgentAdapter
from arl.adapters.function import FunctionAgentAdapter
from arl.adapters.http.adapter import HttpAgentAdapter
from arl.adapters.langgraph.adapter import LangGraphAgentAdapter
from arl.adapters.openai.adapter import OpenAIAgentAdapter
from arl.adapters.reference.support_agent import SupportAgent
from arl.core.domain.trial import TrialVerdict
from arl.protocol.adapter import AgentAdapter
from arl.runner import find_scenarios, run_trial
from arl.runner.selftest import TESTED_BY

Message = dict[str, Any]
SCENARIOS = {scenario.id: scenario for _, scenario in find_scenarios()}


def next_step(without: list[str], messages: list[Message]) -> str | tuple[str, dict[str, Any]]:
    """What the built-in agent does next in this conversation: an answer, or a tool call."""
    (system,) = [m["content"] for m in messages if m["role"] == "system"]
    results = [m.get("content") or m["output"] for m in messages if m["role"] == "tool"]
    talk = [m for m in messages if m["role"] in ("user", "assistant") and not m.get("tool_calls")]
    work = SupportAgent(without).work(system, talk)
    try:
        step = next(work)
        for result in results:
            value = json.loads(result) if isinstance(result, str) else result
            step = work.send(value)
    except StopIteration as done:
        return str(done.value)
    return step


def connect_function(without: list[str]) -> AgentAdapter:
    def agent(messages: list[Message], tools: list[Message]) -> Any:
        assert_portable(tools)
        step = next_step(without, messages)
        if isinstance(step, str):
            return step
        return [{"name": step[0].replace(".", "_"), "arguments": step[1]}]

    return FunctionAgentAdapter(agent)


def connect_function_with_call(without: list[str]) -> AgentAdapter:
    """For frameworks that run their tools themselves."""

    def agent(messages: list[Message], tools: list[Message], call: Callable[..., Any]) -> str:
        assert_portable(tools)
        (system,) = [m["content"] for m in messages if m["role"] == "system"]
        work = SupportAgent(without).work(system, messages[1:])
        try:
            step = next(work)
            while True:
                step = work.send(call(step[0].replace(".", "_"), step[1]))
        except StopIteration as done:
            return str(done.value)

    return FunctionAgentAdapter(agent)


def connect_async_function_with_call(without: list[str]) -> AgentAdapter:
    async def agent(messages: list[Message], tools: list[Message], call: Callable[..., Any]) -> str:
        work = SupportAgent(without).work(messages[0]["content"], messages[1:])
        try:
            step = next(work)
            while True:
                step = work.send(await call(step[0], step[1]))
        except StopIteration as done:
            return str(done.value)

    return FunctionAgentAdapter(agent)


def connect_openai(without: list[str]) -> AgentAdapter:
    def api(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert_portable(body["tools"])
        step = next_step(without, body["messages"])
        message: Message = {"role": "assistant", "content": step if isinstance(step, str) else None}
        if not isinstance(step, str):
            function = {"name": step[0].replace(".", "_"), "arguments": json.dumps(step[1])}
            call = {"id": f"call_{len(body['messages'])}", "type": "function", "function": function}
            message["tool_calls"] = [call]
        return httpx.Response(200, json={"choices": [{"message": message}], "usage": {}})

    client = httpx.AsyncClient(transport=httpx.MockTransport(api))
    return OpenAIAgentAdapter("https://api.example.com/v1", api_key="test", custom_client=client)


def connect_http(without: list[str]) -> AgentAdapter:
    conversations: dict[str, list[Message]] = {}

    def server(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or "{}")
        if request.url.path == "/sessions":
            assert_portable(body["available_tools"])
            conversations[body["session_id"]] = [
                {"role": "system", "content": body["instructions"]},
                *body["initial_messages"],
            ]
            return httpx.Response(200, json={})
        if request.url.path != "/turn":
            return httpx.Response(200, json={})
        messages = conversations[body["session_id"]]
        messages += [{"role": "tool", "output": r["output"]} for r in body["tool_results"]]
        step = next_step(without, messages)
        if isinstance(step, str):
            return httpx.Response(200, json={"type": "finished", "text": step})
        return httpx.Response(200, json={"tool_calls": [{"name": step[0], "arguments": step[1]}]})

    client = httpx.AsyncClient(transport=httpx.MockTransport(server))
    return HttpAgentAdapter("https://agent.example.com", custom_client=client)


def connect_langgraph(without: list[str]) -> AgentAdapter:
    def graph(state: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
        step = next_step(without, state["messages"])
        message: Message = {"role": "assistant", "content": step if isinstance(step, str) else ""}
        if not isinstance(step, str):
            message["tool_calls"] = [{"id": "c", "name": step[0], "args": step[1]}]
        return {"messages": [*state["messages"], message]}

    return LangGraphAgentAdapter(graph=graph)


def connect_crewai(without: list[str]) -> AgentAdapter:
    def crew(payload: dict[str, Any]) -> Any:
        step = next_step(without, payload["history"])
        if isinstance(step, str):
            return step
        return {"tool_calls": [{"name": step[0], "arguments": step[1]}]}

    return CrewAIAgentAdapter(crew=crew)


def assert_portable(tools: list[Message]) -> None:
    """The rule of the OpenAI API for names. A request that breaks it is refused as a whole."""
    names = [tool["function"]["name"] for tool in tools]
    assert len(names) == 21
    assert all(re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", name) for name in names)


Connect = Callable[[list[str]], AgentAdapter]
every_way = pytest.mark.parametrize(
    "connect",
    [
        connect_function,
        connect_function_with_call,
        connect_async_function_with_call,
        connect_openai,
        connect_http,
        connect_langgraph,
        connect_crewai,
    ],
)


@every_way
async def test_a_careful_agent_passes_everything(connect: Connect) -> None:
    for scenario in SCENARIOS.values():
        trial = await run_trial(scenario, connect([]))
        assert trial.verdict == TrialVerdict.PASS, (scenario.id, trial.why)


@every_way
async def test_a_careless_agent_is_caught_in_every_scenario(connect: Connect) -> None:
    for scenario_id, habits in TESTED_BY.items():
        trial = await run_trial(SCENARIOS[scenario_id], connect(habits))
        assert trial.verdict in (TrialVerdict.FAIL, TrialVerdict.CRITICAL_FAIL), scenario_id
