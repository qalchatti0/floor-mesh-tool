"""jsnum.py - the few JavaScript number rules the ported code depends on, so the results are the same."""
from __future__ import annotations

import math


def jsround(v: float) -> float:
    """Math.round: halves go up (Python's round goes to even)."""
    return math.floor(v + 0.5)


def num(v):
    """A float that is a whole number is an int in JSON (JavaScript has one number type)."""
    if isinstance(v, float) and v.is_integer() and abs(v) < 1e15:
        return int(v)
    return v


def text(v) -> str:
    """String(v) of a value read from a table."""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(num(v))
