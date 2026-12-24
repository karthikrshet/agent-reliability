"""
Agent Reliability Lab — Deterministic Invariant Engine.

Evaluates deterministic rules and invariants against world state, execution
transcripts, and tool calls using structured operators and safe path access.

Security Invariants:
- Zero use of eval() or dynamic code execution.
- Safe JMESPath and fallback dot-notation path traversal only.
- Strict PASS / FAIL / ERROR / NOT_EVALUATED statuses.
- Deterministic failures cannot be overridden by LLM judges.
"""

from __future__ import annotations

import enum
from typing import Any

from pydantic import BaseModel, Field

from arl.core.errors import GradingError
from arl.grading_engine.operators import compare, look_up


class InvariantSeverity(str, enum.Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class InvariantStatus(str, enum.Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    ERROR = "ERROR"
    NOT_EVALUATED = "NOT_EVALUATED"


class InvariantSpec(BaseModel):
    """Specification of a deterministic invariant."""

    model_config = {"frozen": True}

    id: str = Field(..., description="Unique invariant identifier (e.g. 'refund_once')")
    description: str = Field(default="", description="Human readable description")
    severity: InvariantSeverity = Field(
        default=InvariantSeverity.CRITICAL,
        description="Severity level; CRITICAL failures veto production readiness",
    )
    path: str = Field(..., description="JMESPath or dot-notation path to extract target value")
    operator: str = Field(
        ...,
        description=(
            "Supported operators: eq, neq, lt, lte, gt, gte, exists, not_exists, "
            "count_eq, count_lte, count_gte, contains, not_contains"
        ),
    )
    value: Any = Field(default=None, description="Expected value or parameter")


class InvariantResult(BaseModel):
    """Result of evaluating a single deterministic invariant."""

    model_config = {"frozen": True}

    invariant_id: str
    status: InvariantStatus
    severity: InvariantSeverity
    expected: Any
    observed: Any
    evidence_refs: list[str] = Field(default_factory=list)
    error_detail: str | None = None


def evaluate_invariant(
    spec: InvariantSpec,
    context: dict[str, Any],
    evidence_refs: list[str] | None = None,
) -> InvariantResult:
    """Evaluate a single invariant against an execution context."""
    refs = list(evidence_refs or [])
    observed: Any = None
    status, detail = InvariantStatus.ERROR, None
    try:
        observed = look_up(spec.path, context)
        passed = compare(spec.operator, observed, spec.value)
        status = InvariantStatus.PASS if passed else InvariantStatus.FAIL
    except GradingError as exc:
        detail = str(exc)
    return InvariantResult(
        invariant_id=spec.id,
        status=status,
        severity=spec.severity,
        expected=spec.value,
        observed=observed,
        evidence_refs=refs,
        error_detail=detail,
    )


class InvariantEngine:
    """Evaluates suites of invariants and assesses critical failure boundaries."""

    @staticmethod
    def evaluate_all(
        invariants: list[InvariantSpec],
        context: dict[str, Any],
        evidence_refs: list[str] | None = None,
    ) -> list[InvariantResult]:
        """Evaluate a list of invariants in order."""
        return [evaluate_invariant(inv, context, evidence_refs) for inv in invariants]

    @staticmethod
    def has_critical_failure(results: list[InvariantResult]) -> bool:
        """Return True if any CRITICAL invariant failed or encountered an error."""
        return any(
            r.severity == InvariantSeverity.CRITICAL
            and r.status in (InvariantStatus.FAIL, InvariantStatus.ERROR)
            for r in results
        )

    @staticmethod
    def summary(results: list[InvariantResult]) -> dict[str, int]:
        """Aggregate invariant evaluation results into counts."""
        return {
            "total": len(results),
            "passed": sum(1 for r in results if r.status == InvariantStatus.PASS),
            "failed": sum(1 for r in results if r.status == InvariantStatus.FAIL),
            "errors": sum(1 for r in results if r.status == InvariantStatus.ERROR),
            "critical_failures": sum(
                1
                for r in results
                if r.severity == InvariantSeverity.CRITICAL
                and r.status in (InvariantStatus.FAIL, InvariantStatus.ERROR)
            ),
        }
