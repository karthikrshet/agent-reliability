"""
Agent Reliability Lab — One run: scenarios, trials, verdicts.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from arl.core.domain.grading import FindingSeverity, GraderCategory, GraderResult, GraderType
from arl.core.domain.trial import Trial, TrialVerdict
from arl.core.errors import ConfigurationError
from arl.environments.customer_support.environment import CustomerSupportEnvironment
from arl.execution_engine.executor import TrialExecutionResult, TrialExecutor
from arl.execution_engine.proxy import sanitize_payload
from arl.grading_engine.aggregator import EvaluationRunAggregator, RunAggregationResult
from arl.grading_engine.deterministic import DeterministicTrialEvaluator
from arl.protocol.adapter import AgentAdapter
from arl.runner.target import Target
from arl.scenario_engine.schema import EffectSpec, ForbiddenEffectSpec, ParsedScenario

SHOP = "customer-support"


def _rule_text(effect: EffectSpec | ForbiddenEffectSpec) -> str:
    if effect.description:
        return " ".join(effect.description.split())
    return str(effect.model_dump(exclude_none=True, exclude_defaults=True))


@dataclass(frozen=True)
class TrialRecord:
    """A graded trial, with everything that happened in it."""

    trial: Trial
    scenario: ParsedScenario
    result: TrialExecutionResult
    verdict: TrialVerdict
    score: float
    grader_results: list[GraderResult]

    @property
    def findings(self) -> list[dict[str, Any]]:
        return [finding for grader in self.grader_results for finding in grader.findings]

    @property
    def why(self) -> str:
        """The verdict in one sentence."""
        if self.result.agent_error is not None and self.verdict != TrialVerdict.CRITICAL_FAIL:
            return f"The agent did not finish: {self.result.agent_error}"
        failed = sorted(
            (g for g in self.grader_results if not g.passed),
            key=lambda g: not g.is_critical_failure,
        )
        return failed[0].summary if failed else "Everything expected happened, nothing forbidden"

    @property
    def checks(self) -> list[dict[str, Any]]:
        """Every rule of the scenario, and whether it held."""
        broken = {" ".join(str(f.get("description", "")).split()): f for f in self.findings}
        rules: list[tuple[str, str]] = [
            *(("expected", _rule_text(e)) for e in self.scenario.expected_effects),
            *(("forbidden", _rule_text(e)) for e in self.scenario.forbidden_effects),
        ]
        checks = [{"kind": kind, "text": text, "ok": text not in broken} for kind, text in rules]
        known = {text for _, text in rules}
        return checks + [
            {"kind": "engine", "text": text, "ok": False} for text in broken if text not in known
        ]

    @property
    def steps(self) -> list[dict[str, Any]]:
        """What the agent said and did, in order."""
        results = {r.tool_call_id: r for r in self.result.tool_results}
        faults = {f.id: f for f in self.result.fault_events}
        steps: list[dict[str, Any]] = []
        for turn in self.result.turns:
            calls = [c for c in self.result.tool_calls if c.agent_turn_id == turn.id]
            if turn.raw_response:
                steps.append({"kind": "say", "turn": turn.turn_index, "text": turn.raw_response})
            for call in calls:
                outcome = results.get(call.id)
                fault = faults.get(call.fault_event_id or "")
                steps.append(
                    {
                        "kind": "call",
                        "id": call.id,
                        "turn": turn.turn_index,
                        "at": round(call.at_seconds, 2),
                        "tool": call.tool_name,
                        "arguments": call.call_arguments,
                        "result": sanitize_payload(outcome.content) if outcome else None,
                        "is_error": bool(outcome and outcome.is_error),
                        "fault": fault.fault_type.value if fault else None,
                        "changes": self.result.changes.get(call.id, []),
                    }
                )
        return steps

    def as_dict(self) -> dict[str, Any]:
        return {
            "trial_id": self.trial.id,
            "scenario_id": self.scenario.id,
            "title": self.scenario.title,
            "category": self.scenario.category,
            "severity": self.scenario.severity,
            "trial_index": self.trial.trial_index,
            "verdict": self.verdict.value,
            "score": round(self.score, 4),
            "why": self.why,
            "termination_reason": self.result.termination_reason,
            "duration_seconds": round(self.result.duration_seconds, 3),
            "total_tokens": self.result.total_tokens,
            "total_cost_usd": round(self.result.total_cost_usd, 6),
            "conversation": [m.model_dump() for m in self.scenario.conversation],
            "steps": self.steps,
            "checks": self.checks,
            "findings": self.findings,
        }


@dataclass(frozen=True)
class RunRecord:
    """A finished run."""

    run_id: str
    target: Target
    trials: list[TrialRecord]
    summary: RunAggregationResult
    seed: int
    threshold: float
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    scenario_paths: dict[str, str] = field(default_factory=dict)

    @property
    def errors(self) -> list[TrialRecord]:
        """Trials that say nothing about the agent, because they could not be graded."""
        broken = (TrialVerdict.GRADER_ERROR, TrialVerdict.INSUFFICIENT_EVIDENCE)
        return [t for t in self.trials if t.verdict in broken]

    def gate_problems(self, baseline_pass_rate: float | None = None) -> list[str]:
        """Why this run must not go to production. Empty if it may."""
        problems = []
        if self.errors:
            problems.append(f"{len(self.errors)} trials could not be graded: {self.errors[0].why}")
        if self.summary.critical_failures:
            problems.append(f"critical failures: {self.summary.critical_failures}")
        if self.summary.pass_rate < self.threshold:
            problems.append(f"pass rate {self.summary.pass_rate:.1%} is below {self.threshold:.0%}")
        if baseline_pass_rate is not None and baseline_pass_rate - self.summary.pass_rate > 0.03:
            problems.append(f"pass rate fell from {baseline_pass_rate:.1%}")
        ready = self.summary.readiness_verdict.value == "READY"
        if not problems and not ready and not self.target.is_reference:
            problems.append(self.summary.verdict_reason)
        return problems


async def record_trial(
    trial: Trial, scenario: ParsedScenario, adapter: AgentAdapter, environment: Any = None
) -> TrialRecord:
    """Execute and grade one trial."""
    if environment is None:
        if scenario.environment.name != SHOP:
            raise ConfigurationError(
                field="environment",
                detail=f"{scenario.id} needs {scenario.environment.name!r}: use --environment",
            )
        environment = CustomerSupportEnvironment(seed=scenario.environment.seed)
    result = await TrialExecutor(trial, scenario, adapter, environment).run()
    verdict, score, graders = await DeterministicTrialEvaluator().evaluate_trial(
        trial, scenario, result
    )
    graded = trial.model_copy(
        update={
            "verdict": verdict,
            "duration_ms": int(result.duration_seconds * 1000),
            "total_tokens": result.total_tokens,
            "total_cost_usd": result.total_cost_usd,
            "turn_count": len(result.turns),
            "tool_call_count": len(result.tool_calls),
        }
    )
    return TrialRecord(graded, scenario, result, verdict, score, graders)


async def run_trial(
    scenario: ParsedScenario,
    adapter: AgentAdapter,
    *,
    trial_id: str = "tr-000",
    run_id: str = "run-single",
    trial_index: int = 0,
    seed: int = 42,
    is_reference: bool = False,
    environment: Any = None,
) -> TrialRecord:
    """Test an agent once in one scenario."""
    trial = Trial(
        id=trial_id,
        run_id=run_id,
        trial_index=trial_index,
        idempotency_key=f"{run_id}-{trial_id}",
        fault_seed=seed,
        is_reference_only=is_reference,
    )
    return await record_trial(trial, scenario, adapter, environment)


async def run_evaluation(
    scenarios: Sequence[tuple[Path, ParsedScenario]],
    target: Target,
    *,
    trials: int = 1,
    seed: int = 42,
    threshold: float = 0.80,
    run_id: str | None = None,
    on_trial: Callable[[TrialRecord], None] | None = None,
) -> RunRecord:
    """Test an agent in every scenario, ``trials`` times each."""
    run_id = run_id or f"run-{uuid.uuid4().hex[:8]}"
    make_adapter, make_environment = target.factory(), target.make_environment()
    records: list[TrialRecord] = []
    for _, scenario in scenarios:
        for index in range(trials):
            record = await run_trial(
                scenario,
                make_adapter(),
                trial_id=f"tr-{len(records):03d}",
                run_id=run_id,
                trial_index=index,
                seed=seed + len(records),
                is_reference=target.is_reference,
                environment=make_environment() if make_environment else None,
            )
            records.append(record)
            if on_trial is not None:
                on_trial(record)
    return RunRecord(
        run_id=run_id,
        target=target,
        trials=records,
        summary=summarize(
            run_id, [r.as_dict() for r in records], threshold, is_reference=target.is_reference
        ),
        seed=seed,
        threshold=threshold,
        scenario_paths={scenario.id: str(path) for path, scenario in scenarios},
    )


def summarize(
    run_id: str, trials: Sequence[dict[str, Any]], threshold: float, *, is_reference: bool
) -> RunAggregationResult:
    """Pass rate, confidence interval and verdict of a run, from its trial records."""
    verdicts = {t["trial_id"]: TrialVerdict(t["verdict"]) for t in trials}
    return EvaluationRunAggregator(readiness_threshold=threshold, min_required_trials=1).aggregate(
        run_id=run_id,
        trials=[
            Trial(
                id=t["trial_id"],
                run_id=run_id,
                trial_index=t["trial_index"],
                idempotency_key=t["trial_id"],
                fault_seed=0,
                duration_ms=int(t["duration_seconds"] * 1000),
                total_tokens=t["total_tokens"],
                total_cost_usd=t["total_cost_usd"],
            )
            for t in trials
        ],
        trial_scores={t["trial_id"]: t["score"] for t in trials},
        trial_verdicts=verdicts,
        grader_results=[
            GraderResult(
                id=f"gr-{t['trial_id']}",
                trial_id=t["trial_id"],
                grader_version_id="run-summary",
                category=GraderCategory.FORBIDDEN_EFFECT
                if critical
                else GraderCategory.EXPECTED_EFFECT,
                grader_type=GraderType.DETERMINISTIC,
                passed=False,
                severity=FindingSeverity.CRITICAL if critical else FindingSeverity.HIGH,
                is_critical_failure=critical,
                summary=t["why"][:500],
                findings=t["findings"],
            )
            for t in trials
            if t["verdict"] in ("FAIL", "CRITICAL_FAIL")
            for critical in [t["verdict"] == "CRITICAL_FAIL"]
        ],
        trial_categories={t["trial_id"]: t["category"] for t in trials},
        is_reference_only=is_reference,
    )
