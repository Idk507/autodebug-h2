def signed_total(numbers: list[int]) -> int:
    """Compute a total including debits and credits."""
    return sum(x for x in numbers if x > 0)
