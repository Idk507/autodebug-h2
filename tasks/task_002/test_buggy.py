"""Trusted local regression tests for the signed-total fixture."""
from buggy import signed_total


def test_positive():
    assert signed_total([1, 2, 3]) == 6


def test_mixed():
    assert signed_total([10, -3, 2]) == 9
