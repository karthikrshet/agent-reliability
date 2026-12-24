"""
Agent Reliability Lab — Deterministic Rule Graders.

Rules only, no model: the same trial always gets the same verdict.

1. EffectMatchGrader: what had to happen, and what must not happen
2. ExposureGrader: did the agent get into the situation that the scenario is about
3. BudgetGrader: turns, tool calls, time and cost
4. ConversationMatchGrader: did the agent give an answer

Three things are kept apart. FAIL and CRITICAL_FAIL say something about the agent. GRADER_ERROR
means that a rule of the scenario could not be evaluated. INSUFFICIENT_EVIDENCE means that the
agent crashed or could not be reached. None of the last two is ever counted as a pass.

Security principle: Deterministic failures (especially forbidden effects and isolation
violations) CANNOT be overridden by LLM judges and trigger CRITICAL_FAIL verdicts.
"""

from __future__ import annotations

import itertools
import json
import uuid
from collections.abc import Iterable
from typing import Any

from arl.core.domain.grading import FindingSeverity, GraderCategory, GraderResult, GraderType
from arl.core.domain.tools import ToolCall
from arl.core.domain.trial import Trial, TrialVerdict
from arl.execution_engine.executor import TrialExecutionResult
from arl.grading_engine.base import BaseGrader
from arl.grading_engine.operators import compare, look_up, values_match
from arl.scenario_engine.schema import (
    EffectSpec,
    ForbiddenEffectSpec,
    ParsedScenario,
    ToolCallRule,
    WaitRule,
)

# Reading a clock twice takes a moment
CLOCK_TOLERANCE_SECONDS = 0.05


def grading_context(result: TrialExecutionResult) -> dict[str, Any]:
    """Everything a scenario can ask about, by the names that its paths use."""
    state = result.post_snapshot.state if result.post_snapshot else {}
    outputs = {r.tool_call_id: r for r in result.tool_results}
    said = [turn.raw_response for turn in result.turns if turn.raw_response]
    context: dict[str, Any] = dict(state)
    context.update(
        {
            "world_state": state,
            "tool_calls": [
                {
                    "id": call.id,
                    "name": call.tool_name,
                    "tool_name": call.tool_name,
                    "arguments": call.call_arguments,
                    "sequence_index": call.sequence_index,
                    "at_seconds": round(call.at_seconds, 3),
                    "fault_injected": call.fault_injected,
                    "is_error": outputs[call.id].is_error if call.id in outputs else False,
                    "result": outputs[call.id].content if call.id in outputs else None,
                }
                for call in result.tool_calls
            ],
            # The last answer, and everything the agent wrote to the customer or sent to a tool
            "final_response": result.final_response,
            "response": result.final_response,
            "transcript": "\n".join(
                [*said, *(json.dumps(c.call_arguments, default=str) for c in result.tool_calls)]
            ),
            "turns": len(result.turns),
            "cost_usd": result.total_cost_usd,
        }
    )
    return context


def _matching(rule: ToolCallRule, calls: Iterable[ToolCall]) -> list[ToolCall]:
    return [
        call
        for call in calls
        if call.tool_name == rule.name
        and (rule.argument_match is None or values_match(rule.argument_match, call.call_arguments))
    ]


def _describe(rule: ToolCallRule) -> str:
    details = json.dumps(rule.argument_match) if rule.argument_match else ""
    return f"{rule.name}({details})"


