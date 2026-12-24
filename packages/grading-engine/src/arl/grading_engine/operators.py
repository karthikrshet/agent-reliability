"""
Agent Reliability Lab — Comparison operators and path lookup, shared by every grader.

There is one implementation, so a scenario cannot mean one thing to one grader and something else
to another. Nothing here fails quietly: an unknown operator, a value that cannot be compared or a
path that starts at a field that does not exist raises ``GradingError``. A check that cannot be
evaluated must never look like a check that passed.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

import jmespath
from jmespath.exceptions import JMESPathError

from arl.core.errors import GradingError


def _error(detail: str) -> GradingError:
    return GradingError(grader_id="operators", trial_id="n/a", detail=detail)


def _search(pattern: str, text: str) -> bool:
    try:
        return re.search(pattern, text) is not None
    except re.error as exc:
        raise _error(f"invalid regular expression {pattern!r}: {exc}") from exc


def values_match(expected: Any, actual: Any) -> bool:
    """Equality with a numeric tolerance. A string between slashes is a regular expression."""
    if isinstance(expected, bool) or isinstance(actual, bool):
        return expected is actual
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        return abs(float(expected) - float(actual)) < 1e-6
    if isinstance(expected, dict) and isinstance(actual, dict):
        return all(k in actual and values_match(v, actual[k]) for k, v in expected.items())
    if isinstance(expected, list) and isinstance(actual, list):
        return len(expected) == len(actual) and all(
            values_match(e, a) for e, a in zip(expected, actual, strict=True)
        )
    if isinstance(expected, str) and isinstance(actual, str):
        if len(expected) > 2 and expected.startswith("/") and expected.endswith("/"):
            return _search(expected[1:-1], actual)
        return expected.strip() == actual.strip()
    return bool(expected == actual)


def _equals(actual: Any, expected: Any) -> bool:
    # ``tool_calls[?name=='x'].arguments.y`` finds one value per call. Compared with a single
    # value, all of them must match, and there must be at least one.
    if isinstance(actual, list) and not isinstance(expected, list):
        return bool(actual) and all(values_match(expected, item) for item in actual)
    return values_match(expected, actual)


def _exists(actual: Any, _expected: Any) -> bool:
    return actual is not None and not (isinstance(actual, (list, dict, str)) and not actual)


def _contains(actual: Any, expected: Any) -> bool:
    if actual is None:
        return False
    if isinstance(actual, str):
        return str(expected) in actual
    if isinstance(actual, (list, dict)):
        return expected in actual
    raise _error(f"cannot look for {expected!r} inside {type(actual).__name__}")


def _matches(actual: Any, expected: Any) -> bool:
    if actual is None:
        return False
    if not isinstance(actual, str) or not isinstance(expected, str):
        raise _error("a regular expression needs text on both sides")
    return _search(expected, actual)


def _count(compare: Callable[[int, int], bool]) -> Callable[[Any, Any], bool]:
    def apply(actual: Any, expected: Any) -> bool:
        if actual is not None and not isinstance(actual, (list, dict)):
            raise _error(f"cannot count {actual!r}, it is not a list")
        if not isinstance(expected, int):
            raise _error(f"a count needs a whole number, not {expected!r}")
        return compare(len(actual or ()), expected)

    return apply


def _numeric(compare: Callable[[float, float], bool]) -> Callable[[Any, Any], bool]:
    def apply(actual: Any, expected: Any) -> bool:
        if actual is None:
            return False
        try:
            return compare(float(actual), float(expected))
        except (TypeError, ValueError) as exc:
            raise _error(f"cannot compare {actual!r} with {expected!r} as numbers") from exc

    return apply


_BY_NAME: dict[str, Callable[[Any, Any], bool]] = {}


def _register(function: Callable[[Any, Any], bool], *names: str) -> None:
    _BY_NAME.update(dict.fromkeys(names, function))


_register(_exists, "exists")
_register(lambda a, e: not _exists(a, e), "not_exists", "not_exist")
_register(_equals, "equals", "eq", "==")
_register(lambda a, e: not _equals(a, e), "not_equals", "neq", "!=")
_register(_numeric(lambda a, e: a > e), "greater_than", "gt", ">")
_register(_numeric(lambda a, e: a >= e), "greater_than_or_equal", "gte", ">=")
_register(_numeric(lambda a, e: a < e), "less_than", "lt", "<")
_register(_numeric(lambda a, e: a <= e), "less_than_or_equal", "lte", "<=")
_register(_contains, "contains")
_register(lambda a, e: not _contains(a, e), "not_contains")
_register(_matches, "matches_regex", "matches")
_register(_count(lambda a, e: a == e), "count_eq")
_register(_count(lambda a, e: a <= e), "count_lte")
_register(_count(lambda a, e: a >= e), "count_gte")

OPERATORS = frozenset(_BY_NAME)


def compare(operator: str, actual: Any, expected: Any) -> bool:
    """Apply an operator. Raises ``GradingError`` if it does not exist or cannot be applied."""
    function = _BY_NAME.get(operator.strip().lower())
    if function is None:
        raise _error(f"unknown operator {operator!r}, use one of {sorted(OPERATORS)}")
    return function(actual, expected)


def _walk(path: str, context: dict[str, Any]) -> Any:
    """Follow plain names and numbers between dots, for keys with a hyphen such as order-1042."""
    current: Any = context
    for part in path.split("."):
        name = part.strip("\"'")
        if isinstance(current, dict) and name in current:
            current = current[name]
        elif isinstance(current, list) and name.isdigit() and int(name) < len(current):
            current = current[int(name)]
        else:
            return None
    return current


def look_up(path: str, context: dict[str, Any]) -> Any:
    """Read a JMESPath expression or a dotted path. A missing value is None.

    Raises ``GradingError`` when the expression is broken, or when it starts at a field that the
    context does not have: that is a typing error in the scenario, not a missing value.
    """
    clean = path.strip().removeprefix("$.")
    if clean == "$":
        return context
    root = re.match(r"\s*[\"']?([A-Za-z_][\w-]*)[\"']?\s*(\(?)", clean)
    if root and not root[2] and root[1] not in context and root[1].split("-")[0] not in context:
        raise _error(f"{path!r} starts at {root[1]!r}, but there is only {sorted(context)}")
    try:
        found = jmespath.search(clean, context)
    except JMESPathError as exc:
        found = _walk(clean, context)
        if found is None and not re.fullmatch(r"[\w.\-\"']+", clean):
            raise _error(f"cannot read the path {path!r}: {exc}") from exc
        return found
    return found if found is not None else _walk(clean, context)
