"""Result of one check, shared by every module that checks something."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Optional

OK, NG, NO_DATA, WARN, INCOMPLETE = "OK", "NG", "NO DATA", "WARN", "INCOMPLETE"


@dataclass(frozen=True)
class Result:
    check: str
    article: str
    status: str
    location: str = ""
    demand: Optional[float] = None
    capacity: Optional[float] = None
    unit: str = ""
    ratio: Optional[float] = None      # above 1 does not comply, whatever the check
    message: str = ""


def _ratio(demand: float, capacity: float) -> float:
    if capacity <= 0:
        return math.inf if demand > 0 else 0.0
    return demand / capacity


def _status(ratio: float) -> str:
    return OK if ratio <= 1.0 + 1e-6 else NG


def at_most(check, article, location, value, limit, unit, message="") -> Result:
    ratio = _ratio(value, limit)
    return Result(check, article, _status(ratio), location, value, limit, unit, ratio, message)


def at_least(check, article, location, value, limit, unit, message="") -> Result:
    """The limit is the demand and the value is the capacity, so the ratio still fails above 1."""
    ratio = _ratio(limit, value)
    return Result(check, article, _status(ratio), location, limit, value, unit, ratio, message)


def no_data(check, article, message, location="") -> Result:
    return Result(check, article, NO_DATA, location, message=message)


def where(start: float, end: float) -> str:
    return f"x = {start:.0f}-{end:.0f} mm"


def by_bounds(row: Callable[[float], Result], upper: Optional[float], lower: float) -> Result:
    """Judge a check that gets stricter as the demand grows, when only bounds of the demand are known."""
    if upper is not None:
        result = row(upper)
        if result.status == OK or upper == lower:
            return result
    result = row(lower)
    if result.status == NG:
        return result
    return no_data(result.check, result.article, "the limit depends on the shear, which is not known along this stretch",
                   result.location)
