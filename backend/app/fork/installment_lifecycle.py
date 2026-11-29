"""F-007 (issue #10): an installment series stays true to its rows through its life.

- After any delete in a series, every parcel left stores the highest parcel number left as the count and the sum of
  the parcels left as the total (Q26): 10 x 150 cancelled from parcel 8 reads 1/7 to 7/7, 7 charges totaling 1050.
  Parcels are never renumbered.
- A "This and future" edit leaves the amount of a later parcel already posted (paid ahead) as it is (Q25); "All
  installments" still reaches every parcel because it says so. A synchronized parcel is not skipped: upstream
  refuses an edit that would change its amount, before anything is written.

Only series created by Securo (with an ``installment_series_id`` and no synchronized parcel) are recomputed: a bank
reports its own count and total, and its duplicate check matches synchronized parcels on the count.
"""

import uuid
from collections.abc import Iterable
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction import Transaction

# The fields that make up a parcel's amount; a posted parcel keeps all of them together.
_AMOUNT_FIELDS = frozenset({"amount", "currency", "amount_primary", "fx_rate_used"})


def sibling_update(row: Transaction, scoped_update: dict[str, Any] | None, apply_to: str) -> dict[str, Any]:
    """What a parcel other than the one opened receives from a scoped edit."""
    update = scoped_update or {}
    # A synchronized parcel's amount is the bank's: upstream refuses the whole edit for it, and that stays.
    if apply_to == "future" and row.status == "posted" and row.source != "sync":
        return {key: value for key, value in update.items() if key not in _AMOUNT_FIELDS}
    return update


def series_ids(rows: Iterable[Transaction]) -> set[uuid.UUID]:
    return {row.installment_series_id for row in rows if row.installment_series_id is not None}


async def series_ids_for(
    session: AsyncSession, workspace_id: uuid.UUID, transaction_ids: list[uuid.UUID]
) -> set[uuid.UUID]:
    if not transaction_ids:
        return set()
    result = await session.execute(
        select(Transaction.installment_series_id).where(
            Transaction.workspace_id == workspace_id,
            Transaction.id.in_(transaction_ids),
            Transaction.installment_series_id.is_not(None),
        )
    )
    return {value for value in result.scalars().all() if value is not None}


async def resync_after_delete(
    session: AsyncSession, workspace_id: uuid.UUID, ids: set[uuid.UUID]
) -> None:
    """Store the count and total of each series from the parcels a delete left. Call after the delete is flushed."""
    for series_id in sorted(ids, key=str):
        result = await session.execute(
            select(Transaction).where(
                Transaction.workspace_id == workspace_id,
                Transaction.installment_series_id == series_id,
            )
        )
        rows = list(result.scalars().all())
        if not rows or any(row.source == "sync" for row in rows):
            continue
        numbers = [row.installment_number for row in rows if row.installment_number is not None]
        if not numbers:
            continue
        count = max(numbers)
        total = sum((row.amount for row in rows), Decimal("0"))
        for row in rows:
            row.total_installments = count
            row.installment_total_amount = total
