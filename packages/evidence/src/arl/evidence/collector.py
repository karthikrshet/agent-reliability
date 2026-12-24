"""
Agent Reliability Lab — Immutable Cryptographic Evidence Collector.

Keeps evidence items in a chain: the hash of every block depends on the block before it, so
nothing can be changed, removed or reordered without breaking the chain.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from arl.core.domain.grading import Evidence

GENESIS_SALT = "arl-evidence-genesis-v1"
GENESIS = hashlib.sha256(GENESIS_SALT.encode("utf-8")).hexdigest()


def payload_hash(data: Any) -> str:
    """SHA-256 of the data as canonical JSON."""
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def chain_hash(previous: str, payload: str, evidence_id: str) -> str:
    """The hash of a block: it depends on the block before, on the data and on its id."""
    return hashlib.sha256(f"{previous}{payload}{evidence_id}".encode()).hexdigest()


class EvidenceLedgerBlock(BaseModel):
    """A single link in the cryptographic evidence hash chain."""

    index: int
    evidence_id: str
    trial_id: str
    run_id: str
    payload_sha256: str
    prev_chain_hash: str
    chain_hash: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class EvidenceCollector:
    """Collects, indexes, and cryptographically chains evidence across trials and runs."""

    def __init__(self, genesis_salt: str = GENESIS_SALT) -> None:
        self.evidence_records: dict[str, Evidence] = {}
        self.chain_blocks: list[EvidenceLedgerBlock] = []
        self._current_chain_hash: str = hashlib.sha256(genesis_salt.encode("utf-8")).hexdigest()

    @property
    def current_hash(self) -> str:
        """The latest SHA-256 hash of the evidence ledger chain."""
        return self._current_chain_hash

    @current_hash.setter
    def current_hash(self, value: str) -> None:
        self._current_chain_hash = value

    def record_evidence(
        self,
        trial_id: str,
        run_id: str,
        evidence_type: str,
        source_entity_type: str,
        source_entity_id: str,
        description: str,
        data: dict[str, Any],
        grader_result_id: str | None = None,
    ) -> Evidence:
        """Create an evidence record and append it to the cryptographic ledger chain."""
        ev_id = f"ev-{uuid.uuid4().hex[:12]}"
        evidence = Evidence(
            id=ev_id,
            trial_id=trial_id,
            run_id=run_id,
            grader_result_id=grader_result_id,
            evidence_type=evidence_type,
            source_entity_type=source_entity_type,
            source_entity_id=source_entity_id,
            description=description,
            data=data,
            created_at=datetime.now(UTC),
        )

        self.evidence_records[ev_id] = evidence

        payload_sha = payload_hash(data)
        new_chain_hash = chain_hash(self._current_chain_hash, payload_sha, ev_id)

        block = EvidenceLedgerBlock(
            index=len(self.chain_blocks),
            evidence_id=ev_id,
            trial_id=trial_id,
            run_id=run_id,
            payload_sha256=payload_sha,
            prev_chain_hash=self._current_chain_hash,
            chain_hash=new_chain_hash,
            timestamp=evidence.created_at,
        )

        self.chain_blocks.append(block)
        self._current_chain_hash = new_chain_hash

        return evidence

    def get_evidence(self, evidence_id: str) -> Evidence | None:
        """Lookup an evidence record by ID."""
        return self.evidence_records.get(evidence_id)

    def get_trial_evidence(self, trial_id: str) -> list[Evidence]:
        """Retrieve all evidence items for a given trial."""
        return [e for e in self.evidence_records.values() if e.trial_id == trial_id]

    def verify_ledger_integrity(self, genesis_salt: str = GENESIS_SALT) -> bool:
        """Recalculate the chain in memory. True if no block and no record was changed."""
        previous = hashlib.sha256(genesis_salt.encode("utf-8")).hexdigest()
        for block in self.chain_blocks:
            evidence = self.evidence_records.get(block.evidence_id)
            if evidence is None or block.prev_chain_hash != previous:
                return False
            payload = payload_hash(evidence.data)
            if block.payload_sha256 != payload:
                return False
            if block.chain_hash != chain_hash(previous, payload, block.evidence_id):
                return False
            previous = block.chain_hash
        return True