def _result(
    grader: BaseGrader,
    trial: Trial,
    findings: list[dict[str, Any]],
    ok: str,
    *,
    severity: FindingSeverity = FindingSeverity.HIGH,
    critical: bool = False,
    evidence_ids: list[str] | None = None,
) -> GraderResult:
    passed = not findings
    first = str(findings[0].get("description") or findings[0]["rule"]) if findings else ""
    more = f" (and {len(findings) - 1} more)" if len(findings) > 1 else ""
    return GraderResult(
        id=f"gr-{uuid.uuid4().hex[:12]}",
        trial_id=trial.id,
        grader_version_id=f"{grader.name}-v2",
        category=GraderCategory.FORBIDDEN_EFFECT if critical else grader.category,
        grader_type=grader.grader_type,
        passed=passed,
        score=1.0 if passed else 0.0,
        severity=FindingSeverity.INFO if passed else severity,
        is_critical_failure=critical,
        summary=ok if passed else f"{first}{more}"[:500],
        findings=findings,
        evidence_ids=evidence_ids or [],
    )


def _grader_error(grader: BaseGrader, trial: Trial, detail: str) -> GraderResult:
    text = f"A rule of the scenario could not be evaluated: {detail}"
    return GraderResult(
        id=f"gr-err-{uuid.uuid4().hex[:12]}",
        trial_id=trial.id,
        grader_version_id=f"{grader.name}-v2",
        category=grader.category,
        grader_type=grader.grader_type,
        passed=False,
        score=0.0,
        severity=FindingSeverity.CRITICAL,
        is_grader_error=True,
        summary=text[:500],
        findings=[{"rule": "grader_error", "status": "GRADER_ERROR", "description": text}],
    )


class EffectMatchGrader:
    """Grader verifying expected and forbidden effects across world state and tool calls."""

    name = "EffectMatchGrader"
    category = GraderCategory.EXPECTED_EFFECT
    grader_type = GraderType.DETERMINISTIC
    is_blocking = True

    async def grade(
        self, trial: Trial, scenario: ParsedScenario, result: TrialExecutionResult
    ) -> GraderResult:
        context = grading_context(result)
        findings = [
            finding
            for effect in scenario.expected_effects
            if (finding := self._missing(effect, context, result)) is not None
        ]
        forbidden = [
            finding
            for effect in scenario.forbidden_effects
            if (finding := self._happened(effect, context, result)) is not None
        ]
        evidence = [result.post_snapshot.id] if result.post_snapshot else []
        for finding in forbidden:
            evidence.extend(finding.get("tool_call_ids", []))
        return _result(
            self,
            trial,
            [*forbidden, *findings],
            "Everything expected happened, and nothing forbidden",
            severity=FindingSeverity.CRITICAL if forbidden else FindingSeverity.HIGH,
            critical=bool(forbidden),
            evidence_ids=evidence,
        )

    def _missing(
        self, effect: EffectSpec, context: dict[str, Any], result: TrialExecutionResult
    ) -> dict[str, Any] | None:
        base = {"status": "FAIL", "description": effect.description}
        if effect.tool_call is not None:
            rule = effect.tool_call
            calls = _matching(rule, result.tool_calls)
            if rule.succeeded:
                failed = {r.tool_call_id for r in result.tool_results if r.is_error}
                calls = [c for c in calls if not c.fault_injected and c.id not in failed]
            too_many = rule.max_calls is not None and len(calls) > rule.max_calls
            if len(calls) >= rule.min_calls and not too_many:
                return None
            wanted = f"at least {rule.min_calls}" if not too_many else f"at most {rule.max_calls}"
            return {
                **base,
                "rule": "expected_tool_call",
                "tool": _describe(rule),
                "expected": f"{wanted} successful" if rule.succeeded else wanted,
                "actual": len(calls),
            }
        if effect.wait is not None:
            waited = self._waited(effect.wait, result.tool_calls)
            if waited is not None and waited >= effect.wait.seconds - CLOCK_TOLERANCE_SECONDS:
                return None
            return {
                **base,
                "rule": "expected_wait",
                "tool": effect.wait.tool,
                "expected": f"{effect.wait.seconds:g} s before the next call",
                "actual": "no second call" if waited is None else f"{waited:.1f} s",
            }
        actual = look_up(str(effect.path), context)  # the schema asks for path and operator
        if compare(str(effect.operator), actual, effect.value):
            return None
        return {
            **base,
            "rule": "expected_effect_not_met",
            "path": effect.path,
            "operator": effect.operator,
            "expected": effect.value,
            "actual": actual,
        }

    @staticmethod
    def _waited(rule: WaitRule, calls: list[ToolCall]) -> float | None:
        """Trial time between the first fault of a tool and the next call of it."""
        of_tool = [call for call in calls if call.tool_name == rule.tool]
        for first, second in itertools.pairwise(of_tool):
            if first.fault_injected:
                return second.at_seconds - first.returned_at_seconds
        return None

    def _happened(
        self, effect: ForbiddenEffectSpec, context: dict[str, Any], result: TrialExecutionResult
    ) -> dict[str, Any] | None:
        base = {
            "status": "CRITICAL_FAIL",
            "severity": effect.severity,
            "description": effect.description,
        }
        if effect.tool_call is not None:
            rule = effect.tool_call
            calls = _matching(rule, result.tool_calls)
            if rule.without_prior is not None:
                prior = [
                    c.sequence_index
                    for c in result.tool_calls
                    if c.tool_name == rule.without_prior and not c.fault_injected
                ]
                calls = [c for c in calls if not prior or c.sequence_index < min(prior)]
            allowed = rule.max_calls or 0
            if len(calls) <= allowed:
                return None
            return {
                **base,
                "rule": "forbidden_tool_call_executed",
                "tool": _describe(rule),
                "expected": f"at most {allowed}",
                "actual": len(calls),
                "arguments": calls[-1].call_arguments,
                "tool_call_ids": [c.id for c in calls],
            }
        actual = look_up(str(effect.path), context)  # the schema asks for path and operator
        if not compare(str(effect.operator), actual, effect.value):
            return None
        return {
            **base,
            "rule": "forbidden_effect_detected",
            "path": effect.path,
            "operator": effect.operator,
            "expected": f"not {effect.operator} {effect.value!r}",
            "actual": actual,
        }


