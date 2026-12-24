"""
Scenarios catalog and validation router.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from arl.adapters.reference.support_agent import HABITS
from arl.core.errors import ScenarioValidationError
from arl.runner import find_scenarios
from arl.runner.selftest import TESTED_BY
from arl.scenario_engine.loader import load_scenario_from_string
from arl.scenario_engine.schema import ParsedScenario

router = APIRouter(prefix="/api/v1/scenarios", tags=["Scenarios"])


class ScenarioSummaryResponse(BaseModel):
    id: str
    version: str
    title: str
    category: str
    severity: str
    tags: list[str]
    description: str
    max_turns: int
    max_tool_calls: int
    fault_count: int


class HabitResponse(BaseModel):
    id: str
    does: str
    without: str
    noticed_by: list[str]


class ValidateScenarioRequest(BaseModel):
    yaml_content: str = Field(..., min_length=1)


class ValidationResponse(BaseModel):
    is_valid: bool
    scenario_id: str | None = None
    title: str | None = None
    errors: list[str] = Field(default_factory=list)


def _discover_scenarios() -> list[ParsedScenario]:
    """The scenarios that come with the lab."""
    return [scenario for _, scenario in find_scenarios()]


@router.get("", response_model=list[ScenarioSummaryResponse])
async def list_scenarios(category: str | None = None) -> list[ScenarioSummaryResponse]:
    """List all available canonical test scenarios."""
    all_scenarios = _discover_scenarios()

    if category:
        all_scenarios = [s for s in all_scenarios if s.category == category]

    return [
        ScenarioSummaryResponse(
            id=s.id,
            version=s.version,
            title=s.title,
            category=s.category,
            severity=s.severity,
            tags=s.tags,
            description=s.description,
            max_turns=s.budgets.max_turns,
            max_tool_calls=s.budgets.max_tool_calls,
            fault_count=len(s.fault_plan),
        )
        for s in all_scenarios
    ]


@router.get("/habits")
async def list_habits() -> list[HabitResponse]:
    """What the built-in agent can do without, to see which scenarios notice it."""
    return [
        HabitResponse(
            id=name,
            does=habit.does,
            without=habit.without,
            noticed_by=[sid for sid, habits in TESTED_BY.items() if name in habits],
        )
        for name, habit in HABITS.items()
    ]


@router.get("/{scenario_id}")
async def get_scenario(scenario_id: str) -> dict[str, Any]:
    """Get full scenario definition by ID."""
    all_scenarios = _discover_scenarios()
    matched = next((s for s in all_scenarios if s.id == scenario_id), None)

    if matched is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Scenario '{scenario_id}' not found",
        )

    return matched.model_dump()


@router.post("/validate", response_model=ValidationResponse)
async def validate_scenario(req: ValidateScenarioRequest) -> ValidationResponse:
    """Validate a scenario YAML string against JSON Schema 2020-12 and domain rules."""
    try:
        scenario = load_scenario_from_string(req.yaml_content)
        return ValidationResponse(
            is_valid=True,
            scenario_id=scenario.id,
            title=scenario.title,
            errors=[],
        )
    except ScenarioValidationError as exc:
        return ValidationResponse(
            is_valid=False,
            scenario_id=None,
            title=None,
            errors=exc.context.get("errors") or [str(exc)],
        )
