"""
Reports and evidence of finished runs.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from arl.core.storage.models import EvaluationRunModel
from arl.evidence.disk_store import verify_run
from arl.evidence.reporter import html_report, json_report, markdown_report, sarif_report
from arl.grading_engine.stats import compare_runs
from arl.server.db import DATA_DIR, get_db_session
from arl.server.routes.runs import load_stored

router = APIRouter(prefix="/api/v1/runs", tags=["Evidence & Reports"])


async def _finished(run_id: str, session: AsyncSession) -> dict[str, Any]:
    stored = load_stored(run_id)
    if stored is not None:
        return stored
    run = await session.get(EvaluationRunModel, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Evaluation run '{run_id}' not found")
    raise HTTPException(
        status.HTTP_409_CONFLICT, f"The run is {run.state.lower()}, it has no report yet"
    )


@router.get("/{run_id}/report")
async def get_run_report(
    run_id: str,
    format: str = Query(default="json", pattern="^(json|markdown|md|html|sarif)$"),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    """The report of a finished run."""
    stored = await _finished(run_id, session)
    check = verify_run(run_id, DATA_DIR)
    if format == "html":
        return Response(html_report(stored, check), media_type="text/html")
    if format in ("markdown", "md"):
        return Response(markdown_report(stored, check), media_type="text/markdown")
    content = sarif_report(stored) if format == "sarif" else json_report(stored, check)
    return Response(json.dumps(content, default=str), media_type="application/json")


@router.get("/{run_id}/compare")
async def compare_with_another_run(
    run_id: str,
    before: str = Query(description="The run to compare with"),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Did the agent get better or worse? Compares two finished runs trial by trial."""
    after = await _finished(run_id, session)
    result = compare_runs(await _finished(before, session), after)
    titles = {trial["scenario_id"]: trial["title"] for trial in after["trials"]}
    return {**result, "titles": titles}


@router.get("/{run_id}/evidence")
async def get_run_evidence(
    run_id: str,
    expect: str | None = Query(default=None, description="The seal that was noted after the run"),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Recalculates the evidence chain of a finished run, every time."""
    await _finished(run_id, session)
    check = verify_run(run_id, DATA_DIR, expect)
    return {
        "run_id": run_id,
        "integrity_verified": check.ok,
        "problems": check.problems,
        "seal": check.seal,
        "total_blocks": check.blocks,
        "files": check.files,
    }
