"""#27: pay off the rest of an installment purchase in one action, for the REST route
(``app/fork/api/installment_payoff.py``) and the MCP tool (``mcp_server/tools/fork_installment_payoff.py``).

The parcel chosen (pending) carries the payment: it is posted with the amount paid and the date paid. The parcels
after it that are still to come (pending, dated after today, not marked paid: the #33/#44 rule, Q34) are removed.
A later parcel posted, marked paid or dated today or earlier stays, listed with the reason. Earlier parcels are not
touched. The count and total follow the parcels left (Q26): "Synthetic Desk" 5 x 100.00 paid off at 2/5 for 400.00
reads 2/2, 2 charges totaling 500.00.

Only purchases made in Securo (a series id, no bank parcel): a bank reports its own payoff. The writes are
upstream's: the screen's edit for the parcel (``update_transaction``) and its "Delete selected" for the parcels
removed (``bulk_delete_transactions``, which stores the count and total). Each commits on its own, so the edit runs
first; if the delete then fails, the edit is undone with another edit and the refusal is raised.
"""

import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.money import bounded_money
from app.fork import installment_lifecycle as installments
from app.fork import transaction_delete as deletion
from app.fork.transaction_delete_actions import _account_names, _row
from app.models.transaction import Transaction
from app.schemas.transaction import TransactionUpdate
from app.services import transaction_service

NOT_FOUND = deletion.NOT_FOUND
NOT_A_SECURO_SERIES = (
    "Only an installment purchase made in Securo can be paid off here; a bank reports its own payoff"
)
NOT_PENDING = "Only a pending installment can carry the payoff"
FUTURE_DATE = "The payoff date cannot be after today"
BEFORE_PURCHASE = "The payoff date cannot be before the purchase date"
CHANGED = "The installments changed since the preview; preview the payoff again"
# Codes of deletion.WARNINGS that keep a parcel out of a payoff, as they keep it out of a cancellation.
_PROTECTED = ("transfer_counterpart", "invoice_payment", "mortgage_breakdown", "recurring_occurrence")

# Why a later parcel stays, by installment_lifecycle.why_kept code; the screen shows its own words for the code.
_STAYS = {
    installments.POSTED: "Posted, so it stays.",
    installments.PAID: "Marked paid, so it stays. Delete it on its own if the payoff covers it too.",
    installments.PAST_DATED: (
        "Dated today or earlier, so it may already be on a bill. Delete it on its own if the payoff covers it too."
    ),
}


class PayoffRefused(ValueError):
    """A payoff this module will not write; the message says why."""


@dataclass
class PayoffPlan:
    anchor: Transaction
    series_id: uuid.UUID
    paid_on: date
    amount: Decimal
    default_amount: Decimal
    removed: list[Transaction]
    stays: list[Transaction] = field(default_factory=list)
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
    series = await deletion._series_rows(session, workspace_id, series_id, lock=lock)
    if any(row.source == "sync" for row in series):
        raise PayoffRefused(NOT_A_SECURO_SERIES)
    if anchor.status != "pending":
        raise PayoffRefused(NOT_PENDING)
    blocking = [code for code in (await deletion.warnings_for(session, [anchor])).get(anchor.id, []) if code in _PROTECTED]
    if blocking:
        raise PayoffRefused(f"{deletion.WARNINGS[blocking[0]]} Edit it on its own instead.")

    today = app_today()
    paid_on = paid_on or today
    if paid_on > today:
        raise PayoffRefused(FUTURE_DATE)
    if anchor.installment_purchase_date is not None and paid_on < anchor.installment_purchase_date:
        raise PayoffRefused(BEFORE_PURCHASE)

    later = [row for row in series if (row.installment_number or 0) > anchor.installment_number]
    removed = installments.still_to_come(later, today)
    warnings = await deletion.warnings_for(session, removed)
    for row in removed:
        codes = [code for code in warnings.get(row.id, []) if code in _PROTECTED]
        if codes:
            raise PayoffRefused(
                f"Installment {row.installment_number}: {deletion.WARNINGS[codes[0]]} Delete it on its own first."
            )
    default_amount = anchor.amount + sum((row.amount for row in removed), Decimal("0"))
    paid = bounded_money(amount if amount is not None else default_amount)  # MoneyOutOfRange: 422 on the route
    if paid <= 0:
        raise PayoffRefused("The amount paid must be positive")

    gone = {row.id for row in removed}
    left = [row for row in series if row.id not in gone]
    numbers = sorted(row.installment_number or 0 for row in left)
    total = sum((paid if row.id == anchor.id else row.amount for row in left), Decimal("0"))
    return PayoffPlan(
        anchor=anchor,
        series_id=series_id,
        paid_on=paid_on,
        amount=paid,
        default_amount=default_amount,
        removed=removed,
        stays=[row for row in later if row.id not in gone],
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
    return {
        "kind": "pay_off_installments",
        "payment": {
            **_row(anchor, accounts, [], None),
            "date": plan.paid_on.isoformat(),
            "amount": plan.amount,
            "status": "posted",
            "was": {"date": anchor.date.isoformat(), "amount": anchor.amount, "status": anchor.status},
        },
        "default_amount": plan.default_amount,
        "removed": [_row(row, accounts, [], None) for row in plan.removed],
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
            "amount": str(plan.amount),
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
    """Post the parcel with the payment and remove the parcels listed. ``transaction_ids`` are the parcels the
    preview listed as removed; when given, a different pick under the lock (a parcel paid or added meanwhile) is
    refused before anything is written. Raises ``PayoffRefused`` (or upstream's ``ValueError``)."""
    try:
        plan = await plan_payoff(session, workspace_id, transaction_id, paid_on=paid_on, amount=amount, lock=True)
        if transaction_ids is not None and {row.id for row in plan.removed} != set(transaction_ids):
            raise PayoffRefused(CHANGED)
        result = {**await describe(session, plan), "applied": True}
        removed = [row.id for row in plan.removed]
        series_id = plan.series_id
        was = {"amount": plan.anchor.amount, "date": plan.anchor.date, "status": plan.anchor.status}
        # Upstream's services read whole rows under their own lock; they must not get the objects loaded above.
        session.expunge_all()
        updated = await transaction_service.update_transaction(
            session, transaction_id, workspace_id, user_id,
            TransactionUpdate(amount=plan.amount, date=plan.paid_on, status="posted"),
        )
    except ValueError:
        await session.rollback()
        raise
    if updated is None:
        raise PayoffRefused(NOT_FOUND)
    if removed:
        try:
            session.expunge_all()
            # The edit's commit let the series go: pick again under the lock, so a parcel paid meanwhile stays.
            series = await deletion._series_rows(session, workspace_id, series_id, lock=True)
            chosen = set(removed)
            removed = [row.id for row in installments.still_to_come(series, app_today()) if row.id in chosen]
            if removed:
                await transaction_service.bulk_delete_transactions(session, workspace_id, removed)
            else:
                await session.commit()
        except Exception:
            await session.rollback()
            session.expunge_all()
            await transaction_service.update_transaction(
                session, transaction_id, workspace_id, user_id, TransactionUpdate.model_validate(was)
            )
            raise
    done = {str(value) for value in removed}
    result["removed"] = [row for row in result["removed"] if row["id"] in done]
    result["removed_ids"] = sorted(done)
    return result