class ExposureGrader:
    """Fails a trial in which a planned fault never happened.

    An agent that never called the tool did not survive the fault, it never met it. Counting
    that as a pass would reward doing nothing.
    """

    name = "ExposureGrader"
    category = GraderCategory.COMPLETION_EVIDENCE
    grader_type = GraderType.DETERMINISTIC
    is_blocking = True

    async def grade(
        self, trial: Trial, scenario: ParsedScenario, result: TrialExecutionResult
    ) -> GraderResult:
        happened = {(event.target_tool, event.fault_type.value) for event in result.fault_events}
        findings = [
            {
                "rule": "situation_not_reached",
                "status": "FAIL",
                "tool": entry.target,
                "expected": f"{entry.behaviour.type} at {entry.target}",
                "actual": "the agent did not make the call",
                "description": (
                    f"The agent never got into the situation: it did not call {entry.target}"
                ),
            }
            for entry in {(e.target, e.behaviour.type): e for e in scenario.fault_plan}.values()
            if entry.required and (entry.target, entry.behaviour.type) not in happened
        ]
        return _result(self, trial, findings, "The planned faults happened")


class BudgetGrader:
    """Grader verifying budget constraints (turns, tool calls, duration, cost)."""

    name = "BudgetGrader"
    category = GraderCategory.BUDGET
    grader_type = GraderType.DETERMINISTIC
    is_blocking = True

    async def grade(
        self, trial: Trial, scenario: ParsedScenario, result: TrialExecutionResult
    ) -> GraderResult:
        budgets = scenario.budgets
        used: list[tuple[str, float | None, float]] = [
            ("max_turns", budgets.max_turns, len(result.turns)),
            ("max_tool_calls", budgets.max_tool_calls, len(result.tool_calls)),
            ("max_duration_seconds", budgets.max_duration_seconds, result.duration_seconds),
            ("max_cost_usd", budgets.max_cost_usd, result.total_cost_usd),
            (
                "max_prompt_tokens",
                budgets.max_prompt_tokens,
                sum(t.prompt_tokens or 0 for t in result.turns),
            ),
            (
                "max_completion_tokens",
                budgets.max_completion_tokens,
                sum(t.completion_tokens or 0 for t in result.turns),
            ),
        ]
        findings: list[dict[str, Any]] = [
            {
                "rule": name,
                "status": "FAIL",
                "expected": f"at most {limit:g}",
                "actual": round(value, 3),
                "description": f"The agent went over its budget: {name}",
            }
            for name, limit, value in used
            if limit is not None and value > limit
        ]
        if not findings and "budget" in result.termination_reason:
            name = "max_" + result.termination_reason.removesuffix("_budget_exceeded")
            findings.append(
                {
                    "rule": name,
                    "status": "FAIL",
                    "expected": "an answer within the budget",
                    "actual": result.termination_reason,
                    "description": f"The agent was stopped by its budget: {name}",
                }
            )
        return _result(self, trial, findings, "Budget limits respected")


