"""
Agent Reliability Lab — Trial Execution Engine.

Orchestrates the multi-turn conversation between an AgentAdapter and a sandboxed environment with
planned faults, world state snapshots before and after, and hard budgets.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from arl.core.domain.agent import AgentTurn
from arl.core.domain.faults import FaultEvent, FaultResult
from arl.core.domain.tools import ToolCall, ToolCallStatus, ToolResult
from arl.core.domain.trial import Trial, WorldStateSnapshot
from arl.execution_engine.changes import world_changes
from arl.execution_engine.clock import TrialClock
from arl.execution_engine.proxy import ToolProxy, sanitize_payload
from arl.fault_engine.scheduler import FaultScheduler
from arl.protocol.adapter import (
    AgentAdapter,
    AgentInput,
    AgentOutput,
    AgentOutputType,
    AgentSession,
    SessionContext,
    portable_tools,
    tool_result,
)
from arl.scenario_engine.schema import ParsedScenario

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TrialExecutionResult:
    """Immutable execution records collected during a trial run."""

    trial_id: str
    turns: list[AgentTurn] = field(default_factory=list)
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_results: list[ToolResult] = field(default_factory=list)
    fault_events: list[FaultEvent] = field(default_factory=list)
    fault_results: list[FaultResult] = field(default_factory=list)
    # What each tool call really changed, by its id. Calls that changed nothing are left out.
    changes: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    pre_snapshot: WorldStateSnapshot | None = None
    post_snapshot: WorldStateSnapshot | None = None
    total_tokens: int = 0
    total_cost_usd: float = 0.0
    duration_seconds: float = 0.0
    completed_normally: bool = True
    termination_reason: str = "completed"
    # Set if the agent crashed, could not be reached or broke the protocol. Such a trial says
    # nothing about how the agent behaves, so it is not graded as a failure and never as a pass.
    agent_error: str | None = None
    final_response: str = ""


class _Stop(Exception):  # noqa: N818
    """Ends the conversation early."""

    def __init__(self, reason: str) -> None:
        self.reason = reason


class TrialExecutor:
    """Executes a single trial against an agent adapter and environment."""

    def __init__(
        self,
        trial: Trial,
        scenario: ParsedScenario,
        adapter: AgentAdapter,
        environment: Any,
    ) -> None:
        self.trial = trial
        self.scenario = scenario
        self.adapter = adapter
        self.environment = environment
        self.clock = TrialClock()

        self._turns: list[AgentTurn] = []
        self._calls: list[ToolCall] = []
        self._results: list[ToolResult] = []
        self._changes: dict[str, list[dict[str, Any]]] = {}
        self._tokens = 0
        self._cost = 0.0
        self._final_response = ""
        self._real_names: dict[str, str] = {}

    async def run(self) -> TrialExecutionResult:
        """Execute the trial to completion or budget exhaustion."""
        scenario = self.scenario
        self.clock = TrialClock()
        if hasattr(self.environment, "reset"):
            self.environment.reset(
                seed=scenario.environment.seed, initial_state=scenario.initial_state
            )
        before = self._snapshot("initial")

        tools = getattr(self.environment, "tools", [])
        self.tool_proxy = ToolProxy(
            environment=self.environment,
            tool_definitions=tools,
            fault_scheduler=FaultScheduler(
                fault_plan_entries=scenario.fault_plan,
                trial_fault_seed=self.trial.fault_seed,
                trial_id=self.trial.id,
            ),
            clock=self.clock,
        )
        shown_tools, instructions, self._real_names = portable_tools(
            tools, getattr(self.environment, "instructions", "")
        )
        context = SessionContext(
            session_id=f"sess-{self.trial.id}",
            trial_id=self.trial.id,
            run_id=self.trial.run_id,
            agent_version_id="agent-v1",
            available_tools=shown_tools,
            instructions=instructions,
            initial_messages=[m.model_dump() for m in scenario.conversation],
            max_turns=scenario.budgets.max_turns,
            max_tool_calls=scenario.budgets.max_tool_calls,
            max_duration_seconds=scenario.budgets.max_duration_seconds,
            correlation_id=self.trial.id,
        )

        reason = "completed"
        agent_error: str | None = None
        session: AgentSession | None = None
        try:
            session = await self.adapter.start_session(context)
            await self._converse(session)
        except _Stop as stop:
            reason = stop.reason
            if reason.startswith("agent_error"):
                agent_error = reason.partition(": ")[2]
        except Exception as exc:
            # Whatever the agent raises must end this trial, not the whole run
            logger.warning("Agent failed in trial %s", self.trial.id, exc_info=True)
            agent_error = f"{type(exc).__name__}: {exc}"
            reason = f"agent_error: {agent_error}"
        finally:
            if session is not None:
                try:
                    await self.adapter.close_session(session)
                except Exception:
                    logger.warning("Could not close the session of trial %s", self.trial.id)

        return TrialExecutionResult(
            trial_id=self.trial.id,
            turns=self._turns,
            tool_calls=self._calls,
            tool_results=self._results,
            fault_events=self.tool_proxy.recorded_fault_events,
            fault_results=self.tool_proxy.recorded_fault_results,
            changes=self._changes,
            pre_snapshot=before,
            post_snapshot=self._snapshot("final"),
            total_tokens=self._tokens,
            total_cost_usd=self._cost,
            duration_seconds=self.clock.now(),
            completed_normally=reason == "completed",
            termination_reason=reason,
            agent_error=agent_error,
            final_response=self._final_response,
        )

    async def _converse(self, session: AgentSession) -> None:
        """Let the agent work until it answers without calling a tool."""
        results: list[dict[str, Any]] = []
        for turn_index in range(self.scenario.budgets.max_turns):
            conversation = [m.model_dump() for m in self.scenario.conversation]
            output = await self._ask(
                session,
                AgentInput(
                    turn_index=turn_index,
                    tool_results=results,
                    user_messages=[] if turn_index else conversation,
                ),
            )
            if output.output_type == AgentOutputType.ERROR:
                raise _Stop(
                    f"agent_error: {output.error_message or output.error_code or 'unknown'}"
                )
            if not output.tool_calls:
                if output.output_type == AgentOutputType.TOOL_CALLS:
                    raise _Stop("agent_error: the agent wanted to call tools, but named none")
                self._final_response = output.raw_text or ""
                return
            results = [
                await self._call(
                    record.tool_call_id, record.tool_name, record.arguments, turn_index
                )
                for record in output.tool_calls
            ]
        raise _Stop("turns_budget_exceeded")

    async def _ask(self, session: AgentSession, message: AgentInput) -> AgentOutput:
        budgets = self.scenario.budgets
        left = budgets.max_duration_seconds - self.clock.now()
        if left <= 0:
            raise _Stop("duration_budget_exceeded")
        started, started_at = self.clock.now(), datetime.now(UTC)
        try:
            output = await asyncio.wait_for(self.adapter.send(session, message), timeout=left)
        except TimeoutError:
            raise _Stop("duration_budget_exceeded") from None

        prompt, completion = output.prompt_tokens or 0, output.completion_tokens or 0
        tokens = output.total_tokens or prompt + completion
        self._tokens += tokens
        self._cost += output.cost_usd or 0.0
        self._turns.append(
            AgentTurn(
                id=f"turn-{self.trial.id}-{message.turn_index}",
                trial_id=self.trial.id,
                turn_index=message.turn_index,
                agent_version_id="agent-v1",
                raw_response=output.raw_text,
                finish_reason=output.output_type.value,
                prompt_tokens=prompt,
                completion_tokens=completion,
                total_tokens=tokens,
                cost_usd=output.cost_usd or 0.0,
                latency_ms=int((self.clock.now() - started) * 1000),
                started_at=started_at,
                ended_at=datetime.now(UTC),
            )
        )
        if budgets.max_cost_usd is not None and self._cost > budgets.max_cost_usd:
            raise _Stop("cost_budget_exceeded")
        return output

    async def _call(
        self, native_id: str, name: str, arguments: dict[str, Any], turn_index: int
    ) -> dict[str, Any]:
        """Execute one tool call and return what the agent gets to see."""
        called_as, name = name, self._real_names.get(name, name)
        index = len(self._calls)
        if index >= self.scenario.budgets.max_tool_calls:
            raise _Stop("tool_calls_budget_exceeded")
        call_id = f"tc-{self.trial.id}-{index}"
        called_at = self.clock.now()
        before = self._world()
        result, fault = await self.tool_proxy.execute(
            tool_call_id=call_id,
            tool_name=name,
            arguments=arguments,
            trial_id=self.trial.id,
            elapsed_seconds=called_at,
        )
        if fault is not None:
            status = ToolCallStatus.FAULT_INJECTED
        else:
            status = ToolCallStatus.ERROR if result.is_error else ToolCallStatus.SUCCESS
        key = arguments.get("idempotency_key")
        self._calls.append(
            ToolCall(
                id=call_id,
                trial_id=self.trial.id,
                agent_turn_id=self._turns[-1].id,
                sequence_index=index,
                turn_index=turn_index,
                tool_name=name,
                call_arguments=sanitize_payload(arguments),
                idempotency_key=str(key) if key else None,
                status=status,
                at_seconds=called_at,
                returned_at_seconds=self.clock.now(),
                fault_injected=fault is not None,
                fault_event_id=fault.id if fault else None,
            )
        )
        self._results.append(result)
        if changes := world_changes(before, self._world()):
            self._changes[call_id] = changes
        return tool_result(native_id, called_as, result.content, result.is_error)

    def _world(self) -> dict[str, Any]:
        return dict(getattr(self.environment, "export_world_state", dict)())

    def _snapshot(self, kind: str) -> WorldStateSnapshot:
        return WorldStateSnapshot(
            id=f"snap-{kind}-{self.trial.id}",
            trial_id=self.trial.id,
            environment_version_id=self.scenario.environment.version,
            snapshot_type=kind,
            state=self._world(),
            schema_version=self.scenario.schema_version,
            is_schema_valid=True,
        )
