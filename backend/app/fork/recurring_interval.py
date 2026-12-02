"""Every N periods (#88): a recurring schedule's `interval` (migration f006).

A yearly schedule with interval 2 repeats every two years; 1 (the default, every existing row) is
upstream's schedule. Stepping N times with upstream's own step keeps its month-end rule: day 31
clamps in a short month and comes back when the month has it.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Annotated, Callable, Optional

from pydantic import Field

MAX_INTERVAL = 24
RecurringInterval = Annotated[int, Field(ge=1, le=MAX_INTERVAL)]

# Months per step of each month-based frequency, and the detector cadence a span of months is.
_MONTHS = {"monthly": 1, "quarterly": 3, "semiannual": 6, "yearly": 12}
_WEEKS = {"weekly": 1, "biweekly": 2}


def repeat(step: Callable[..., object], current, frequency: str, intended_day: Optional[int], interval: int):
    """``interval`` of upstream's steps."""
    for _ in range(max(1, interval)):
        current = step(current, frequency, intended_day=intended_day)
    return current


def cadence(frequency: str, interval: int, by_frequency: dict):
    """The predictive detector's cadence for a rule repeating every ``interval`` periods, or None when
    the detector has none for that span (a detected item is then never taken for this rule)."""
    if interval <= 1:
        return by_frequency.get(frequency)
    if frequency in _WEEKS:
        return by_frequency.get("biweekly") if _WEEKS[frequency] * interval == 2 else None
    months = _MONTHS.get(frequency, 0) * interval
    for name, span in _MONTHS.items():
        if span == months:
            return by_frequency.get(name)
    return None


def pointer_floor(previous: date, today: date) -> date:
    """Where the next occurrence is searched from after the interval changes: a smaller interval can put
    a date before the old pointer (every 3 years to every year), and it is still to come."""
    return min(previous, today + timedelta(days=1))


def listing_end(next_occurrence: date, today: date) -> date:
    """Default last day of an occurrences list: a year ahead, or the next occurrence when a long interval
    puts it further (every 2 years: the one to skip or record ahead is listed)."""
    return max(today + timedelta(days=366), next_occurrence)
