"""Trusted local regression tests for the average fixture."""
from buggy import calculate_average


def test_normal():
    assert calculate_average([2, 4, 6]) == 4.0


def test_empty():
    assert calculate_average([]) == 0.0
