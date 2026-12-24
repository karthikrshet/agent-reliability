"""
Evaluation runs and trials.

A run has two homes. While it is worked on, it is in the database. When it is finished, the worker
writes it to disk, sealed, in the same format as the command line does. So runs of both show up
here, and a finished run is always read from its evidence.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from arl.core.state_machine import EvaluationRunState
from arl.core.storage.models import (
    AgentDefinitionModel,
    AgentVersionModel,
    EvaluationRunModel,
    ProjectModel,
    ScenarioModel,
    ScenarioVersionModel,
    TrialModel,
)
from arl.evidence.disk_store import list_runs_on_disk, load_run_from_disk
from arl.runner import Target, find_scenarios
from arl.scenario_engine.schema import ParsedScenario
from arl.server.auth import AuthPrincipal, Role, require_role
from arl.server.db import DATA_DIR, async_session_factory, get_db_session
from arl.worker.main import target_of

router = APIRouter(prefix="/api/v1", tags=["Runs & Trials"])

FINISHED = {"COMPLETED", "FAILED", "CANCELLED", "TIMED_OUT"}


class CreateRunRequest(BaseModel):
    project_id: str
    agent_version_id: str
    scenario_ids: list[str] = Field(default_factory=list, description="Empty: all scenarios")
    trials_per_scenario: int = Field(default=1, ge=1, le=50)
    seed: int = Field(default=42)


class RunSummaryResponse(BaseModel):
    id: str
    project_id: str
    state: str
    agent: str | None = None
    reference_only: bool = False
    total_trials: int
    completed_trials: int
    passed_trials: int
    failed_trials: int
    critical_failures: int = 0
    ungraded_trials: int = 0
    pass_rate: float | None = None
    pass_rate_ci_lower: float | None = None
    pass_rate_ci_upper: float | None = None
    readiness_verdict: str | None = None
    verdict_reason: str | None = None
    created_at: datetime
    completed_at: datetime | None = None


def load_stored(run_id: str) -> dict[str, Any] | None:
    """A finished run from disk, None if there is none, or status 500 if it cannot be read."""
    if not run_id.replace("-", "").replace("_", "").isalnum():
        return None  # not a name that a run can have, and no path either
    try:
        return load_run_from_disk(run_id, DATA_DIR)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as err:
        # Damaged evidence is a problem of the server. A 404 would hide it.
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            f"Stored evidence for run '{run_id}' is unreadable: {type(err).__name__}",
        ) from err


def _from_disk(stored: dict[str, Any], project_id: str = "cli-runs") -> RunSummaryResponse:
    manifest, summary = stored["manifest"], stored["summary"]
    created = manifest.get("created_at")
    return RunSummaryResponse(
        id=stored["run_id"],
        project_id=project_id,
        state="COMPLETED",
        agent=(manifest.get("agent") or {}).get("agent"),
        reference_only=manifest.get("reference_only", False),
        total_trials=manifest.get("total_trials", len(stored["trials"])),
        completed_trials=summary.get("completed_trials", 0),
        passed_trials=summary.get("passed_trials", 0),
        failed_trials=summary.get("failed_trials", 0),
        critical_failures=summary.get("critical_failures", 0),
        ungraded_trials=summary.get("ungraded_trials", 0),
        pass_rate=summary.get("pass_rate"),
        pass_rate_ci_lower=summary.get("pass_rate_ci_lower"),
        pass_rate_ci_upper=summary.get("pass_rate_ci_upper"),
        readiness_verdict=summary.get("verdict"),
        verdict_reason=summary.get("verdict_reason"),
        created_at=datetime.fromisoformat(created) if created else datetime.fromtimestamp(0, UTC),
    )


async def _targets(session: AsyncSession, run_ids: list[str]) -> dict[str, Target]:
    """Which agent each run tests."""
    rows = await session.execute(
        select(TrialModel.run_id, AgentDefinitionModel, AgentVersionModel)
        .join(AgentVersionModel, AgentVersionModel.id == TrialModel.agent_version_id)
        .join(
            AgentDefinitionModel, AgentDefinitionModel.id == AgentVersionModel.agent_definition_id
        )
        .where(TrialModel.run_id.in_(run_ids), TrialModel.trial_index == 0)
    )
    return {run_id: target_of(agent, version) for run_id, agent, version in rows}


def _from_database(run: EvaluationRunModel, target: Target | None) -> RunSummaryResponse:
    done = run.trial_count_completed
    created = run.created_at if run.created_at.tzinfo else run.created_at.replace(tzinfo=UTC)
    return RunSummaryResponse(
        id=run.id,
        project_id=run.project_id,
        state=run.state,
        agent=target.agent if target else None,
        reference_only=target.is_reference if target else False,
        total_trials=run.trial_count_total,
        completed_trials=done,
        passed_trials=run.trial_count_passed,
        failed_trials=run.trial_count_failed,
        pass_rate=run.trial_count_passed / done if done else None,
        readiness_verdict=run.verdict,
        created_at=created,
        completed_at=run.completed_at,
    )


async def _scenario_version(
    session: AsyncSession, project_id: str, scenario: ParsedScenario, source: str
) -> str:
    """The stored version of a scenario. A changed file becomes a new version."""
    digest = hashlib.sha256(source.encode()).hexdigest()
    # Every project has its own copy, so deleting one does not break the runs of another
    row_id = f"{project_id}:{scenario.id}"
    found = await session.execute(
        select(ScenarioVersionModel.id).where(
            ScenarioVersionModel.scenario_id == row_id,
            ScenarioVersionModel.source_hash == digest,
        )
    )
    existing = found.scalars().first()
    if existing is not None:
        return existing
    if await session.get(ScenarioModel, row_id) is None:
        session.add(
            ScenarioModel(
                id=row_id,
                project_id=project_id,
                name=scenario.title,
                category=scenario.category,
                description=scenario.description,
            )
        )
    version_id = f"sv-{uuid.uuid4().hex[:12]}"
    session.add(
        ScenarioVersionModel(
            id=version_id,
            scenario_id=row_id,
            version_tag=f"{scenario.version}+{digest[:8]}",
            schema_version=scenario.schema_version,
            environment_name=scenario.environment.name,
            environment_version=scenario.environment.version,
            seed=scenario.environment.seed,
            source_yaml=source,
            source_hash=digest,
            severity=scenario.severity,
            tags=scenario.tags,
        )
    )
    await session.flush()
    return version_id


@router.post("/runs", response_model=RunSummaryResponse, status_code=status.HTTP_201_CREATED)
async def create_evaluation_run(
    req: CreateRunRequest,
    session: AsyncSession = Depends(get_db_session),
    principal: AuthPrincipal = Depends(require_role(Role.OPERATOR)),
) -> RunSummaryResponse:
    """Start a run. A worker picks up its trials."""
    if await session.get(ProjectModel, req.project_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Project '{req.project_id}' not found")
    version = await session.get(AgentVersionModel, req.agent_version_id)
    agent = (
        await session.get(AgentDefinitionModel, version.agent_definition_id) if version else None
    )
    if version is None or agent is None or agent.project_id != req.project_id:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"Agent version '{req.agent_version_id}' not found"
        )

    known = {scenario.id: (path, scenario) for path, scenario in find_scenarios()}
    wanted = list(dict.fromkeys(req.scenario_ids)) or list(known)
    unknown = [name for name in wanted if name not in known]
    if unknown:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"Unknown scenarios: {', '.join(unknown)}"
        )

    versions = [
        await _scenario_version(
            session, req.project_id, known[name][1], known[name][0].read_text("utf-8")
        )
        for name in wanted
    ]
    run = EvaluationRunModel(
        id=f"run-{uuid.uuid4().hex[:12]}",
        project_id=req.project_id,
        state=EvaluationRunState.QUEUED.value,
        run_seed=req.seed,
        trial_count_total=len(versions) * req.trials_per_scenario,
        created_by=principal.user_id,
        created_at=datetime.now(UTC),
    )
    session.add(run)
    await session.flush()
    for index in range(run.trial_count_total):
        session.add(
            TrialModel(
                id=f"tr-{uuid.uuid4().hex[:12]}",
                run_id=run.id,
                agent_version_id=req.agent_version_id,
                scenario_version_id=versions[index // req.trials_per_scenario],
                trial_index=index,
                trial_seed=req.seed + index,
                state="PENDING",
            )
        )
    await session.commit()
    return _from_database(run, target_of(agent, version))


@router.get("/runs", response_model=list[RunSummaryResponse])
async def list_runs(
    project_id: str | None = None, session: AsyncSession = Depends(get_db_session)
) -> list[RunSummaryResponse]:
    """All runs, the newest first."""
    query = select(EvaluationRunModel)
    if project_id:
        query = query.where(EvaluationRunModel.project_id == project_id)
    in_database = {run.id: run for run in (await session.execute(query)).scalars()}
    runs = []
    for run_id in list_runs_on_disk(DATA_DIR):
        run = in_database.pop(run_id, None)
        if run is None and project_id not in (None, "cli-runs"):
            continue
        try:
            stored = load_run_from_disk(run_id, DATA_DIR)
        except (OSError, ValueError):
            continue  # one damaged run must not hide the others, its own page says what is wrong
        runs.append(_from_disk(stored, run.project_id if run else "cli-runs"))
    targets = await _targets(session, list(in_database))
    runs += [_from_database(run, targets.get(run.id)) for run in in_database.values()]
    return sorted(runs, key=lambda run: run.created_at, reverse=True)


async def _summary(run_id: str, session: AsyncSession) -> RunSummaryResponse:
    run = await session.get(EvaluationRunModel, run_id)
    stored = load_stored(run_id)
    if stored is not None:
        return _from_disk(stored, run.project_id if run else "cli-runs")
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Evaluation run '{run_id}' not found")
    return _from_database(run, (await _targets(session, [run_id])).get(run_id))


@router.get("/runs/{run_id}", response_model=RunSummaryResponse)
async def get_run(
    run_id: str, session: AsyncSession = Depends(get_db_session)
) -> RunSummaryResponse:
    """One run."""
    return await _summary(run_id, session)


@router.post("/runs/{run_id}/cancel", response_model=RunSummaryResponse)
async def cancel_run(
    run_id: str,
    session: AsyncSession = Depends(get_db_session),
    _principal: AuthPrincipal = Depends(require_role(Role.ADMIN)),
) -> RunSummaryResponse:
    """Stop a run. Trials that did not start yet never will."""
    run = await session.get(EvaluationRunModel, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Evaluation run '{run_id}' not found")
    if run.state in FINISHED:
        raise HTTPException(status.HTTP_409_CONFLICT, f"The run is already {run.state.lower()}")
    run.state = EvaluationRunState.CANCELLED.value
    run.completed_at = datetime.now(UTC)
    await session.execute(
        update(TrialModel)
        .where(TrialModel.run_id == run_id, TrialModel.state == "PENDING")
        .values(state="CANCELLED")
    )
    await session.commit()
    return _from_database(run, (await _targets(session, [run_id])).get(run_id))


@router.get("/runs/{run_id}/trials")
async def list_run_trials(
    run_id: str, session: AsyncSession = Depends(get_db_session)
) -> list[dict[str, Any]]:
    """The trials of a run. Finished ones have every step, with what really happened."""
    await _summary(run_id, session)  # 404 if there is no such run
    stored = load_stored(run_id)
    if stored is not None:
        return list(stored["trials"])
    query = (
        select(TrialModel, ScenarioModel)
        .join(ScenarioVersionModel, ScenarioVersionModel.id == TrialModel.scenario_version_id)
        .join(ScenarioModel, ScenarioModel.id == ScenarioVersionModel.scenario_id)
        .where(TrialModel.run_id == run_id)
        .order_by(TrialModel.trial_index)
    )
    return [
        {
            "trial_id": trial.id,
            "scenario_id": scenario.id.rpartition(":")[2],
            "title": scenario.name,
            "category": scenario.category,
            "state": trial.state,
            "verdict": None if trial.passed is None else ("PASS" if trial.passed else "FAIL"),
        }
        for trial, scenario in (await session.execute(query)).all()
    ]


@router.get("/runs/{run_id}/stream")
async def stream_run_events(
    run_id: str, session: AsyncSession = Depends(get_db_session)
) -> StreamingResponse:
    """Follow a run live, as server-sent events."""
    await _summary(run_id, session)

    def event(name: str, **data: Any) -> str:
        return f"data: {json.dumps({'event': name, 'run_id': run_id, **data})}\n\n"

    async def follow() -> AsyncGenerator[str, None]:
        seen: set[str] = set()
        started = False
        while True:
            # A new session each time, otherwise it would keep seeing the first answer
            async with async_session_factory() as fresh:
                run = await _summary(run_id, fresh)
                trials = await list_run_trials(run_id, fresh)
            if not started:
                started = True
                yield event("run_started", total_trials=run.total_trials, state=run.state)
            for trial in trials:
                if trial.get("verdict") and trial["trial_id"] not in seen:
                    seen.add(trial["trial_id"])
                    yield event(
                        "trial_completed",
                        trial_id=trial["trial_id"],
                        scenario_id=trial["scenario_id"],
                        verdict=trial["verdict"],
                    )
            if run.state in FINISHED:
                yield event(
                    "run_completed",
                    state=run.state,
                    pass_rate=run.pass_rate,
                    verdict=run.readiness_verdict,
                )
                return
            await asyncio.sleep(0.5)

    return StreamingResponse(
        follow(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
