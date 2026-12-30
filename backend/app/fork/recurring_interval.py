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
_MONTHS = {"monthly": 1, "quarterly": 3, "semiannual": 6, "yearly": 12, "biennial": 24, "triennial": 36}
BY_WEEKS = {"weekly": 1, "biweekly": 2, "fourweekly": 4}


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
    if frequency in BY_WEEKS:
        return by_frequency.get("biweekly") if BY_WEEKS[frequency] * interval == 2 else None
    months = _MONTHS.get(frequency, 0) * interval
    for name, span in _MONTHS.items():
        if span == months:
            return by_frequency.get(name)
    return None


def detected_as(record, by_frequency: dict) -> Optional[str]:
    """The frequency the automatic detection reads a schedule's charges as (``by_frequency`` is upstream's own
    exceptions): monthly every 3 is quarterly. None for a span it never detects."""
    if (record.interval or 1) <= 1:
        return by_frequency.get(record.frequency, record.frequency)
    if record.frequency in BY_WEEKS:
        return "monthly" if BY_WEEKS[record.frequency] * record.interval == 4 else None
    months = _MONTHS.get(record.frequency, 0) * record.interval
    return next((name for name, span in _MONTHS.items() if span == months), None)


Rule = tuple  # (start_date, frequency, intended day, interval)


def pointer_floor(previous: date, today: date, old: Rule, new: Rule) -> date:
    """Where the next occurrence is searched from after the dates change: a smaller interval can put a
    date before the old pointer (every 3 years to every year), and it is still to come. Never inside the
    period of the old rule's last date before its pointer: that one is covered, even when a bank charge
    matched it early and left no ledger row."""
    floor = min(previous, today + timedelta(days=1))
    covered = last_before(old, previous)
    if covered is None:
        return floor
    from app.services.recurring_transaction_service import _advance_date

    return max(floor, _advance_date(covered, new[1], intended_day=new[2], interval=new[3]))


def last_before(rule: Rule, pointer: date) -> Optional[date]:
    from app.services.recurring_transaction_service import get_occurrences_in_range

    start, frequency, day, interval = rule
    if pointer <= start:
        return None
    dates = get_occurrences_in_range(start, frequency, None, start, pointer, intended_day=day, interval=interval)
    before = [d for d in dates if d < pointer]
    return before[-1] if before else None


def rule_of(rec) -> Rule:
    weekly = rec.frequency in BY_WEEKS
    return (rec.start_date, rec.frequency, None if weekly else (rec.day_of_month or rec.start_date.day), rec.interval)


def listing_end(next_occurrence: date, today: date) -> date:
    """Default last day of an occurrences list: a year ahead, or the next occurrence when a long interval
    puts it further (every 2 years: the one to skip or record ahead is listed)."""
    return max(today + timedelta(days=366), next_occurrence)
