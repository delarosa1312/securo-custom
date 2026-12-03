"""#138 (D-044): when the user gave an installment purchase's total, the forecast projects only the total minus what
is recorded as paid, never negative. Without a given total nothing here applies.

- ``given_totals`` reads the total and the posted payments of recognized series that have one.
- Detected patterns: ``ParcelsLeft`` (predictive_commitments) caps the parcels left and the last one's amount with it.
- Pending parcel rows: ``pending_limits`` says how much of each still projects, in parcel order, the last one taking
  the remainder. A row never projects more than its own amount (a total larger than the parcels cover is not
  invented).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.fork.models import RecognizedInstallmentSeries
from app.models.transaction import Transaction

ZERO = Decimal("0")


async def given_totals(
    session: AsyncSession, workspace_id: uuid.UUID, series_ids: Iterable[uuid.UUID | None],
) -> dict[uuid.UUID, tuple[Decimal, Decimal]]:
    """series id -> (total the user gave, posted payments of the series) for recognized series with a total."""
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
    paid = {
        series: amount for series, amount in (await session.execute(
            select(Transaction.installment_series_id, func.coalesce(func.sum(Transaction.amount), 0)).where(
                Transaction.workspace_id == workspace_id,
                Transaction.installment_series_id.in_(totals),
                Transaction.status == "posted",
            ).group_by(Transaction.installment_series_id)
        )).all()
    }
    return {series: (total, Decimal(paid.get(series, 0))) for series, total in totals.items()}


async def pending_limits(
    session: AsyncSession, workspace_id: uuid.UUID, rows: Sequence[Any],
) -> dict[uuid.UUID, Decimal]:
    """transaction id -> the part of its amount that still projects, for pending parcels of a series with a given
    total. A row not in the result projects as it is."""
    pending = [
        row for row in rows
        if row.installment_series_id is not None and row.status == "pending"
    ]
    figures = await given_totals(session, workspace_id, (row.installment_series_id for row in pending))
    out: dict[uuid.UUID, Decimal] = {}
    for series, (total, paid) in figures.items():
        left = max(total - paid, ZERO)
        mine = sorted(
            (row for row in pending if row.installment_series_id == series),
            key=lambda row: (row.installment_number or 0, row.date, str(row.id)),
        )
        for row in mine:
            allowed = min(abs(row.amount), left)
            out[row.id] = allowed
            left -= allowed
    return out
