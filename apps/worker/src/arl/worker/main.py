"""
Agent Reliability Lab — Worker Service Entrypoint.

Continuously runs the execution worker loop:
1. Takes the next trial, with a lease that expires if the worker dies.
2. Runs and grades it with ``arl.runner``, the same code that the command line uses.
3. Stores what happened, and gives the lease back.
4. After the last trial of a run, writes the sealed record of the run to disk.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from arl.adapters.reference.support_agent import HABITS
from arl.core.domain.trial import Trial, TrialVerdict
from arl.core.storage.models import (
    AgentDefinitionModel,
    AgentVersionModel,
    EvaluationRunModel,
    FaultEventModel,
    GraderResultModel,
    ScenarioVersionModel,
    ToolCallModel,
    ToolResultModel,
    TrialModel,
    WorldStateSnapshotModel,
)
from arl.runner import Target, TrialRecord, record_trial, save_trials, summarize
from arl.runner.target import refuse_foreign_model_api
from arl.scenario_engine.loader import load_scenario_from_string
from arl.worker.lease import LeaseManager

logger = logging.getLogger("arl.worker")

# A trial record is kept as a snapshot with this phase until its run is written to disk
RECORD = "trial_record"
THRESHOLD = 0.80
DONE = ("COMPLETED", "FAILED", "CANCELLED")


def target_of(agent: AgentDefinitionModel, version: AgentVersionModel) -> Target:
    """The agent of a stored version. Python functions are left out on purpose: whoever may use the
    API must not be able to run code on the worker."""
    framework = agent.framework.lower()
    settings: dict[str, Any] = {**(version.metadata_ or {}), **(version.model_config_data or {})}
    if framework == "http" and version.endpoint_url:
        if not version.endpoint_url.startswith(("http://", "https://")):
            raise ValueError("The address of the agent must start with http:// or https://")
        return Target(agent=version.endpoint_url)
    if framework == "openai" and settings.get("model"):
        refuse_foreign_model_api(version.endpoint_url)
        return Target(agent=f"openai:{settings['model']}", base_url=version.endpoint_url)
    if framework in ("reference", "mock"):
        habits = [h for h in settings.get("without", []) if h in HABITS]
        return Target(agent=f"careless:{','.join(habits)}" if habits else "careful")
    raise ValueError(f"The agent version {version.id} has no usable settings for {framework!r}")


class ExecutionWorker:
    """Distributed execution worker managing trial lifecycles."""

    def __init__(self, database_url: str, worker_id: str | None = None) -> None:
        self.worker_id = worker_id or f"worker-{uuid.uuid4().hex[:8]}"
        self.database_url = database_url
        self.engine = create_async_engine(self.database_url, pool_pre_ping=True)
        self.session_factory = async_sessionmaker(self.engine, expire_on_commit=False)
        self.lease_manager = LeaseManager(worker_id=self.worker_id)
        self.is_running = True

    def stop(self) -> None:
        """Request graceful shutdown."""
        logger.info("Worker %s received stop signal.", self.worker_id)
        self.is_running = False

    async def run_loop(self, poll_interval_seconds: float = 1.0) -> None:
        """Main worker loop."""
        logger.info("Worker %s started processing trials.", self.worker_id)

        while self.is_running:
            try:
                async with self.session_factory() as session:
                    # Periodically reclaim any orphaned expired leases
                    await self.lease_manager.reclaim_expired_leases(session)

                    # Acquire next available trial
                    trial_model = await self.lease_manager.acquire_trial_lease(session)
                    if trial_model is not None:
                        await self._process_trial(session, trial_model.id)
                    else:
                        await asyncio.sleep(poll_interval_seconds)
            except Exception:
                logger.exception("Error in worker execution loop")
                await asyncio.sleep(poll_interval_seconds)

        await self.engine.dispose()
        logger.info("Worker %s stopped cleanly.", self.worker_id)

    async def _process_trial(self, session: AsyncSession, trial_id: str) -> None:
        """Run, grade and store one trial."""
        row = await session.get(TrialModel, trial_id)
        if row is None:
            return
        run_id = row.run_id
        record: TrialRecord | None = None
        heartbeat = asyncio.create_task(self._heartbeat_loop(trial_id))
        try:
            record = await self._run_trial(session, row)
        except Exception:
            # A broken trial must not take the worker down, and must not stay open forever
            logger.exception("Trial %s could not be run", trial_id)
        finally:
            heartbeat.cancel()

        if record is None:
            await self.lease_manager.release_lease(session, trial_id, new_state="FAILED")
        else:
            self._store(session, record)
            graded = record.verdict in (
                TrialVerdict.PASS,
                TrialVerdict.FAIL,
                TrialVerdict.CRITICAL_FAIL,
            )
            await session.execute(
                update(TrialModel)
                .where(TrialModel.id == trial_id)
                .values(
                    turns_count=len(record.result.turns),
                    tool_calls_count=len(record.result.tool_calls),
                )
            )
            await self.lease_manager.release_lease(
                session=session,
                trial_id=trial_id,
                new_state="COMPLETED" if graded else "FAILED",
                passed=record.verdict == TrialVerdict.PASS if graded else None,
                score=record.score if graded else None,
                duration_seconds=record.result.duration_seconds,
                total_tokens=record.result.total_tokens,
                total_cost_usd=record.result.total_cost_usd,
            )
        await self._finish_run(session, run_id)

    async def _run_trial(self, session: AsyncSession, row: TrialModel) -> TrialRecord:
        scenario = await session.get(ScenarioVersionModel, row.scenario_version_id)
        version = await session.get(AgentVersionModel, row.agent_version_id)
        agent = (
            await session.get(AgentDefinitionModel, version.agent_definition_id)
            if version
            else None
        )
        if scenario is None or version is None or agent is None:
            raise ValueError("The scenario or the agent of this trial does not exist")
        target = target_of(agent, version)
        trial = Trial(
            id=row.id,
            run_id=row.run_id,
            trial_index=row.trial_index,
            idempotency_key=row.id,
            fault_seed=row.trial_seed,
            worker_id=self.worker_id,
            is_reference_only=target.is_reference,
        )
        return await record_trial(
            trial, load_scenario_from_string(scenario.source_yaml), target.factory()()
        )

    @staticmethod
    def _store(session: AsyncSession, record: TrialRecord) -> None:
        trial_id, result = record.trial.id, record.result
        for call in result.tool_calls:
            session.add(
                ToolCallModel(
                    id=call.id,
                    trial_id=trial_id,
                    tool_name=call.tool_name,
                    arguments=call.call_arguments,
                    idempotency_key=call.idempotency_key,
                    turn_index=call.turn_index,
                    call_index_in_turn=call.sequence_index,
                    duration_ms=int((call.returned_at_seconds - call.at_seconds) * 1000),
                    is_fault_injected=call.fault_injected,
                )
            )
        for outcome in result.tool_results:
            session.add(
                ToolResultModel(
                    id=outcome.id,
                    tool_call_id=outcome.tool_call_id,
                    content=outcome.content,
                    is_error=outcome.is_error,
                    error_type=outcome.error_code,
                )
            )
        for fault in result.fault_events:
            session.add(
                FaultEventModel(
                    id=fault.id,
                    trial_id=trial_id,
                    tool_call_id=fault.tool_call_id,
                    fault_type=fault.fault_type.value,
                    target_tool=fault.target_tool,
                    trigger_invocation=fault.trigger_invocation,
                    behaviour_data=fault.behaviour.model_dump(mode="json"),
                    fault_seed=fault.fault_seed,
                )
            )
        for grader in record.grader_results:
            session.add(
                GraderResultModel(
                    id=grader.id,
                    trial_id=trial_id,
                    grader_version_id=grader.grader_version_id,
                    category=grader.category.value,
                    grader_type=grader.grader_type.value,
                    passed=grader.passed,
                    score=grader.score,
                    severity=grader.severity.value if grader.severity else None,
                    is_critical_failure=grader.is_critical_failure,
                    summary=grader.summary,
                    findings=grader.findings,
                    evidence_ids=grader.evidence_ids,
                )
            )
        states = {
            "pre_trial": result.pre_snapshot.state if result.pre_snapshot else {},
            "post_trial": result.post_snapshot.state if result.post_snapshot else {},
            RECORD: record.as_dict(),
        }
        for phase, state in states.items():
            session.add(
                WorldStateSnapshotModel(
                    id=f"snap-{uuid.uuid4().hex[:16]}",
                    trial_id=trial_id,
                    phase=phase,
                    state_payload=state,
                )
            )

    async def _finish_run(self, session: AsyncSession, run_id: str) -> None:
        """Update the counts, and close the run after its last trial."""
        session.expire_all()
        run = await session.get(EvaluationRunModel, run_id)
        if run is None or run.state in DONE:
            return
        trials = (
            (
                await session.execute(
                    select(TrialModel)
                    .where(TrialModel.run_id == run_id)
                    .order_by(TrialModel.trial_index)
                )
            )
            .scalars()
            .all()
        )
        run.trial_count_completed = sum(t.passed is not None for t in trials)
        run.trial_count_passed = sum(t.passed is True for t in trials)
        run.trial_count_failed = sum(t.passed is False for t in trials)
        run.state = "RUNNING"
        run.started_at = run.started_at or datetime.now(UTC)
        await session.commit()
        if not trials or any(t.state not in DONE for t in trials):
            return

        # Two workers can finish the last two trials at the same time. Only one may close the run.
        claimed = await session.execute(
            update(EvaluationRunModel)
            .where(EvaluationRunModel.id == run_id, EvaluationRunModel.state == "RUNNING")
            .values(state="GRADING")
        )
        await session.commit()
        if getattr(claimed, "rowcount", 0) != 1:
            return
        state, verdict = "FAILED", None
        try:
            verdict = await self._write_record(session, run, trials[0].agent_version_id)
            state = "COMPLETED" if verdict is not None else "FAILED"
        except Exception:
            logger.exception("The record of run %s could not be written", run_id)
        await session.execute(
            update(EvaluationRunModel)
            .where(EvaluationRunModel.id == run_id)
            .values(state=state, verdict=verdict, completed_at=func.now())
        )
        await session.commit()

    async def _write_record(
        self, session: AsyncSession, run: EvaluationRunModel, agent_version_id: str
    ) -> str | None:
        rows = await session.execute(
            select(WorldStateSnapshotModel.state_payload)
            .join(TrialModel, TrialModel.id == WorldStateSnapshotModel.trial_id)
            .where(TrialModel.run_id == run.id, WorldStateSnapshotModel.phase == RECORD)
            .order_by(TrialModel.trial_index)
        )
        records = list(rows.scalars())
        version = await session.get(AgentVersionModel, agent_version_id)
        agent = (
            await session.get(AgentDefinitionModel, version.agent_definition_id)
            if version
            else None
        )
        if len(records) != run.trial_count_total or version is None or agent is None:
            logger.error("Run %s has %d of %d trials", run.id, len(records), run.trial_count_total)
            return None
        target = target_of(agent, version)
        summary = summarize(run.id, records, THRESHOLD, is_reference=target.is_reference)
        save_trials(
            run_id=run.id,
            target=target,
            trials=records,
            summary=summary,
            seed=run.run_seed,
            threshold=THRESHOLD,
            created_at=run.created_at
            if run.created_at.tzinfo
            else run.created_at.replace(tzinfo=UTC),
            base_dir=Path(os.getenv("ARL_DATA_DIR", ".arl")),
        )
        return summary.readiness_verdict.value

    async def _heartbeat_loop(self, trial_id: str, interval_seconds: float = 10.0) -> None:
        """Renew lease periodically."""
        try:
            while self.is_running:
                await asyncio.sleep(interval_seconds)
                async with self.session_factory() as session:
                    await self.lease_manager.renew_lease(session, trial_id)
        except asyncio.CancelledError:
            pass


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        raise SystemExit("Set DATABASE_URL to the database of the server")
    worker = ExecutionWorker(database_url=db_url)

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, worker.stop)

    await worker.run_loop()


def run() -> None:
    """Entry point for arl-worker."""
    asyncio.run(main())


if __name__ == "__main__":
    run()
