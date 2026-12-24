"""
Agent Reliability Lab — Machine-Readable Disk Evidence Store.

Persists trial and run execution evidence to deterministic disk structures:
.arl/
  runs/
    <run-id>/
      manifest.json
      events.jsonl
      faults.json
      invariants.json
      summary.json
      failures.json
      trials.json
      evidence.jsonl (the hash chain: one block per line)

The last block of the chain, the seal, holds the SHA-256 of every other file. So changing any file
of a run breaks the chain. That finds mistakes and careless edits. Somebody who may write to the
folder can also write a new chain, so keep the seal somewhere else if a run has to prove something
to others. The command line prints it after every run, and ``verify --expect`` compares it.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from arl.core.domain.failure import FailureRecord
from arl.evidence.collector import GENESIS, EvidenceCollector, chain_hash, payload_hash
from arl.grading_engine.invariants import InvariantResult

CHAIN_FILE = "evidence.jsonl"
SEAL = "run_files"


def _file_hashes(folder: Path) -> dict[str, str]:
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(folder.iterdir())
        if path.is_file() and path.name != CHAIN_FILE
    }


def seal_run(folder: Path, collector: EvidenceCollector) -> str:
    """Write the evidence chain of a run, with a last block that covers its files."""
    run_id = folder.name
    collector.record_evidence(
        trial_id="run",
        run_id=run_id,
        evidence_type=SEAL,
        source_entity_type="Run",
        source_entity_id=run_id,
        description="SHA-256 of every file of the run",
        data=_file_hashes(folder),
    )
    with (folder / CHAIN_FILE).open("w", encoding="utf-8") as chain:
        for block in collector.chain_blocks:
            evidence = collector.evidence_records[block.evidence_id]
            line = {
                "index": block.index,
                "id": block.evidence_id,
                "trial_id": block.trial_id,
                "type": evidence.evidence_type,
                "about": evidence.source_entity_id,
                "description": evidence.description,
                "data": evidence.data,
                "previous": block.prev_chain_hash,
                "hash": block.chain_hash,
            }
            chain.write(json.dumps(line, sort_keys=True, default=str) + "\n")
    return collector.current_hash


@dataclass(frozen=True)
class ChainCheck:
    """What ``verify_run`` found."""

    run_id: str
    blocks: int = 0
    files: int = 0
    seal: str | None = None
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def verify_run(
    run_id: str, base_dir: Path | str = ".arl", expected: str | None = None
) -> ChainCheck:
    """Recalculate the evidence chain of a run and compare it with what is on disk."""
    folder = Path(base_dir) / "runs" / run_id
    if not folder.is_dir():
        raise FileNotFoundError(f"There is no run {run_id!r} in {Path(base_dir) / 'runs'}")
    if not (folder / CHAIN_FILE).is_file():
        return ChainCheck(run_id, problems=["This run has no evidence chain"])

    problems: list[str] = []
    previous, last, count = GENESIS, None, 0
    for number, line in enumerate((folder / CHAIN_FILE).read_text("utf-8").splitlines()):
        count += 1
        try:
            block = json.loads(line)
            last = block
            content = payload_hash(block["data"])
            if block["index"] != number or block["previous"] != previous:
                problems.append(f"Block {number}: a block is missing, or the order was changed")
            elif chain_hash(previous, content, block["id"]) != block["hash"]:
                problems.append(f"Block {number}: the {block['type']} was changed after the run")
            previous = block["hash"]
        except (ValueError, KeyError, TypeError) as exc:
            problems.append(f"Block {number} cannot be read: {type(exc).__name__}")
            break
        if problems:
            break

    files = _file_hashes(folder)
    if last is None or last.get("type") != SEAL:
        problems.append("The end of the chain is missing")
    elif not problems:
        recorded = last["data"]
        for name in sorted(set(recorded) | set(files)):
            if name not in files:
                problems.append(f"{name} is missing")
            elif name not in recorded:
                problems.append(f"{name} was added after the run")
            elif files[name] != recorded[name]:
                problems.append(f"{name} was changed after the run")
    if expected is not None and not problems and previous != expected:
        problems.append("The chain is complete, but it is not the one you expected")
    return ChainCheck(run_id, count, len(files), previous if last else None, problems)


def persist_run_to_disk(
    run_id: str,
    manifest: dict[str, Any],
    events: list[dict[str, Any]],
    faults: list[dict[str, Any]],
    invariants: list[InvariantResult],
    summary: dict[str, Any],
    failures: list[FailureRecord] | None = None,
    trials: list[dict[str, Any]] | None = None,
    base_dir: Path | str = ".arl",
) -> Path:
    """Persist structured run artifacts to .arl/runs/<run-id>/."""
    root = Path(base_dir) / "runs" / run_id
    root.mkdir(parents=True, exist_ok=True)

    # 1. manifest.json
    with (root / "manifest.json").open("w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, default=str)

    # 2. events.jsonl
    with (root / "events.jsonl").open("w", encoding="utf-8") as f:
        for ev in events:
            f.write(json.dumps(ev, default=str) + "\n")

    # 3. faults.json
    with (root / "faults.json").open("w", encoding="utf-8") as f:
        json.dump(faults, f, indent=2, default=str)

    # 4. invariants.json
    with (root / "invariants.json").open("w", encoding="utf-8") as f:
        json.dump([inv.model_dump() for inv in invariants], f, indent=2, default=str)

    # 5. summary.json
    with (root / "summary.json").open("w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, default=str)

    # 6. failures.json (if any)
    if failures:
        with (root / "failures.json").open("w", encoding="utf-8") as f:
            json.dump([fail.model_dump() for fail in failures], f, indent=2, default=str)

    # 7. trials.json (if any)
    if trials:
        with (root / "trials.json").open("w", encoding="utf-8") as f:
            json.dump(trials, f, indent=2, default=str)

    return root


def load_run_from_disk(
    run_id: str,
    base_dir: Path | str = ".arl",
) -> dict[str, Any]:
    """Load all persisted artifacts for a run from disk."""
    root = Path(base_dir) / "runs" / run_id
    if not root.exists():
        raise FileNotFoundError(f"Run directory not found: {root}")

    # Load manifest
    manifest: dict[str, Any] = {}
    if (root / "manifest.json").exists():
        with (root / "manifest.json").open("r", encoding="utf-8") as f:
            manifest = json.load(f)

    # Load events
    events: list[dict[str, Any]] = []
    if (root / "events.jsonl").exists():
        with (root / "events.jsonl").open("r", encoding="utf-8") as f:
            events.extend([json.loads(line) for line in f if line.strip()])

    # Load faults
    faults: list[dict[str, Any]] = []
    if (root / "faults.json").exists():
        with (root / "faults.json").open("r", encoding="utf-8") as f:
            faults = json.load(f)

    # Load invariants
    invariants: list[dict[str, Any]] = []
    if (root / "invariants.json").exists():
        with (root / "invariants.json").open("r", encoding="utf-8") as f:
            invariants = json.load(f)

    # Load summary
    summary: dict[str, Any] = {}
    if (root / "summary.json").exists():
        with (root / "summary.json").open("r", encoding="utf-8") as f:
            summary = json.load(f)

    # Load failures
    failures: list[dict[str, Any]] = []
    if (root / "failures.json").exists():
        with (root / "failures.json").open("r", encoding="utf-8") as f:
            failures = json.load(f)

    # Load trials
    trials: list[dict[str, Any]] = []
    if (root / "trials.json").exists():
        with (root / "trials.json").open("r", encoding="utf-8") as f:
            trials = json.load(f)

    return {
        "run_id": run_id,
        "manifest": manifest,
        "events": events,
        "faults": faults,
        "invariants": invariants,
        "summary": summary,
        "failures": failures,
        "trials": trials,
        "directory": str(root),
    }


def list_runs_on_disk(base_dir: Path | str = ".arl") -> list[str]:
    """List all available run IDs on disk sorted by modification time (latest first)."""
    runs_dir = Path(base_dir) / "runs"
    if not runs_dir.exists():
        return []
    run_paths = [p for p in runs_dir.iterdir() if p.is_dir()]
    run_paths.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return [p.name for p in run_paths]
