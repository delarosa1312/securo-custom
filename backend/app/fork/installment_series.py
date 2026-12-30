"""#26: one installment purchase read as one series, on the list route and in MCP.

``installments_of`` names any parcel; the series is its series id, or for a bank's parcels, which carry none, the
sync's fingerprint (`parcels_of`). A row that is not an installment is its own only parcel.
"""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction import Transaction
from app.services import transaction_service


def is_parcel(row: Transaction) -> bool:
    """Whether a row is one parcel of a purchase, a bank's included (they carry no series id)."""
    return (
        row.installment_number is not None
        and (row.total_installments or 0) > 1
        and (row.installment_series_id is not None or row.installment_purchase_date is not None)
    )


async def parcels_of(session: AsyncSession, workspace_id: uuid.UUID, row: Transaction) -> list[Transaction]:
    """Every parcel of ``row``'s purchase, for reading. A bank purchase has no identity of its own, so its parcels are
    matched by the sync's fingerprint: account, purchase date, count, total and type. Never for a write: upstream
    edits and deletes such a parcel on its own (two equal purchases on one day look the same)."""
    if row.installment_series_id is not None:
        return await transaction_service._get_series_transactions(session, workspace_id, row, "all")
    found = await session.execute(
        select(Transaction).where(
            Transaction.workspace_id == workspace_id,
            Transaction.account_id == row.account_id,
            Transaction.installment_purchase_date == row.installment_purchase_date,
            Transaction.total_installments == row.total_installments,
            Transaction.installment_series_id.is_(None),
            Transaction.type == row.type,
        ).order_by(Transaction.installment_number)
    )
    return [p for p in found.scalars().all() if p.installment_total_amount == row.installment_total_amount]


async def parcel_ids(
    session: AsyncSession, workspace_id: uuid.UUID, installments_of: uuid.UUID | None
) -> list[uuid.UUID] | None:
    """The ids to list for ``installments_of``, or None (no filter) when it is not given."""
    if installments_of is None:
        return None
    row = await session.scalar(
        select(Transaction).where(Transaction.id == installments_of, Transaction.workspace_id == workspace_id)
    )
    if row is None or not is_parcel(row):
        # Upstream lists every row for an empty list, so an id that is never listed stands in for "nothing".
        return [installments_of]
    return [parcel.id for parcel in await parcels_of(session, workspace_id, row)]


def installment_fields(row: Any) -> dict[str, Any]:
    """The installment fields MCP's list returns on every row (null on a row that is not a parcel)."""
    total = getattr(row, "installment_total_amount", None)
    purchased = getattr(row, "installment_purchase_date", None)
    series = getattr(row, "installment_series_id", None)
    return {
        "installment_number": getattr(row, "installment_number", None),
        "total_installments": getattr(row, "total_installments", None),
        "installment_total_amount": float(total) if total is not None else None,
        "installment_purchase_date": purchased.isoformat() if purchased else None,
        "installment_series_id": str(series) if series else None,
    }
