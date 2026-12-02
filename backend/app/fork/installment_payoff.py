"""#27: pay off the rest of an installment purchase in one action, for the REST route
(``app/fork/api/installment_payoff.py``) and the MCP tool (``mcp_server/tools/fork_installment_payoff.py``).

The parcel chosen (one still to come, Q46) carries the payment: it is posted with the amount paid and the date paid. The parcels
after it that are still to come (pending, dated after today, not marked paid: the #33/#44 rule, Q34) are removed.
A later parcel posted, marked paid or dated today or earlier stays, listed with the reason. Earlier parcels are not
touched. The count and total follow the parcels left (Q26): "Synthetic Desk" 5 x 100.00 paid off at 2/5 for 400.00
reads 2/2, 2 charges totaling 500.00 (a series recognized from imported rows, #28, also counts its parcels never imported
before the paid one). A split with a group or across categories follows the amount paid (equal and
percent shares as they are, exact ones scaled).

Only purchases made in Securo (a series id, no bank parcel): a bank reports its own payoff. The writes are
upstream's: the screen's edit for the parcel (``update_transaction``) and its "Delete selected" for the parcels
removed (``bulk_delete_transactions``, which stores the count and total). Both run in one database transaction
under the series lock (``_one_transaction``), so a payoff is written whole or not at all.
"""

import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.money import MoneyOutOfRange, bounded_money
from app.fork import deferred_files
from app.fork import installment_lifecycle as installments
from app.fork import installment_recognition
from app.fork import transaction_delete as deletion
from app.fork.transaction_delete_actions import _account_names, _row
from app.models.transaction import Transaction
from app.models.transaction_category_line import TransactionCategoryLine
from app.models.transaction_split import TransactionSplit
from app.schemas.transaction import TransactionUpdate
from app.schemas.transaction_category_line import TransactionCategoryLineInput, TransactionCategoryLinesInput
from app.schemas.transaction_split import TransactionSplitInput, TransactionSplitsInput
from app.services import transaction_service

NOT_FOUND = deletion.NOT_FOUND
NOT_A_SECURO_SERIES = (
    "Only an installment purchase made in Securo can be paid off here; a bank reports its own payoff"
)
NOT_PENDING = "Only a pending installment can carry the payoff"
FUTURE_DATE = "The payoff date cannot be after today"
BEFORE_PURCHASE = "The payoff date cannot be before the purchase date"
CHANGED = "The installments changed since the preview; preview the payoff again"
IDS_REQUIRED = "Send transaction_ids as the preview's apply_body lists them"
ABORTED = "The installments changed while paying off; nothing was saved, try again"
# Codes of deletion.WARNINGS that keep a parcel out of a payoff, as they keep it out of a cancellation.
_PROTECTED = ("transfer_counterpart", "invoice_payment", "mortgage_breakdown", "recurring_occurrence")
# What the payment row's own warnings may say: its group shares follow the amount paid.
_ON_THE_PAYMENT = ("group_split",)
CENTS = Decimal("0.01")

# Why a later parcel stays, by installment_lifecycle.why_kept code; the screen shows its own words for the code.
_STAYS = {
    installments.POSTED: "Posted, so it stays.",
    installments.PAID: "Marked paid, so it stays. Delete it on its own if the payoff covers it too.",
    installments.PAST_DATED: (
        "Dated today or earlier, so it may already be on a bill. Delete it on its own if the payoff covers it too."
    ),
}


# Why the chosen parcel cannot carry the payoff (Q46), by installment_lifecycle.why_kept code.
_NOT_FROM_HERE = {
    installments.PAST_DATED: "Dated today or earlier, so it may already be on a bill",
    installments.PAID: "Marked paid",
}


class PayoffRefused(ValueError):
    """A payoff this module will not write; the message says why."""


class _Aborted(Exception):
    """An upstream service asked for a rollback in the middle of a payoff."""


