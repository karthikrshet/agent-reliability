"""
Agent Reliability Lab — Function adapter.

The shortest way to test an agent: a function that gets the conversation and the tools, and returns
either its answer or the tools it wants to call.

    def my_agent(messages, tools):
        reply = client.chat.completions.create(model="...", messages=messages, tools=tools)
        return reply.choices[0].message

``messages`` is the whole conversation in the chat format of OpenAI: the system prompt, the
customer, earlier tool calls and their results. The function may be async. It may return

- a string: the final answer
- a dict or an object with ``content`` and ``tool_calls``
- a list of ``{"name": ..., "arguments": {...}}``: tools to call

Frameworks such as LangGraph, CrewAI or the OpenAI Agents SDK run their tools themselves. For them,
take a third parameter with the name ``call``. It runs a tool in the lab and returns its result, and
the function only returns the final answer:

    def my_agent(messages, tools, call):
        orders = call("order_lookup", {"customer_id": "customer-101"})
        return f"You have {orders['count']} orders."

In an async function, write ``await call(...)``.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import importlib
import inspect
import json
import sys
import threading
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

from arl.core.errors import AgentExecutionError
from arl.protocol.adapter import (
    AgentAdapter,
    AgentInput,
    AgentOutput,
    AgentOutputType,
    AgentSession,
    InterruptionResolution,
    SessionContext,
    ToolCallRecord,
    tool_result_text,
)

AgentFunction = Callable[..., Any]


def load_function(reference: str) -> AgentFunction:
    """Import ``package.module:function``, also from the current directory."""
    module_name, _, name = reference.partition(":")
    if not module_name or not name:
        raise ValueError(f"{reference!r} should look like my_module:my_agent")
    here = str(Path.cwd())
    if here not in sys.path:
        sys.path.insert(0, here)
    function = getattr(importlib.import_module(module_name), name, None)
    if not callable(function):
        raise ValueError(f"{module_name!r} has no function {name!r}")  # noqa: TRY004
    return function  # type: ignore[no-any-return]


def _field(value: Any, name: str) -> Any:
    return value.get(name) if isinstance(value, dict) else getattr(value, name, None)


def _parse_call(raw: Any, index: int, turn: int) -> ToolCallRecord:
    function = _field(raw, "function") or raw
    name, arguments = _field(function, "name"), _field(function, "arguments")
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments or "{}")
        except ValueError as exc:
            raise AgentExecutionError(f"The arguments of {name!r} are not JSON: {exc}") from exc
    if not isinstance(name, str) or not isinstance(arguments or {}, dict):
        raise AgentExecutionError(f"This is not a tool call: {raw!r}")
    return ToolCallRecord(
        tool_call_id=str(_field(raw, "id") or f"call-{turn}-{index}"),
        tool_name=name,
        arguments=arguments or {},
    )


class TrialOverError(RuntimeError):
    """Raised by ``call`` when the trial ended while the agent was still working."""


class _OwnLoop:
    """An agent that calls the tools itself. It runs beside the lab, and waits at every call."""

    def __init__(self, function: AgentFunction, messages: list[Any], tools: list[Any]) -> None:
        self.loop = asyncio.get_running_loop()
        self.wanted: asyncio.Queue[ToolCallRecord] = asyncio.Queue()
        self.waiting: dict[str, concurrent.futures.Future[Any]] = {}
        self.count = 0
        self.over = False
        self.answer: asyncio.Future[Any] = self.loop.create_future()
        self.task: asyncio.Task[None] | None = None
        if inspect.iscoroutinefunction(function):
            self.task = self.loop.create_task(self._run_async(function, messages, tools))
        else:
            # A daemon, so that an agent that never returns cannot keep the program open
            threading.Thread(
                target=self._run_in_thread, args=(function, messages, tools), daemon=True
            ).start()

    def _ask(self, name: str, arguments: dict[str, Any]) -> concurrent.futures.Future[Any]:
        """Runs in the event loop. Hands a call to the lab."""
        result: concurrent.futures.Future[Any] = concurrent.futures.Future()
        if self.over:
            result.set_exception(TrialOverError("The trial is over"))
            return result
        self.count += 1
        call_id = f"call-{self.count}"
        self.waiting[call_id] = result
        self.wanted.put_nowait(
            ToolCallRecord(tool_call_id=call_id, tool_name=name, arguments=arguments)
        )
        return result

    async def _run_async(self, function: AgentFunction, messages: Any, tools: Any) -> None:
        async def call(name: str, arguments: dict[str, Any] | None = None) -> Any:
            return await asyncio.wrap_future(self._ask(name, arguments or {}))

        try:
            self._finish(await function(messages, tools, call), None)
        except Exception as exc:
            self._finish(None, exc)

    def _run_in_thread(self, function: AgentFunction, messages: Any, tools: Any) -> None:
        def call(name: str, arguments: dict[str, Any] | None = None) -> Any:
            async def ask() -> concurrent.futures.Future[Any]:
                return self._ask(name, arguments or {})

            return asyncio.run_coroutine_threadsafe(ask(), self.loop).result().result()

        answer, problem = None, None
        try:
            answer = function(messages, tools, call)
        except Exception as exc:
            problem = exc
        if not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self._finish, answer, problem)

    def _finish(self, answer: Any, problem: Exception | None) -> None:
        if self.answer.done():
            return
        if problem is not None:
            self.answer.set_exception(problem)
        else:
            self.answer.set_result(answer)

    async def next(self, results: list[dict[str, Any]]) -> list[ToolCallRecord] | Any:
        """Give the agent its results, and wait for more calls or for its answer."""
        for result in results:
            self.waiting.pop(result["tool_call_id"]).set_result(result["output"])
        more = asyncio.ensure_future(self.wanted.get())
        await asyncio.wait({more, self.answer}, return_when=asyncio.FIRST_COMPLETED)
        if not more.done():
            more.cancel()
            return self.answer.result()
        calls = [more.result()]
        while not self.wanted.empty():
            calls.append(self.wanted.get_nowait())
        return calls

    def stop(self) -> None:
        self.over = True
        for result in self.waiting.values():
            result.set_exception(TrialOverError("The trial is over"))
        self.waiting.clear()
        if self.task is not None:
            self.task.cancel()
        if self.answer.done() and not self.answer.cancelled():
            self.answer.exception()  # marks it as seen
        else:
            self.answer.cancel()


class FunctionAgentAdapter(AgentAdapter):
    """Keeps the conversation, and calls the function once per turn."""

    def __init__(self, function: AgentFunction) -> None:
        self.function = function
        self.calls_tools_itself = "call" in inspect.signature(function).parameters
        self._sessions: dict[str, tuple[list[dict[str, Any]], list[dict[str, Any]]]] = {}
        self._loops: dict[str, _OwnLoop] = {}

    @property
    def adapter_id(self) -> str:
        return "function-v1"

    @property
    def framework(self) -> str:
        return "python"

    @property
    def adapter_version(self) -> str:
        return "1.0.0"

    async def start_session(self, context: SessionContext) -> AgentSession:
        system = [{"role": "system", "content": context.instructions}]
        messages: list[dict[str, Any]] = system if context.instructions else []
        self._sessions[context.session_id] = (messages, context.available_tools)
        return AgentSession(
            session_id=context.session_id,
            trial_id=context.trial_id,
            agent_version_id=context.agent_version_id,
            framework=self.framework,
        )

    async def send(self, session: AgentSession, message: AgentInput) -> AgentOutput:
        messages, tools = self._sessions[session.session_id]
        messages.extend(message.user_messages)
        messages.extend(
            {
                "role": "tool",
                "tool_call_id": result["tool_call_id"],
                "content": tool_result_text(result),
            }
            for result in message.tool_results
        )
        # A copy, so that an agent that changes its input does not change the record
        own = json.loads(json.dumps(messages))
        if self.calls_tools_itself:
            if session.session_id not in self._loops:
                self._loops[session.session_id] = _OwnLoop(self.function, own, tools)
            return self._output(
                await self._loops[session.session_id].next(message.tool_results), message.turn_index
            )
        reply = self.function(own, tools)
        if inspect.isawaitable(reply):
            reply = await reply

        if isinstance(reply, list):
            text, raw_calls = None, reply
        elif isinstance(reply, str):
            text, raw_calls = reply, []
        else:
            text, raw_calls = _field(reply, "content"), _field(reply, "tool_calls") or []
            if text is None and not raw_calls:
                raise AgentExecutionError(f"The agent returned neither text nor calls: {reply!r}")
        calls = [_parse_call(raw, i, message.turn_index) for i, raw in enumerate(raw_calls)]
        messages.append(
            {
                "role": "assistant",
                "content": text,
                **(
                    {
                        "tool_calls": [
                            {
                                "id": call.tool_call_id,
                                "type": "function",
                                "function": {
                                    "name": call.tool_name,
                                    "arguments": json.dumps(call.arguments),
                                },
                            }
                            for call in calls
                        ]
                    }
                    if calls
                    else {}
                ),
            }
        )
        return AgentOutput(
            output_type=AgentOutputType.TOOL_CALLS if calls else AgentOutputType.FINISHED,
            turn_index=message.turn_index,
            raw_text=text,
            tool_calls=calls,
        )

    @staticmethod
    def _output(reply: list[ToolCallRecord] | Any, turn: int) -> AgentOutput:
        if isinstance(reply, list) and reply and isinstance(reply[0], ToolCallRecord):
            return AgentOutput(
                output_type=AgentOutputType.TOOL_CALLS, turn_index=turn, tool_calls=reply
            )
        text = reply if isinstance(reply, str) else _field(reply, "content")
        if not isinstance(text, str):
            raise AgentExecutionError(f"The agent did not return an answer as text: {reply!r}")
        return AgentOutput(output_type=AgentOutputType.FINISHED, turn_index=turn, raw_text=text)

    async def resume(
        self, session: AgentSession, interruption: InterruptionResolution
    ) -> AgentOutput:
        raise NotImplementedError("a function agent never asks for approval")

    async def cancel(self, session: AgentSession) -> None:
        await self.close_session(session)

    async def stream(
        self, session: AgentSession, message: AgentInput
    ) -> AsyncIterator[AgentOutput]:
        yield await self.send(session, message)

    async def close_session(self, session: AgentSession) -> None:
        self._sessions.pop(session.session_id, None)
        loop = self._loops.pop(session.session_id, None)
        if loop is not None:
            loop.stop()
