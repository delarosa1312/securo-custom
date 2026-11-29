"""#33 (D-020): what deleting transactions takes with it, and cancelling an installment purchase's pending parcels.

The writes are upstream's: one row through ``transaction_service.delete_transaction`` (the screen's delete), parcels
through ``bulk_delete_transactions`` (the screen's "Delete selected"). This module only reads, for a preview that
writes nothing, and for the cancellation picks the parcels under a lock so a parcel posted meanwhile is never taken.

A cancellation takes parcels of one series made by Securo that are still to come: pending, dated after today and not
marked paid. Securo creates every parcel after the first as pending and nothing posts them when their date passes,
so a pending parcel dated today or earlier may already be on a bill. A parcel whose deletion reaches beyond its own
row (a transfer leg, an invoice payment, a mortgage breakdown, a recurring match, a bank row) is refused too. Those
are deleted on their own, where the preview names what follows.

#44: the screen's "This and future" and "All installments" delete (upstream's ``delete_transaction`` with a scope)
follows the same rule for which parcels go (``installment_lifecycle.why_kept``); ``plan_scope`` previews it.
"""

import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.fork import installment_lifecycle as installments
from app.fork.models import RecurringOccurrence
from app.models.group_settlement import GroupSettlement
from app.models.invoice import InvoiceAllocation
from app.models.mortgage_payment_allocation import MORTGAGE_PRINCIPAL_SOURCE, MortgagePaymentAllocation
from app.models.reconciliation import ReconciliationSuggestion
from app.models.transaction import Transaction
from app.models.transaction_attachment import TransactionAttachment
from app.models.transaction_split import TransactionSplit
from app.services import transaction_service

NOT_FOUND = "Transaction not found"
MORTGAGE = "Remove the mortgage breakdown on its bank payment instead"
NOT_A_SERIES = (
    "Not a parcel of an installment purchase made in Securo; delete it on its own with propose_delete_transaction"
)
NOTHING_PENDING = "No parcel still to come (pending, dated after today, not marked paid) from this one on"
OTHER_WORKSPACE_LEG = "The other leg of this transfer is in another workspace; it cannot be deleted from here"
_ON_ITS_OWN = "Delete it on its own with propose_delete_transaction if it was cancelled too."
# The screen preview (#44) names no MCP tool.
_ON_ITS_OWN_SCREEN = "Delete it on its own if it was cancelled too."

# Side effects a preview names, by code. The ones in _PROTECTED keep a parcel out of a cancellation.
WARNINGS = {
    "transfer_counterpart": "The other leg of the transfer is deleted too.",
    "bank_connection": "From a bank connection: the bank may send it again on the next sync.",
    "invoice_payment": "Pays an invoice: the invoice's received amount drops and it is open again.",
    "mortgage_breakdown": "Carries a mortgage breakdown: the principal and interest split is removed with it.",
    "recurring_occurrence": "An occurrence of a recurring transaction: it reads as removed and is not recorded again.",
    "group_split": "Split with a group: the group's balances change.",
    "group_settlement": "Linked to a group settlement: the settlement stays, without the link.",
    "attachments": "Its attachments are deleted.",
    "reconciliation_suggestion": "Its open reconciliation suggestions are dropped.",
}
_PROTECTED = (
    "transfer_counterpart", "bank_connection", "invoice_payment", "mortgage_breakdown", "recurring_occurrence",
)


class DeleteRefused(ValueError):
    """A request this module will not turn into a delete; the message says why."""


@dataclass
class SeriesAfter:
    series_id: uuid.UUID
    count: int
    total: Decimal
    numbers: list[int] = field(default_factory=list)  # the parcels left, as the screen names them


@dataclass
class DeletePlan:
    target: Transaction
    deleted: list[Transaction]
    kept: list[Transaction] = field(default_factory=list)
    warnings: dict[uuid.UUID, list[str]] = field(default_factory=dict)
    after: list[SeriesAfter] = field(default_factory=list)
    # Kept parcels a cancellation left alone although pending, with the reason.
    held: dict[uuid.UUID, str] = field(default_factory=dict)


async def _row(session: AsyncSession, workspace_id: uuid.UUID, transaction_id: uuid.UUID) -> Transaction:
    # populate_existing: a second read in the same session (the apply after its preview) sees what other
    # requests committed meanwhile, not the objects the preview loaded.
    found = await session.execute(
        select(Transaction)
        .where(Transaction.id == transaction_id, Transaction.workspace_id == workspace_id)
        .execution_options(populate_existing=True)
    )
    row = found.scalar_one_or_none()
    if row is None:
        raise DeleteRefused(NOT_FOUND)
    return row


