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
from typing import Any, Mapping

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
) -> list[PartActivity]:
    """The other parts whose activity follows ``rec``'s; empty unless rec is the current part of a split
    series. A part with no predecessor is never split or an earlier part, whose activity the #58 guard
    refuses before this runs."""
    from app.fork.recurring_series import chain, current_part

    if rec.deleted_at is not None or rec.predecessor_id is None:
        return []
    parts = await chain(session, rec, for_update=for_update)
    if len(parts) == 1 or current_part(parts).id != rec.id:
        return []
    changes = []
    for part in parts:
        if part.id == rec.id:
            continue
        target = active and has_occurrences_left(part)
        if bool(part.is_active) != target:
            changes.append(PartActivity(part, target))
    return changes


def _requested(rec: RecurringTransaction, changes: Mapping[str, Any]) -> bool | None:
    """The activity an update asks for, or None when it does not change it (the edit form sends it back)."""
    value = changes.get("is_active")
    if value is None or bool(value) == bool(rec.is_active):
        return None
    return bool(value)


async def follow(session: AsyncSession, rec: RecurringTransaction, changes: Mapping[str, Any]) -> None:
    """Hook in upstream's update, under its lock and before it writes: the other parts follow the
    current part's pause or resume in the same commit."""
    active = _requested(rec, changes)
    if active is None:
        return
    for item in await plan(session, rec, active, for_update=True):
        item.part.is_active = item.active


async def preview(session: AsyncSession, rec: RecurringTransaction, changes: Mapping[str, Any]) -> list[dict[str, Any]]:
    """For an MCP preview: every part of the series whose activity the change sets, the target first."""
    active = _requested(rec, changes)
    if active is None:
        return []
    others = await plan(session, rec, active, for_update=False)
    if not others:
        return []
    return [_describe(rec, active)] + [_describe(item.part, item.active) for item in others]


def _describe(part: RecurringTransaction, active: bool) -> dict[str, Any]:
    return {
        "id": str(part.id),
        "start_date": part.start_date.isoformat(),
        "end_date": part.end_date.isoformat() if part.end_date else None,
        "amount": str(part.amount),
        "is_active": bool(part.is_active),
        "becomes_active": active,
    }
