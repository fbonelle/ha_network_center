"""Whether a value read back from a store, or from another integration, is a number to compute with."""

from __future__ import annotations

import math
from typing import Any, TypeGuard


def is_finite(value: Any) -> TypeGuard[float]:
    """A whole or a real number that is finite; a boolean is none.

    ``math.isfinite`` first turns a whole number into a real one, and raises for one too
    large to be turned: a store or a state can hold such a number, which JSON writes like any
    other. It is then no number to compute with, and the check says so instead of failing.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False
