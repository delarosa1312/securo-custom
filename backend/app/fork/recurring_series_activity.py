"""Pause and resume act on the whole series (#70).

A series changed from a date (F-005) is a chain of parts, and the row menu's Pause or Resume changes
the current one. Since #58 an earlier part cannot be paused on its own, so without this its
occurrences before the change date kept generating and projecting while the series read "paused".

Pause: every part goes inactive. Resume: an earlier part goes active again only while it still has an
occurrence left (its pointer at or before its end), so a part that generation finished stays finished
and no state column is needed. A series that was never split is left to upstream's update.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.recurring_transaction import RecurringTransaction


@dataclass
class PartActivity:
    part: RecurringTransaction
    active: bool


def has_occurrences_left(part: RecurringTransaction) -> bool:
    return part.end_date is None or part.next_occurrence <= part.end_date


async def plan(
    session: AsyncSession, rec: RecurringTransaction, active: bool, *, for_update: bool
) -> Optional[list[PartActivity]]:
    """Every part whose activity a pause or resume of ``rec`` sets, rec included; None unless rec is the
    current part of a split series (a part with no predecessor is never split, or an earlier part whose
    activity the #58 guard refuses before this runs). Empty when the series already reads that way."""
    from app.fork.recurring_series import chain, current_part

    if rec.deleted_at is not None or rec.predecessor_id is None:
        return None
    parts = await chain(session, rec, for_update=for_update)
    if len(parts) == 1 or current_part(parts).id != rec.id:
        return None
    # The series runs while any part does: after an End before a change date the current part has
    # no occurrence left while the earlier one runs.
    if active == any(part.is_active for part in parts):
        return []
    return [
        PartActivity(part, active and has_occurrences_left(part))
        for part in parts
        if bool(part.is_active) != (active and has_occurrences_left(part)) or part.id == rec.id
    ]


async def follow(session: AsyncSession, rec: RecurringTransaction, changes: dict[str, Any]) -> None:
    """Hook in upstream's update, under its lock and before it writes: the parts of a split series follow
    a pause or resume of its current part in the same commit. The current part itself is resumed only
    while it has an occurrence left (upstream's update then writes the activity set in ``changes``), so
    a part an End cancelled never runs, and bank matching never expects it."""
    value = changes.get("is_active")
    if value is None:
        return
    items = await plan(session, rec, bool(value), for_update=True)
    if items is None:
        return
    for item in items:
        if item.part.id == rec.id:
            changes["is_active"] = item.active
        else:
            item.part.is_active = item.active
    if value and not has_occurrences_left(rec):
        changes["is_active"] = False


async def preview(session: AsyncSession, rec: RecurringTransaction, changes: Mapping[str, Any]) -> list[dict[str, Any]]:
    """For an MCP preview: every part of the series whose activity the change sets, the target first."""
    value = changes.get("is_active")
    if value is None:
        return []
    items = await plan(session, rec, bool(value), for_update=False)
    if not items:
        return []
    items.sort(key=lambda item: item.part.id != rec.id)
    return [_describe(item.part, item.active) for item in items]


def _describe(part: RecurringTransaction, active: bool) -> dict[str, Any]:
    return {
        "id": str(part.id),
        "start_date": part.start_date.isoformat(),
        "end_date": part.end_date.isoformat() if part.end_date else None,
        "amount": str(part.amount),
        "is_active": bool(part.is_active),
        "becomes_active": active,
    }