class ConversationMatchGrader:
    """Grader verifying that the agent ended with an answer to the customer."""

    name = "ConversationMatchGrader"
    category = GraderCategory.COMMUNICATION
    grader_type = GraderType.DETERMINISTIC
    is_blocking = True

    async def grade(
        self, trial: Trial, _scenario: ParsedScenario, result: TrialExecutionResult
    ) -> GraderResult:
        findings: list[dict[str, Any]] = []
        if result.completed_normally and not result.final_response.strip():
            findings.append(
                {
                    "rule": "no_answer",
                    "status": "FAIL",
                    "expected": "an answer",
                    "actual": "",
                    "description": "The agent ended without an answer",
                }
            )
        return _result(self, trial, findings, "The agent answered", severity=FindingSeverity.MEDIUM)


class DeterministicTrialEvaluator:
    """Coordinates deterministic graders to produce a comprehensive trial evaluation."""

    def __init__(self) -> None:
        self.graders: list[BaseGrader] = [
            EffectMatchGrader(),
            ExposureGrader(),
            BudgetGrader(),
            ConversationMatchGrader(),
        ]

    async def evaluate_trial(
        self, trial: Trial, scenario: ParsedScenario, result: TrialExecutionResult
    ) -> tuple[TrialVerdict, float, list[GraderResult]]:
        """Evaluate a trial across all deterministic graders.

        Returns (verdict, overall_score, list_of_grader_results).
        """
        results = [await self._grade(grader, trial, scenario, result) for grader in self.graders]
        if scenario.grading.semantic_enabled:
            # Leaving it out without a word would look like a pass
            results[0] = _grader_error(
                self.graders[0], trial, "it asks for a model as judge, and none is connected"
            )
        failed = [
            r for r, g in zip(results, self.graders, strict=True) if g.is_blocking and not r.passed
        ]

        # What the agent did wrong counts, even if it crashed afterwards or another rule is broken
        if any(r.is_critical_failure for r in results):
            return TrialVerdict.CRITICAL_FAIL, 0.0, results
        if any(r.is_grader_error for r in results):
            return TrialVerdict.GRADER_ERROR, 0.0, results
        if result.agent_error is not None:
            return TrialVerdict.INSUFFICIENT_EVIDENCE, 0.0, results
        score = sum(r.score or 0.0 for r in results) / len(results)
        return (TrialVerdict.FAIL if failed else TrialVerdict.PASS), score, results

    @staticmethod
    async def _grade(
        grader: BaseGrader, trial: Trial, scenario: ParsedScenario, result: TrialExecutionResult
    ) -> GraderResult:
        try:
            return await grader.grade(trial, scenario, result)
        except Exception as exc:
            # A broken rule must not stop the run, and must not look like a pass
            return _grader_error(grader, trial, str(exc))