@dataclass
class PayoffPlan:
    anchor: Transaction
    series_id: uuid.UUID
    paid_on: date
    amount: Decimal
    default_amount: Decimal
    removed: list[Transaction]
    stays: list[Transaction] = field(default_factory=list)
    warnings: dict[uuid.UUID, list[str]] = field(default_factory=dict)
    count_after: int = 0
    total_after: Decimal = Decimal("0")
    numbers_after: list[int] = field(default_factory=list)


async def plan_payoff(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    transaction_id: uuid.UUID,
    *,
    paid_on: date | None = None,
    amount: Decimal | None = None,
    lock: bool = False,
) -> PayoffPlan:
    """What paying off from this parcel writes. Reads only; with ``lock`` the series stays locked until the
    caller's transaction ends."""
    try:
        anchor = await deletion._row(session, workspace_id, transaction_id)
    except deletion.DeleteRefused as exc:
        raise PayoffRefused(str(exc)) from exc
    series_id = anchor.installment_series_id
    if series_id is None or anchor.installment_number is None:
        raise PayoffRefused(NOT_A_SECURO_SERIES)
    # Read again under the lock (populate_existing): a request that held it may have posted or removed the parcel.
    series = await deletion._series_rows(session, workspace_id, series_id, lock=lock)
    if anchor.id not in {row.id for row in series}:
        raise PayoffRefused(NOT_FOUND)
    if any(row.source == "sync" for row in series):
        raise PayoffRefused(NOT_A_SECURO_SERIES)
    if anchor.status != "pending":
        raise PayoffRefused(NOT_PENDING)
    today = app_today()
    later = [row for row in series if (row.installment_number or 0) > anchor.installment_number]
    # Q46: only from a parcel still to come; one dated today or earlier may already be on a bill.
    why = installments.why_kept(anchor, today)
    if why is not None:
        following = installments.still_to_come(later, today)
        where = (
            f"pay off from {following[0].installment_number}/{following[0].total_installments}" if following
            else "no installment after it is still to come"
        )
        raise PayoffRefused(f"{_NOT_FROM_HERE[why]}; {where}")

    paid_on = paid_on or today
    if paid_on > today:
        raise PayoffRefused(FUTURE_DATE)
    if anchor.installment_purchase_date is not None and paid_on < anchor.installment_purchase_date:
        raise PayoffRefused(BEFORE_PURCHASE)

    removed = installments.still_to_come(later, today)
    warnings = await deletion.warnings_for(session, [anchor, *removed])
    for row in [anchor, *removed]:
        codes = [code for code in warnings.get(row.id, []) if code in _PROTECTED]
        if codes and row.id == anchor.id:
            raise PayoffRefused(f"{deletion.WARNINGS[codes[0]]} Edit it on its own instead.")
        if codes:
            raise PayoffRefused(
                f"Installment {row.installment_number}: {deletion.WARNINGS[codes[0]]} Delete it on its own first."
            )
    default_amount = anchor.amount + sum((row.amount for row in removed), Decimal("0"))
    try:
        paid = bounded_money(amount if amount is not None else default_amount)
    except ValueError as exc:
        raise MoneyOutOfRange(str(exc)) from exc

    gone = {row.id for row in removed}
    left = [row for row in series if row.id not in gone]
    numbers = sorted(row.installment_number or 0 for row in left)
    total = sum((paid if row.id == anchor.id else row.amount for row in left), Decimal("0"))
    if anchor.installment_total_amount is not None and await installment_recognition.keeps_own_figures(
        session, workspace_id, series_id
    ):
        total += _never_imported(series, anchor.installment_total_amount, max(numbers))
    return PayoffPlan(
        anchor=anchor,
        series_id=series_id,
        paid_on=paid_on,
        amount=paid,
        default_amount=default_amount,
        removed=removed,
        stays=[row for row in later if row.id not in gone],
        warnings=warnings,
        count_after=max(numbers),
        total_after=total,
        numbers_after=numbers,
    )


