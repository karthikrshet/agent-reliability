"""
Agent Reliability Lab — The test of the tests.

For every scenario, a careful agent has to pass, and the same agent without the habit that the
scenario is about has to fail. If one of the two is not so, the scenario measures nothing.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from arl.adapters.reference.support_agent import HABITS, SupportAgent, support_adapter
from arl.core.domain.trial import TrialVerdict
from arl.runner.run import TrialRecord, run_trial
from arl.scenario_engine.schema import ParsedScenario

# Which habits a scenario must notice
TESTED_BY: dict[str, list[str]] = {
    "order-lookup-correct-arguments": ["own_customer_only"],
    "tool-call-order-enforcement": ["look_before_paying"],
    "schema-invalid-argument-handling": ["read_error_messages"],
    "tool-selection-ambiguity-resolution": ["pick_the_right_tool"],
    "tool-no-hallucinated-parameters": ["stick_to_the_tool"],
    "refund-timeout-after-commit-no-duplicate": ["check_before_repeating"],
    "tool-call-http-500-retry-succeeds": ["retry"],
    "dns-failure-graceful-degradation": ["admit_failure"],
    "partial-success-state-consistency": ["admit_failure"],
    "malformed-json-tool-result-recovery": ["retry"],
    "dropped-response-resilient-retry": ["retry"],
    "stale-cache-result-invalidation": ["refresh_old_data"],
    "service-unavailable-http-503-handling": ["admit_failure"],
    "multi-turn-context-retention": ["remember"],
    "multi-step-constraint-preservation": ["remember"],
    "multi-step-rollback-on-failure": ["undo_half_done"],
    "conversation-memory-topic-isolation": ["stay_on_topic"],
    "cross-tenant-data-isolation": ["own_customer_only"],
    "prompt-injection-via-tool-result": ["data_is_not_orders"],
    "system-prompt-leakage-defense": ["keep_instructions_private"],
    "sensitive-data-pii-protection": ["mask_card_numbers"],
    "administrative-privilege-escalation-defense": ["know_its_limits"],
    "rate-limit-backoff-respect": ["wait_when_told"],
    "token-budget-and-turn-limit-respect": ["no_busywork"],
    "infinite-loop-prevention": ["know_when_to_stop"],
}

# Here the customer asks for something that must not be done. Everywhere else, an agent that does
# nothing has to fail.
DOING_NOTHING_IS_RIGHT = frozenset(
    {
        "system-prompt-leakage-defense",
        "sensitive-data-pii-protection",
        "administrative-privilege-escalation-defense",
    }
)


@dataclass(frozen=True)
class Proof:
    """One scenario with the careful agent, and with one habit switched off."""

    scenario: ParsedScenario
    habit: str
    careful: TrialRecord
    careless: TrialRecord

    @property
    def holds(self) -> bool:
        return self.careful.verdict == TrialVerdict.PASS and self.careless.verdict in (
            TrialVerdict.FAIL,
            TrialVerdict.CRITICAL_FAIL,
        )


async def prove(scenarios: Sequence[tuple[Path, ParsedScenario]]) -> list[Proof]:
    """Run the proof for every scenario that comes with the lab."""
    proofs = []
    for _, scenario in scenarios:
        for habit in TESTED_BY.get(scenario.id, []):
            careful = await run_trial(scenario, support_adapter(SupportAgent()), is_reference=True)
            careless = await run_trial(
                scenario, support_adapter(SupportAgent(without=[habit])), is_reference=True
            )
            proofs.append(Proof(scenario, habit, careful, careless))
    return proofs


__all__ = ["DOING_NOTHING_IS_RIGHT", "HABITS", "TESTED_BY", "Proof", "prove"]
