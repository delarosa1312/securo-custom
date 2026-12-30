"""Recurring schedules Securo detects on its own (upstream ADR 0077), as this fork keeps them (#172, D-053).

Upstream creates them active. Here they start paused: a paused schedule is in no projection and takes no bank
charge, so nothing Securo inferred moves a forecast until someone reviews it. Resuming one starts it from today.

Two kinds of pattern never become a schedule: parcels of an installment purchase (they end, and the purchase
already projects what is left) and a pattern the user stopped projecting (#121).
"""
from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import date
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction

STARTS_ACTIVE = False


async def reviewable(session: AsyncSession, workspace_id: uuid.UUID, items: Sequence[Any]) -> list[Any]:
    """The patterns that may become a schedule."""
    from app.fork.installment_settlement import pattern_of, suppressed_patterns
    from app.fork.predictive_commitments import is_installment_parcel, parcel_position

    if not items:
        return []
    stopped = await suppressed_patterns(session, workspace_id)
    rows = (
        await session.execute(
            select(Transaction).where(
                Transaction.workspace_id == workspace_id,
                Transaction.id.in_({tx_id for item in items for tx_id in item.sample_transaction_ids}),
            )
        )
    ).scalars().all()
    parcels = {row.id for row in rows if is_installment_parcel(row) or parcel_position(row) is not None}
    return [
        item for item in items
        if pattern_of(item.normalized_key, item.direction) not in stopped
        and not parcels.intersection(item.sample_transaction_ids)
    ]


def resume_from(rec: RecurringTransaction, today: date) -> Optional[date]:
    """Where a detected schedule's pointer goes when it is resumed: its first occurrence from today on.

    Its pointer stood still while it was paused, and the bank's rows already hold what was charged meanwhile, so
    catching up from there would project every one of those charges again. None when the pointer stays."""
    from app.fork.recurring_lifecycle import effective, intended_day
    from app.services.recurring_detection_service import SOURCE_DETECTED
    from app.services.recurring_transaction_service import _advance_date

    if rec.source != SOURCE_DETECTED:
        return None
    pointer = rec.next_occurrence
    while effective(rec, pointer) < today:  # the day it is due, after the weekend and business-day rules
        pointer = _advance_date(pointer, rec.frequency, intended_day=intended_day(rec), interval=rec.interval)
    return None if pointer == rec.next_occurrence else pointer


async def followed(session: AsyncSession, workspace_id: uuid.UUID, items: Sequence[Any]) -> list[Any]:
    """The patterns the predictive forecast may project: not those whose detected schedule is paused, ended or
    deleted. An estimate read from history then takes in their charges; a fixed one (F-003) stays what the user set."""
    from app.models.recurring_detection import RecurringDismissal
    from app.services.recurring_detection_service import _record_type, pattern_key

    if not items:
        return []
    keys = await pattern_keys(session, workspace_id)
    seen: set[tuple[str, str]] = set()
    running: set[tuple[str, str]] = set()
    for rec_id, kind, active, deleted_at in (await session.execute(
        select(
            RecurringTransaction.id, RecurringTransaction.type, RecurringTransaction.is_active,
            RecurringTransaction.deleted_at,
        ).where(RecurringTransaction.workspace_id == workspace_id)
    )).all():
        if rec_id in keys:
            seen.add((keys[rec_id], kind))
            if active and deleted_at is None:
                running.add((keys[rec_id], kind))
    left_out = {tuple(row) for row in (await session.execute(
        select(RecurringDismissal.merchant_key, RecurringDismissal.direction)
        .where(RecurringDismissal.workspace_id == workspace_id)
    )).all()} | (seen - running)
    return [
        item for item in items if (pattern_key(item.merchant_name), _record_type(item.direction)) not in left_out
    ]


async def pattern_keys(session: AsyncSession, workspace_id: uuid.UUID) -> dict[uuid.UUID, str]:
    """The pattern each detected schedule came from, by schedule; a part made by a change "from a date" has the
    pattern of the part before it."""
    rows = {row.id: row for row in (await session.execute(
        select(RecurringTransaction.id, RecurringTransaction.predecessor_id, RecurringTransaction.detected_key)
        .where(RecurringTransaction.workspace_id == workspace_id)
    )).all()}
    found = {}
    for start in rows:
        at, seen = rows.get(start), set()
        while at is not None and at.detected_key is None and at.id not in seen:
            seen.add(at.id)
            at = rows.get(at.predecessor_id)
        if at is not None and at.detected_key is not None:
            found[start] = at.detected_key
    return found


def came_from(item: Any, rule: dict) -> bool:
    """Whether a rule is the reviewed schedule of this pattern, whatever its name, amount and cadence are now."""
    from app.services.recurring_detection_service import pattern_key

    return (
        rule["detected_key"] is not None
        and item.direction == rule["direction"]
        and pattern_key(item.merchant_name) == rule["detected_key"]
        and (rule["account_id"] is None or item.account_id == rule["account_id"])
    )
