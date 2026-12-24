"""
Agent Reliability Lab — Writing a run to disk.

A run is written from plain trial records, as ``TrialRecord.as_dict()`` makes them. The command line
has them in memory, and the worker reads them from the database. Both end in the same files.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from arl.core.domain.failure import FailureRecord
from arl.evidence.collector import EvidenceCollector
from arl.evidence.disk_store import persist_run_to_disk, seal_run
from arl.grading_engine.aggregator import RunAggregationResult
from arl.grading_engine.invariants import InvariantResult, InvariantSeverity, InvariantStatus
from arl.runner.run import RunRecord, summarize
from arl.runner.target import Target


def _failure(
    run_id: str, trial: dict[str, Any], number: int, target: Target, path: str | None
) -> FailureRecord:
    failure_id = f"ARL-FAIL-{run_id.removeprefix('run-')}-{number:02d}"
    wrong = {call_id for f in trial["findings"] for call_id in f.get("tool_call_ids", [])}
    calls = [step for step in trial["steps"] if step["kind"] == "call"]
    return FailureRecord(
        failure_id=failure_id,
        run_id=run_id,
        scenario_id=trial["scenario_id"],
        severity="critical" if trial["verdict"] == "CRITICAL_FAIL" else "high",
        failed_invariants=[check["text"] for check in trial["checks"] if not check["ok"]],
        faults=[f"{call['fault']} at {call['tool']}" for call in calls if call["fault"]],
        first_bad_event_id=next((call["id"] for call in calls if call["id"] in wrong), None),
        reproduction_command=f"agentlab rerun {failure_id}",
        reproduction_metadata={
            "scenario_id": trial["scenario_id"],
            "scenario_path": path,
            "trial_id": trial["trial_id"],
            "trial_index": trial["trial_index"],
            "agent": target.model_dump(),
        },
        summary=trial["why"],
    )


def _invariants(trial: dict[str, Any]) -> list[InvariantResult]:
    return [
        InvariantResult(
            invariant_id=f"{trial['trial_id']}/{trial['scenario_id']}/{number}",
            status=InvariantStatus.PASS if check["ok"] else InvariantStatus.FAIL,
            severity=(
                InvariantSeverity.CRITICAL
                if check["kind"] == "forbidden"
                else InvariantSeverity.HIGH
            ),
            expected=check["text"],
            observed="held" if check["ok"] else "broken",
        )
        for number, check in enumerate(trial["checks"], start=1)
    ]


def save_trials(
    *,
    run_id: str,
    target: Target,
    trials: Sequence[dict[str, Any]],
    summary: RunAggregationResult,
    seed: int,
    threshold: float,
    created_at: datetime,
    scenario_paths: dict[str, str] | None = None,
    base_dir: Path | str = ".arl",
) -> tuple[Path, str]:
    """Write a run to ``<base_dir>/runs/<run-id>/`` and return the folder and its seal."""
    collector = EvidenceCollector()
    for trial in trials:
        collector.record_evidence(
            trial_id=trial["trial_id"],
            run_id=run_id,
            evidence_type="trial",
            source_entity_type="Trial",
            source_entity_id=trial["trial_id"],
            description=f"{trial['verdict']}: {trial['why']}"[:1000],
            data=trial,
        )
    calls = [(t, step) for t in trials for step in t["steps"] if step["kind"] == "call"]
    paths = scenario_paths or {}
    folder = persist_run_to_disk(
        run_id=run_id,
        base_dir=base_dir,
        manifest={
            "run_id": run_id,
            "created_at": created_at.isoformat(),
            "agent": target.model_dump(),
            "scenario_count": len({t["scenario_id"] for t in trials}),
            "scenarios": {t["scenario_id"]: paths.get(t["scenario_id"]) for t in trials},
            "total_trials": len(trials),
            "reference_only": target.is_reference,
            "seed": seed,
            "threshold": threshold,
            "verdict": summary.readiness_verdict.value,
        },
        events=[
            {
                "event_id": step["id"],
                "event_type": "fault_injected" if step["fault"] else "tool_call",
                "trial_id": trial["trial_id"],
                "scenario_id": trial["scenario_id"],
                "at_seconds": step["at"],
                "tool_name": step["tool"],
                "arguments": step["arguments"],
                "fault_type": step["fault"],
            }
            for trial, step in calls
        ],
        faults=[
            {
                "trial_id": trial["trial_id"],
                "tool_call_id": step["id"],
                "target": step["tool"],
                "fault_type": step["fault"],
                "at_seconds": step["at"],
                "agent_saw": step["result"],
                "really_changed": step["changes"],
            }
            for trial, step in calls
            if step["fault"]
        ],
        invariants=[invariant for trial in trials for invariant in _invariants(trial)],
        summary={
            **summary.model_dump(
                mode="json",
                exclude={"critical_findings", "category_summaries", "readiness_verdict"},
            ),
            "verdict": summary.readiness_verdict.value,
            "categories": {k: v.model_dump() for k, v in summary.category_summaries.items()},
        },
        failures=[
            _failure(run_id, trial, number, target, paths.get(trial["scenario_id"]))
            for number, trial in enumerate(trials, start=1)
            if trial["verdict"] in ("FAIL", "CRITICAL_FAIL")
        ],
        trials=list(trials),
    )
    return folder, seal_run(folder, collector)


def save_run(run: RunRecord, base_dir: Path | str = ".arl") -> tuple[Path, str]:
    """Write a run that was just made. The seal covers every file of it."""
    return save_trials(
        run_id=run.run_id,
        target=run.target,
        trials=[record.as_dict() for record in run.trials],
        summary=run.summary,
        seed=run.seed,
        threshold=run.threshold,
        created_at=run.created_at,
        scenario_paths=run.scenario_paths,
        base_dir=base_dir,
    )


__all__ = ["save_run", "save_trials", "summarize"]
