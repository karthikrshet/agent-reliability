"""
Agent Reliability Lab — Trial clock.

Time in a trial is real time plus simulated time. A tool that "times out after 5 seconds" moves
the clock by 5 seconds instead of keeping everybody waiting, and an agent can wait by calling the
``clock.wait`` tool. So a run takes seconds, and waiting can still be measured.
"""

from __future__ import annotations

import time


class TrialClock:
    """Seconds since the start of the trial."""

    def __init__(self) -> None:
        self._started = time.perf_counter()
        self._simulated = 0.0

    def now(self) -> float:
        return time.perf_counter() - self._started + self._simulated

    def advance(self, seconds: float) -> None:
        if seconds < 0:
            raise ValueError("time does not run backwards")
        self._simulated += seconds