async def _counterparts(session: AsyncSession, workspace_id: uuid.UUID, rows: list[Transaction]) -> list[Transaction]:
    ids = {row.id for row in rows}
    pairs = {row.transfer_pair_id for row in rows if row.transfer_pair_id}
    if not pairs:
        return []
    # Upstream's delete finds the other leg by pair id alone; a leg outside this workspace is refused, not deleted.
    found = await session.execute(
        select(Transaction)
        .where(Transaction.transfer_pair_id.in_(pairs), Transaction.id.notin_(ids))
        .execution_options(populate_existing=True)
    )
    legs = list(found.scalars().all())
    if any(leg.workspace_id != workspace_id for leg in legs):
        raise DeleteRefused(OTHER_WORKSPACE_LEG)
    return legs


def _not_cancellable(row: Transaction, today: date, on_its_own: str = _ON_ITS_OWN) -> str | None:
    """Why a parcel is not one still to come (the screen's scope delete rule, #44), or None when it is."""
    why = installments.why_kept(row, today)
    if why == installments.POSTED:
        return (
            f"Parcel {row.installment_number} is posted; a cancellation takes pending parcels only "
            "(delete a posted one on its own with propose_delete_transaction)"
        )
    if why == installments.PAID:
        return f"Parcel {row.installment_number} is marked paid. {on_its_own}"
    if why == installments.PAST_DATED:
        return (
            f"Parcel {row.installment_number} is dated {row.date.isoformat()}, today or earlier, so it may already "
            f"be on a bill. {on_its_own}"
        )
    return None


async def _ids_with(session: AsyncSession, query) -> set[uuid.UUID]:
    return {value for value in (await session.execute(query)).scalars().all() if value is not None}


async def warnings_for(session: AsyncSession, rows: list[Transaction]) -> dict[uuid.UUID, list[str]]:
    """Each row's side effects beyond itself, as codes of ``WARNINGS``; rows with none are left out."""
    ids = [row.id for row in rows]
    if not ids:
        return {}
    invoice = await _ids_with(session, select(InvoiceAllocation.transaction_id).where(InvoiceAllocation.transaction_id.in_(ids)))
    mortgage = await _ids_with(
        session,
        select(MortgagePaymentAllocation.payment_transaction_id).where(
            MortgagePaymentAllocation.payment_transaction_id.in_(ids)
        ),
    )
    occurrence = await _ids_with(
        session, select(RecurringOccurrence.transaction_id).where(RecurringOccurrence.transaction_id.in_(ids))
    )
    split = await _ids_with(session, select(TransactionSplit.transaction_id).where(TransactionSplit.transaction_id.in_(ids)))
    settled = await _ids_with(
        session,
        select(GroupSettlement.transaction_id).where(GroupSettlement.transaction_id.in_(ids)),
    ) | await _ids_with(
        session,
        select(GroupSettlement.receiver_transaction_id).where(GroupSettlement.receiver_transaction_id.in_(ids)),
    )
    attached = await _ids_with(
        session,
        select(TransactionAttachment.transaction_id)
        .where(TransactionAttachment.transaction_id.in_(ids))
        .group_by(TransactionAttachment.transaction_id)
        .having(func.count() > 0),
    )
    suggested = await _ids_with(
        session,
        select(ReconciliationSuggestion.transaction_id).where(
            ReconciliationSuggestion.transaction_id.in_(ids), ReconciliationSuggestion.status == "pending"
        ),
    )
    out: dict[uuid.UUID, list[str]] = {}
    for row in rows:
        codes = [
            code
            for code, hit in (
                ("transfer_counterpart", row.transfer_pair_id is not None),
                ("bank_connection", row.source == "sync"),
                ("invoice_payment", row.id in invoice),
                ("mortgage_breakdown", row.id in mortgage),
                ("recurring_occurrence", row.recurring_transaction_id is not None or row.id in occurrence),
                ("group_split", row.id in split),
                ("group_settlement", row.id in settled),
                ("attachments", row.id in attached),
                ("reconciliation_suggestion", row.id in suggested),
            )
            if hit
        ]
        if codes:
            out[row.id] = codes
    return out


async def _series_rows(
    session: AsyncSession, workspace_id: uuid.UUID, series_id: uuid.UUID, *, lock: bool = False
) -> list[Transaction]:
    # Parcel order, as resync_after_delete and upstream's scoped edits lock them.
    query = (
        select(Transaction)
        .where(Transaction.workspace_id == workspace_id, Transaction.installment_series_id == series_id)
        .order_by(Transaction.installment_number, Transaction.id)
        .execution_options(populate_existing=True)
    )
    if lock:
        query = query.with_for_update()
    return list((await session.execute(query)).scalars().all())


