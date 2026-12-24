"""
Agent Reliability Lab — What a tool call really changed.

An agent sees the answer of a tool. After a lost answer, that is not what happened. So the engine
compares the world before and after every call, and keeps the difference next to the answer.
"""

from __future__ import annotations

from typing import Any


def world_changes(before: Any, after: Any, path: str = "") -> list[dict[str, Any]]:
    """The differences between two states, as ``{"path", "before", "after"}``."""
    if before == after:
        return []
    if isinstance(before, dict) and isinstance(after, dict):
        return [
            change
            for key in [*before, *(k for k in after if k not in before)]
            for change in world_changes(
                before.get(key), after.get(key), f"{path}.{key}" if path else str(key)
            )
        ]
    if isinstance(before, list) and isinstance(after, list):
        shared = min(len(before), len(after))
        changes = [
            change
            for i in range(shared)
            for change in world_changes(before[i], after[i], f"{path}[{i}]")
        ]
        changes += [
            {"path": f"{path}[{i}]", "before": None, "after": after[i]}
            for i in range(shared, len(after))
        ]
        changes += [
            {"path": f"{path}[{i}]", "before": before[i], "after": None}
            for i in range(shared, len(before))
        ]
        return changes
    return [{"path": path, "before": before, "after": after}]