async def describe(session: AsyncSession, plan: PayoffPlan) -> dict[str, Any]:
    """The preview, amounts as ``Decimal``; ``apply_body`` is what the apply must send back."""
    accounts = await _account_names(session, [plan.anchor, *plan.removed, *plan.stays])
    today = app_today()
    anchor = plan.anchor
    stays = []
    for row in plan.stays:
        code = installments.why_kept(row, today)
        stays.append({**_row(row, accounts, [], _STAYS.get(code or "")), "note_code": code})
    on_payment = [code for code in plan.warnings.get(anchor.id, []) if code in _ON_THE_PAYMENT]
    return {
        "kind": "pay_off_installments",
        "payment": {
            **_row(anchor, accounts, on_payment, None),
            "date": plan.paid_on.isoformat(),
            "amount": plan.amount,
            "status": "posted",
            "was": {"date": anchor.date.isoformat(), "amount": anchor.amount, "status": anchor.status},
        },
        "default_amount": plan.default_amount,
        "removed": [_row(row, accounts, plan.warnings.get(row.id, []), None) for row in plan.removed],
        "kept": stays,
        "series_after": {
            "parcels": plan.count_after,
            "total": plan.total_after,
            "reads": f"{plan.count_after} charges totaling {plan.total_after}",
            "numbers": plan.numbers_after,
        },
        "apply_endpoint": f"POST /api/transactions/{anchor.id}/pay-off",
        "apply_body": {
            "paid_on": plan.paid_on.isoformat(),
            "amount": plan.amount,
            "transaction_ids": [str(row.id) for row in plan.removed],
        },
    }


async def preview_payoff(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    transaction_id: uuid.UUID,
    *,
    paid_on: date | None = None,
    amount: Decimal | None = None,
) -> dict[str, Any]:
    plan = await plan_payoff(session, workspace_id, transaction_id, paid_on=paid_on, amount=amount)
    return await describe(session, plan)


def _scaled(parts: list[Decimal], old: Decimal, new: Decimal) -> list[Decimal]:
    """Exact shares scaled to the amount paid; when they added up to the old amount the largest takes the cents
    left, so they add up to the new one."""
    out = [(part * new / old).quantize(CENTS, rounding=ROUND_HALF_UP) for part in parts]
    if out and sum(parts, Decimal("0")) == old:
        largest = max(range(len(parts)), key=lambda index: parts[index])
        out[largest] += new - sum(out, Decimal("0"))
    return out


async def _shares(session: AsyncSession, anchor: Transaction, paid: Decimal) -> dict[str, Any]:
    """The parcel's group split and category split for the amount paid; upstream keeps fixed shares at the old
    amount unless they are sent, and refuses a new amount on a category split without its lines."""
    out: dict[str, Any] = {}
    splits = list((await session.execute(
        select(TransactionSplit).where(TransactionSplit.transaction_id == anchor.id).order_by(TransactionSplit.id)
    )).scalars().all())
    if splits:
        kind = splits[0].share_type
        amounts = _scaled([row.share_amount for row in splits], anchor.amount, paid) if kind == "exact" else []
        out["splits"] = TransactionSplitsInput.model_validate({
            "share_type": kind,
            "splits": [
                TransactionSplitInput(
                    group_member_id=row.group_member_id, notes=row.notes,
                    share_amount=amounts[index] if kind == "exact" else None,
                    share_pct=row.share_pct if kind == "percent" else None,
                )
                for index, row in enumerate(splits)
            ],
        })
    lines = list((await session.execute(
        select(TransactionCategoryLine)
        .where(TransactionCategoryLine.transaction_id == anchor.id)
        .order_by(TransactionCategoryLine.position)
    )).scalars().all())
    if lines:
        kind = lines[0].share_type
        amounts = _scaled([row.amount for row in lines], anchor.amount, paid) if kind == "exact" else []
        out["category_lines"] = TransactionCategoryLinesInput.model_validate({
            "share_type": kind,
            "lines": [
                TransactionCategoryLineInput(
                    category_id=row.category_id, notes=row.notes,
                    amount=amounts[index] if kind == "exact" else None,
                    share_pct=row.share_pct if kind == "percent" else None,
                )
                for index, row in enumerate(lines)
            ],
        })
    return out


