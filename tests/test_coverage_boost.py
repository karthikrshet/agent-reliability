"""Tests for errors, domain models and the health check."""

from __future__ import annotations

import pytest

from arl.core.errors import (
    AgentCommunicationError,
    AgentExecutionError,
    ARLError,
    BudgetExceededError,
    ConcurrentModificationError,
    ConfigurationError,
    DuplicateEffectError,
    EvidenceError,
    FaultInjectionError,
    ForbiddenEffectDetectedError,
    GradingError,
    InfrastructureError,
    InsufficientEvidenceError,
    IsolationViolationError,
    ReadinessThresholdError,
    ScenarioValidationError,
    SecurityViolationError,
    UnauthorizedError,
    WorkerLeaseError,
)


@pytest.mark.unit
def test_core_errors_serialization() -> None:
    """Exercise domain error constructors and serialization helpers."""
    e1 = ARLError("Base error", details={"key": "val"})
    assert "Base error" in str(e1)

    e2 = SecurityViolationError("SSRF_VIOLATION", "Private IP", resource="http://10.0.0.1")
    assert e2.context["violation_type"] == "SSRF_VIOLATION"

    e3 = InfrastructureError("Database down", component="PostgreSQL")
    assert e3.context["component"] == "PostgreSQL"

    e4 = GradingError(grader_id="world_state", trial_id="tr-01", detail="Grader timeout")
    assert e4.context["grader_id"] == "world_state"

    e5 = ScenarioValidationError(path="test.yaml", errors=["missing required field 'budgets'"])
    assert "test.yaml" in str(e5)

    e6 = AgentCommunicationError("Endpoint unreachable", endpoint_url="http://example.com")
    assert e6.context["endpoint_url"] == "http://example.com"

    e7 = AgentExecutionError("Execution failed", agent_version_id="ag-01")
    assert e7.context["agent_version_id"] == "ag-01"

    e8 = BudgetExceededError(budget_type="turns", limit=10, actual=12, trial_id="tr-01")
    assert e8.context["limit"] == 10

    e9 = DuplicateEffectError(tool_name="order.refund", idempotency_key="k1", call_count=2)
    assert e9.context["call_count"] == 2

    e_ev = EvidenceError("trace.json", "run-99")
    assert "Missing required evidence" in str(e_ev)

    e_occ = ConcurrentModificationError("projects", "p-1", 2)
    assert "Concurrent modification" in str(e_occ)

    e10 = ForbiddenEffectDetectedError(
        effect_path="customer.delete", actual_value=True, trial_id="tr-01"
    )
    assert e10.context["trial_id"] == "tr-01"

    e11 = IsolationViolationError(violating_tenant_id="t1", accessed_tenant_id="t2", resource="db")
    assert e11.context["violating_tenant_id"] == "t1"

    e12 = UnauthorizedError(actor="user-1", action="delete", resource="project-1")
    assert e12.context["actor"] == "user-1"

    e13 = WorkerLeaseError(lease_id="l-1", detail="Lease expired")
    assert e13.context["lease_id"] == "l-1"

    e14 = InsufficientEvidenceError(run_id="run-1", completed_trials=2, required_trials=5)
    assert e14.context["completed_trials"] == 2

    e15 = ReadinessThresholdError(run_id="run-1", score=0.75, threshold=0.90)
    assert e15.context["score"] == 0.75

    e16 = FaultInjectionError(fault_type="LATENCY", detail="Timeout exceeded")
    assert e16.context["fault_type"] == "LATENCY"

    e17 = ConfigurationError(field="database_url", detail="Invalid connection string")
    assert e17.context["field"] == "database_url"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_readyz_database_error() -> None:
    """Exercise 503 HTTP exception branch when DB connectivity probe fails."""
    from unittest.mock import AsyncMock

    from fastapi import HTTPException

    from arl.server.routes.health import readyz

    mock_session = AsyncMock()
    mock_session.execute.side_effect = RuntimeError("Simulated connection timeout")

    with pytest.raises(HTTPException) as exc_info:
        await readyz(session=mock_session)
    assert exc_info.value.status_code == 503
    assert "Database unreachable" in exc_info.value.detail


@pytest.mark.unit
def test_project_domain_model_coverage() -> None:
    from arl.core.domain.project import Project

    p = Project(id="proj_01", name="Alpha", owner_id="user_1")
    p2 = p.with_update(name="Beta")
    assert p2.name == "Beta"
    assert p2.version == 1

    with pytest.raises(ValueError, match="Project name must not be blank"):
        Project(id="proj_02", name="   ", owner_id="user_1")
