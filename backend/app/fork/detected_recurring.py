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
    from app.services.recurring_detection_service import SOURCE_DETECTED
    from app.services.recurring_transaction_service import _first_occurrence_on_or_after

    if rec.source != SOURCE_DETECTED or rec.next_occurrence >= today:
        return None
    return _first_occurrence_on_or_after(
        rec.next_occurrence, rec.frequency, rec.day_of_month or rec.start_date.day, today, interval=rec.interval,
    )