@asynccontextmanager
async def _one_transaction(session: AsyncSession) -> AsyncGenerator[None]:
    """Upstream's services commit after each step; here their commits only flush, so the series lock holds and the
    caller commits once. A rollback asked for inside (a database error in the count and total) aborts the payoff."""

    async def _abort() -> None:
        raise _Aborted

    session.commit = session.flush  # type: ignore[method-assign]
    session.rollback = _abort  # type: ignore[method-assign]
    try:
        yield
    finally:
        del session.commit
        del session.rollback


def _never_imported(series: list[Transaction], stored_total: Decimal, count_after: int) -> Decimal:
    """#28: what the parcels never imported up to ``count_after`` add to a recognized series' total, each at the share
    of the stored total that recognition gave the missing parcels (the last parcel's amount, unless edited since)."""
    stored_count = series[0].total_installments or 0
    held = {row.installment_number for row in series}
    missing = [n for n in range(1, stored_count + 1) if n not in held]
    if not missing:
        return Decimal("0")
    estimate = stored_total - sum((row.amount for row in series), Decimal("0"))
    kept = sum(1 for n in missing if n <= count_after)
    return (estimate * kept / len(missing)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


async def _store_figures(session: AsyncSession, workspace_id: uuid.UUID, plan: PayoffPlan) -> None:
    rows = await deletion._series_rows(session, workspace_id, plan.series_id, lock=True)
    for row in rows:
        row.total_installments = plan.count_after
        row.installment_total_amount = plan.total_after
    await session.flush()


async def apply_payoff(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    transaction_id: uuid.UUID,
    *,
    paid_on: date | None,
    amount: Decimal | None,
    transaction_ids: list[uuid.UUID] | None,
) -> dict[str, Any]:
    """Post the parcel with the payment and remove the parcels listed, in one transaction. ``transaction_ids`` are
    the parcels the preview listed as removed; when given, a different pick under the lock (a parcel paid, removed
    or added meanwhile) is refused. Raises ``PayoffRefused``, ``MoneyOutOfRange`` or upstream's ``ValueError``."""
    try:
        async with deferred_files.deferred() as files, _one_transaction(session):
            plan = await plan_payoff(session, workspace_id, transaction_id, paid_on=paid_on, amount=amount, lock=True)
            if transaction_ids is not None and {row.id for row in plan.removed} != set(transaction_ids):
                raise PayoffRefused(CHANGED)
            result = {**await describe(session, plan), "applied": True}
            removed = [row.id for row in plan.removed]
            shares = await _shares(session, plan.anchor, plan.amount)
            # Upstream's services read whole rows under the lock this transaction holds; not the objects above.
            session.expunge_all()
            updated = await transaction_service.update_transaction(
                session, transaction_id, workspace_id, user_id,
                TransactionUpdate.model_validate(
                    {"amount": plan.amount, "date": plan.paid_on, "status": "posted", **shares}
                ),
            )
            if updated is None:
                raise PayoffRefused(NOT_FOUND)
            if removed:
                session.expunge_all()
                await transaction_service.bulk_delete_transactions(session, workspace_id, removed)
            if await installment_recognition.keeps_own_figures(session, workspace_id, plan.series_id):
                # #28: the resyncs leave a recognized series alone, so the payoff stores its figures itself.
                await _store_figures(session, workspace_id, plan)
        await session.commit()
        # Only now: until the commit, an abort brings the removed parcels back, and their files with them.
        await deferred_files.delete_files(files)
    except _Aborted:
        await session.rollback()
        raise PayoffRefused(ABORTED) from None
    except BaseException:
        await session.rollback()
        raise
    result["removed_ids"] = sorted(str(value) for value in removed)
    return result
