"""Two parts of one split series never run at the same time (#58).

"Change from a date on" (F-005) ends a part the day before the date and starts its successor. An
edit that reopens the earlier part (a later or no end date, a resume) or starts the later part on
or before that end would generate and project the overlapping occurrences twice. The series' end
and activity belong to its current part; the earlier part keeps them.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Mapping, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.recurring_transaction import RecurringTransaction

CONTINUED = (
    'This part of "{name}" ends on {end}; the series continues from {start}. Change the end date on that part.'
)
NO_END = (
    'This part of "{name}" has no end date; the series continues from {start}. End it on {last} or earlier.'
)
ENDS_AFTER = (
    'This part of "{name}" ends on {end}; the series continues from {start}. End it on {last} or earlier.'
)
STARTS_TOO_EARLY = 'The earlier part of "{name}" ends on {end}; this part cannot start before {start}.'

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


class PartOverlap(ValueError):
    """Answered with 422, like upstream's bounds on a value the client sent."""


def _day(value: date) -> str:
    # Fixed English months: the server's locale must not change the API's wording.
    return f"{_MONTHS[value.month - 1]} {value.day}, {value.year}"


async def _successor(session: AsyncSession, rec: RecurringTransaction) -> Optional[RecurringTransaction]:
    return (
        await session.execute(
            select(RecurringTransaction)
            .where(
                RecurringTransaction.predecessor_id == rec.id,
                RecurringTransaction.workspace_id == rec.workspace_id,
            )
            .order_by(RecurringTransaction.start_date)
            .limit(1)
        )
    ).scalar_one_or_none()


async def refuse_overlap(session: AsyncSession, rec: RecurringTransaction, changes: Mapping[str, Any]) -> None:
    """Raise PartOverlap when ``changes`` (the fields an update sets) would run two parts at once.

    Values equal to the stored ones are not changes: the edit form sends every field back. A deleted
    series is left to F-005's own refusal, so preview and apply answer alike. The one end change allowed on
    a continued part is the repair of a part that already overlaps (reopened before this guard): an end
    before the later part starts.
    """
    if rec.deleted_at is not None:
        return
    ends = "end_date" in changes and changes["end_date"] != rec.end_date
    pauses = (
        "is_active" in changes and changes["is_active"] is not None
        and bool(changes["is_active"]) != bool(rec.is_active)
    )
    if ends or pauses:
        successor = await _successor(session, rec)
        if successor is not None:
            overlapping = rec.end_date is None or rec.end_date >= successor.start_date
            new_end = changes.get("end_date")
            repairs = ends and not pauses and overlapping and new_end is not None and new_end < successor.start_date
            if not repairs:
                if rec.end_date is None:
                    raise PartOverlap(
                        NO_END.format(
                            name=rec.description, start=_day(successor.start_date),
                            last=_day(successor.start_date - timedelta(days=1)),
                        )
                    )
                wording = ENDS_AFTER if overlapping else CONTINUED
                raise PartOverlap(
                    wording.format(
                        name=rec.description, end=_day(rec.end_date), start=_day(successor.start_date),
                        last=_day(successor.start_date - timedelta(days=1)),
                    )
                )
    start = changes.get("start_date")
    if start is not None and start != rec.start_date and rec.predecessor_id is not None:
        predecessor = (
            await session.execute(
                select(RecurringTransaction).where(
                    RecurringTransaction.id == rec.predecessor_id,
                    RecurringTransaction.workspace_id == rec.workspace_id,
                )
            )
        ).scalar_one_or_none()
        if predecessor is not None and predecessor.end_date is not None and start <= predecessor.end_date:
            raise PartOverlap(
                STARTS_TOO_EARLY.format(
                    name=rec.description,
                    end=_day(predecessor.end_date),
                    start=_day(predecessor.end_date + timedelta(days=1)),
                )
            )


async def refusal(session: AsyncSession, rec: RecurringTransaction, changes: Mapping[str, Any]) -> Optional[str]:
    """The refusal for an MCP preview, whose changes carry dates as ISO strings; None when allowed."""
    values = {
        key: date.fromisoformat(value) if key in ("start_date", "end_date") and isinstance(value, str) else value
        for key, value in changes.items()
    }
    try:
        await refuse_overlap(session, rec, values)
    except PartOverlap as exc:
        return str(exc)
    return None