async def _after(
    session: AsyncSession, workspace_id: uuid.UUID, deleted: list[Transaction]
) -> list[SeriesAfter]:
    """What each series touched will store once these rows are gone (the F-007 rule, Q26)."""
    gone = {row.id for row in deleted}
    out = []
    for series_id in sorted(await installments.series_to_resync(session, workspace_id, list(gone)), key=str):
        left = [row for row in await _series_rows(session, workspace_id, series_id) if row.id not in gone]
        figures = installments.series_figures(left)
        if figures is not None:
            out.append(SeriesAfter(series_id, *figures, numbers=sorted(row.installment_number or 0 for row in left)))
    return out


async def plan_delete(session: AsyncSession, workspace_id: uuid.UUID, transaction_id: uuid.UUID) -> DeletePlan:
    """Deleting one row as the screen does: the row, its transfer leg, and what follows. Reads only."""
    row = await _row(session, workspace_id, transaction_id)
    if row.source == MORTGAGE_PRINCIPAL_SOURCE:
        raise DeleteRefused(MORTGAGE)
    deleted = [row, *await _counterparts(session, workspace_id, [row])]
    return DeletePlan(
        target=row,
        deleted=deleted,
        warnings=await warnings_for(session, deleted),
        after=await _after(session, workspace_id, deleted),
    )


async def plan_scope(
    session: AsyncSession, workspace_id: uuid.UUID, transaction_id: uuid.UUID, apply_to: str
) -> DeletePlan:
    """What ``DELETE /api/transactions/{id}?apply_to=future|all`` removes (#44): the parcels still to come in the
    range and their transfer legs; the parcels of the range that stay. Reads only; the delete picks again under its
    lock, so a parcel paid meanwhile is kept. A row outside a series is deleted on its own, as upstream does."""
    anchor = await _row(session, workspace_id, transaction_id)
    if not transaction_service._is_installment(anchor):
        return await plan_delete(session, workspace_id, transaction_id)
    rows = await transaction_service._get_series_transactions(session, workspace_id, anchor, apply_to)
    today = app_today()
    targets = installments.still_to_come(rows, today)
    if not targets:
        raise DeleteRefused(installments.NOTHING_STILL_TO_COME)
    if any(row.source == MORTGAGE_PRINCIPAL_SOURCE for row in targets):
        raise DeleteRefused(MORTGAGE)
    deleted = [*targets, *await _counterparts(session, workspace_id, targets)]
    # A kept parcel that is a deleted parcel's transfer leg goes with it, so it is listed once, as deleted.
    gone = {row.id for row in deleted}
    kept = [row for row in rows if row.id not in gone]
    held = {
        row.id: reason
        for row in kept
        if row.status == "pending" and (reason := _not_cancellable(row, today, _ON_ITS_OWN_SCREEN)) is not None
    }
    return DeletePlan(
        target=anchor,
        deleted=deleted,
        kept=kept,
        warnings=await warnings_for(session, deleted),
        after=await _after(session, workspace_id, deleted),
        held=held,
    )


async def plan_cancel(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    transaction_id: uuid.UUID,
    transaction_ids: list[uuid.UUID] | None = None,
    *,
    lock: bool = False,
) -> DeletePlan:
    """Pending parcels of the series ``transaction_id`` belongs to: from its parcel on, or exactly
    ``transaction_ids``. With ``lock`` the series stays locked until the caller's transaction ends."""
    anchor = await _row(session, workspace_id, transaction_id)
    if anchor.installment_series_id is None or anchor.installment_number is None:
        raise DeleteRefused(NOT_A_SERIES)
    series = await _series_rows(session, workspace_id, anchor.installment_series_id, lock=lock)
    by_id = {row.id: row for row in series}
    today = app_today()
    held: dict[uuid.UUID, str] = {}
    if transaction_ids is None:
        targets = []
        for row in series:
            if (row.installment_number or 0) < anchor.installment_number:
                continue
            reason = _not_cancellable(row, today)
            if reason is None:
                targets.append(row)
            elif row.status == "pending":
                held[row.id] = reason
        if not targets:
            raise DeleteRefused(NOTHING_PENDING)
    else:
        targets = []
        for tx_id in dict.fromkeys(transaction_ids):
            row = by_id.get(tx_id)
            if row is None:
                raise DeleteRefused(f"{tx_id} is not a parcel of this purchase")
            reason = _not_cancellable(row, today)
            if reason is not None:
                raise DeleteRefused(reason)
            targets.append(row)
        if not targets:
            raise DeleteRefused(NOTHING_PENDING)
    warnings = await warnings_for(session, targets)
    for row in targets:
        blocking = [code for code in warnings.get(row.id, []) if code in _PROTECTED]
        if blocking:
            raise DeleteRefused(
                f"Parcel {row.installment_number}: {WARNINGS[blocking[0]]} Delete it on its own with "
                "propose_delete_transaction"
            )
    chosen = {row.id for row in targets}
    return DeletePlan(
        target=anchor,
        deleted=targets,
        kept=[row for row in series if row.id not in chosen],
        warnings=warnings,
        after=await _after(session, workspace_id, targets),
        held=held,
    )

