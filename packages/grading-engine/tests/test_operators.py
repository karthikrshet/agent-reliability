"""Tests for the operators and paths that every rule uses."""

from __future__ import annotations

from typing import Any

import pytest

from arl.core.errors import GradingError
from arl.grading_engine.operators import compare, look_up, values_match

CONTEXT: dict[str, Any] = {
    "refunds": [{"order_id": "order-1042", "amount": 45.0}],
    "orders": {"order-1042": {"status": "cancelled"}, "order-1001": {"status": "shipped"}},
    "final_response": "Your refund is on its way.",
}


@pytest.mark.parametrize(
    ("operator", "actual", "expected", "holds"),
    [
        ("equals", 1, 1, True),
        ("equals", "1", 1, False),
        ("equals", True, 1, False),
        ("equals", 45.0, 45, True),
        ("not_equals", "a", "b", True),
        ("less_than", 1, 2, True),
        ("less_than_or_equal", 2, 2, True),
        ("greater_than", 2, 2, False),
        ("greater_than_or_equal", 2, 2, True),
        ("exists", None, None, False),
        ("exists", 0, None, True),
        ("not_exists", [], None, True),
        ("contains", "Refund sent", "refund", False),
        ("contains", ["a", "b"], "b", True),
        ("not_contains", None, "secret", True),
        ("matches", "about 5 to 7 days", r"\d+ to \d+", True),
        ("count_eq", [1, 2], 2, True),
        ("count_lte", None, 1, True),
        ("count_gte", [], 1, False),
    ],
)
def test_compare(operator: str, actual: Any, expected: Any, holds: bool) -> None:
    assert compare(operator, actual, expected) is holds


def test_an_unknown_operator_is_an_error_and_not_an_answer() -> None:
    with pytest.raises(GradingError, match="unknown operator 'eval'"):
        compare("eval", 1, 1)


@pytest.mark.parametrize("operator", ["less_than", "count_eq"])
def test_values_that_cannot_be_compared_are_an_error(operator: str) -> None:
    with pytest.raises(GradingError):
        compare(operator, 5 if operator == "count_eq" else "many", 1)


def test_look_up_reads_names_with_dashes_and_filters() -> None:
    assert look_up("orders.order-1042.status", CONTEXT) == "cancelled"
    assert look_up('orders."order-1042".status', CONTEXT) == "cancelled"
    assert look_up("refunds[?order_id=='order-1042'] | length(@)", CONTEXT) == 1
    assert look_up("orders.order-9.status", CONTEXT) is None


@pytest.mark.parametrize("path", ["refnds", "refunds[?", "order"])
def test_look_up_refuses_a_path_that_cannot_be_right(path: str) -> None:
    with pytest.raises(GradingError):
        look_up(path, CONTEXT)


def test_expected_arguments_can_be_patterns() -> None:
    assert values_match("/^order-\\d+$/", "order-1042")
    assert not values_match("/^order-\\d+$/", "ticket-1042")
    assert not values_match([1], [1, 2])
    with pytest.raises(GradingError, match="invalid regular expression"):
        values_match("/order-(/", "order-1042")
