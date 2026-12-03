"""#138 (D-044): when the user gave an installment purchase's total, the forecast projects only the total minus what
is recorded as paid, never negative. Without a given total nothing here applies.

For a recognized series with a total, ``allocate`` works in the series' own currency:
- paid: posted parcels dated today or earlier. A posted parcel dated later (an import writes it that way) is still to
  come and is projected by its row, so it is not paid yet.
- rows still to come: pending parcels (any date) and later-dated posted ones, in parcel order. Each projects at most
  what is left, the last one the remainder, later ones nothing. A row never projects more than its own amount.
- what is left after the rows is what a detected pattern of the purchase may still project (``pattern_left``).
Rows a card or provider account leaves out of the forecast still use up the remainder: they are debt already owed.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.fork.models import RecognizedInstallmentSeries
from app.models.transaction import Transaction

ZERO = Decimal("0")


@dataclass
class Allocation:
    limits: dict[uuid.UUID, Decimal] = field(default_factory=dict)  # row id -> the part of its amount that projects
    pattern_left: Decimal = ZERO  # what a detected pattern of the purchase may still project, series currency


async def allocate(
    session: AsyncSession, workspace_id: uuid.UUID, series_ids: Iterable[uuid.UUID | None], today: date,
) -> dict[uuid.UUID, Allocation]:
    """series id -> its allocation, for recognized series among ``series_ids`` that have a given total."""
    wanted = {series for series in series_ids if series is not None}
    if not wanted:
        return {}
    totals = {
        series: total for series, total in (await session.execute(
            select(RecognizedInstallmentSeries.series_id, RecognizedInstallmentSeries.known_total).where(
                RecognizedInstallmentSeries.workspace_id == workspace_id,
                RecognizedInstallmentSeries.series_id.in_(wanted),
                RecognizedInstallmentSeries.undone_at.is_(None),
                RecognizedInstallmentSeries.known_total.is_not(None),
            )
        )).all()
    }
    if not totals:
        return {}
    to_come = or_(Transaction.status == "pending", and_(Transaction.status == "posted", Transaction.date > today))
    paid = {
        series: amount for series, amount in (await session.execute(
            select(Transaction.installment_series_id, func.coalesce(func.sum(Transaction.amount), 0)).where(
                Transaction.workspace_id == workspace_id,
                Transaction.installment_series_id.in_(totals),
                Transaction.status == "posted",
                Transaction.date <= today,
            ).group_by(Transaction.installment_series_id)
        )).all()
    }
    rows: dict[uuid.UUID, list[Transaction]] = {}
    for row in (await session.execute(
        select(Transaction).where(
            Transaction.workspace_id == workspace_id, Transaction.installment_series_id.in_(totals), to_come,
        ).order_by(Transaction.installment_number, Transaction.date, Transaction.id)
    )).scalars().all():
        if row.installment_series_id is not None:
            rows.setdefault(row.installment_series_id, []).append(row)
    out: dict[uuid.UUID, Allocation] = {}
    for series, total in totals.items():
        left = max(total - Decimal(paid.get(series, 0)), ZERO)
        found = Allocation()
        for row in rows.get(series, []):
            allowed = min(abs(row.amount), left)
            found.limits[row.id] = allowed
            left -= allowed
        found.pattern_left = left
        out[series] = found
    return out
