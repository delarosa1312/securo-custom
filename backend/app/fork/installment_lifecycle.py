"""F-007 (issue #10): an installment series stays true to its rows through its life.

- After a delete in a series (one parcel, a scope, a bulk delete, or the other leg of a transfer), every parcel left
  stores the highest parcel number left as the count and the sum of the parcels left as the total (Q26): 10 x 150
  cancelled from parcel 8 reads 1/7 to 7/7, 7 charges totaling 1050. Parcels are never renumbered.
- A "This and future" edit leaves a later parcel already posted (paid ahead) at its amount and its split across
  categories (Q25); its other fields still follow. "All installments" still reaches every parcel because it says so.
  An amount the user did not change is not sent to the other parcels at all (Q45, #27).
  A synchronized parcel is not skipped: upstream refuses an edit that would change its amount, before anything is
  written.

Only series created by Securo (with an ``installment_series_id``) that held no synchronized parcel before the delete
are recomputed: a bank reports its own count and total, and its duplicate check matches synchronized parcels on the
count.

- A "This and future" or "All installments" delete takes only the parcels still to come: pending, dated after today
  and not marked paid (#44, Q34). The same rule picks what the MCP cancellation of #33 takes. "This one" deletes the
  row asked for, whatever its state.
"""

import logging
import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.fork import installment_recognition
from app.models.transaction import Transaction

logger = logging.getLogger(__name__)

# The fields that make up a parcel's amount; a posted parcel keeps all of them together.
_AMOUNT_FIELDS = frozenset({"amount", "currency", "amount_primary", "fx_rate_used"})
# The ones an unchanged echo drops (Q45); the currency still travels, as upstream checks it on every parcel.
_ECHOED_AMOUNTS = frozenset({"amount", "amount_primary", "fx_rate_used"})


def _paid_ahead(row: Transaction, apply_to: str) -> bool:
    return apply_to == "future" and row.status == "posted" and row.source != "sync"


def sibling_update(row: Transaction, scoped_update: dict[str, Any] | None, apply_to: str) -> dict[str, Any]:
    """What a parcel other than the one opened receives from a scoped edit."""
    update = scoped_update or {}
    if _paid_ahead(row, apply_to):
        return {key: value for key, value in update.items() if key not in _AMOUNT_FIELDS}
    return update


def scoped_fields(anchor: Transaction, scoped_update: dict[str, Any]) -> dict[str, Any]:
    """What a scoped edit sends to the other parcels (Q45, #27): the edit dialog sends the opened row back whole, so
    an amount field equal to the opened parcel's own is an echo, not an edit, and is not sent. A purchase whose
    parcels differ (one paid off, one edited alone) keeps them on a rename with "All installments"; a typed new
    amount still reaches every parcel in the scope (Q25)."""
    return {
        key: value for key, value in scoped_update.items()
        if not (key in _ECHOED_AMOUNTS and value == getattr(anchor, key))
    }


def takes_new_split(row: Transaction, anchor_id: uuid.UUID, apply_to: str) -> bool:
    """Whether a new split across categories reaches this parcel; a paid-ahead parcel keeps its own."""
    return row.id == anchor_id or not _paid_ahead(row, apply_to)


# Why a parcel stays out of a scope delete (#44, Q34). Securo leaves every parcel after the first pending and nothing
# posts it when its date passes, so a pending parcel dated today or earlier may already be on a bill.
POSTED, PAID, PAST_DATED = "posted", "paid", "past_dated"
NOTHING_STILL_TO_COME = (
    "No installment still to come (pending, dated after today, not marked paid) in this range; "
    "delete one on its own with \"This one\""
)


def why_kept(row: Transaction, today: date) -> str | None:
    """Why a parcel is not one still to come (a code above), or None when it is."""
    if row.status != "pending":
        return POSTED
    if row.is_paid:
        return PAID
    if row.date <= today:
        return PAST_DATED
    return None


def still_to_come(rows: list[Transaction], today: date) -> list[Transaction]:
    return [row for row in rows if why_kept(row, today) is None]


def series_figures(rows: list[Transaction]) -> tuple[int, Decimal] | None:
    """The count and total a series stores from the parcels it has (Q26); None when no parcel is left."""
    numbers = [row.installment_number for row in rows if row.installment_number is not None]
    if not numbers:
        return None
    return max(numbers), sum((row.amount for row in rows), Decimal("0"))


async def series_to_resync(
    session: AsyncSession, workspace_id: uuid.UUID, transaction_ids: list[uuid.UUID]
) -> set[uuid.UUID]:
    """The series of these rows that hold no synchronized parcel. Call before the rows are deleted."""
    if not transaction_ids:
        return set()
    found = await session.execute(
        select(Transaction.installment_series_id).where(
            Transaction.workspace_id == workspace_id,
            Transaction.id.in_(transaction_ids),
            Transaction.installment_series_id.is_not(None),
        )
    )
    ids = {value for value in found.scalars().all() if value is not None}
    if not ids:
        return set()
    synced = await session.execute(
        select(Transaction.installment_series_id).where(
            Transaction.workspace_id == workspace_id,
            Transaction.installment_series_id.in_(ids),
            Transaction.source == "sync",
        )
    )
    left = ids - set(synced.scalars().all())
    # A series recognized from imported rows keeps the count and total the export named (#28), as a bank's does.
    return left - await installment_recognition.recognized_among(session, workspace_id, left)


async def resync_after_delete(
    session: AsyncSession, workspace_id: uuid.UUID, ids: set[uuid.UUID]
) -> None:
    """Store each series' count and total from the parcels left, in its own transaction.

    Runs after the delete is committed, so the delete never waits on or updates rows another request holds. The
    parcels are locked in parcel order (as upstream's scoped edits lock them), so two of these serialize and each
    reads what the other committed. If the database refuses (a deadlock with another series edit), the delete
    stands and the figures are fixed by the next delete or amount edit in that series.
    """
    try:
        for series_id in sorted(ids, key=str):
            result = await session.execute(
                select(Transaction)
                .where(
                    Transaction.workspace_id == workspace_id,
                    Transaction.installment_series_id == series_id,
                )
                .order_by(Transaction.installment_number, Transaction.id)
                .with_for_update()
                # The session keeps objects across commits: a parcel the delete kept must be read as now stored.
                .execution_options(populate_existing=True)
            )
            rows = list(result.scalars().all())
            figures = series_figures(rows)
            if figures is None or any(row.source == "sync" for row in rows):
                continue
            count, total = figures
            for row in rows:
                row.total_installments = count
                row.installment_total_amount = total
        await session.commit()
    except DBAPIError:
        await session.rollback()
        logger.warning("installment series count and total left for the next change", exc_info=True)
