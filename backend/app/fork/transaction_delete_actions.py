"""#33 (D-020): preview and apply of a transaction delete and of an installment cancellation, shared by the REST
routes (`app/fork/api/transaction_delete.py`) and the MCP tools (`mcp_server/tools/fork_transaction_delete.py`).

Amounts stay ``Decimal`` here; each caller formats them its own way.
"""

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.fork import installment_lifecycle as installments
from app.fork import transaction_delete as deletion
from app.models.account import Account, account_shown_name
from app.models.transaction import Transaction
from app.services import transaction_service


async def _account_names(session: AsyncSession, rows: list[Transaction]) -> dict[uuid.UUID, str]:
    ids = {row.account_id for row in rows}
    found = await session.execute(select(Account.id, account_shown_name()).where(Account.id.in_(ids)))
    return {account_id: name for account_id, name in found.all()}


def _row(row: Transaction, accounts: dict[uuid.UUID, str], warnings: list[str], note: str | None) -> dict[str, Any]:
    """The codes go with the English texts so the in-app card can show them in the user's language."""
    out: dict[str, Any] = {
        "id": str(row.id),
        "date": row.date.isoformat(),
        "description": row.description,
        "amount": row.amount,
        "currency": row.currency,
        "type": row.type,
        "status": row.status,
        "account": accounts.get(row.account_id),
    }
    if row.installment_number is not None:
        out["parcel"] = f"{row.installment_number}/{row.total_installments}"
    if warnings:
        out["warnings"] = [deletion.WARNINGS[code] for code in warnings]
        out["warning_codes"] = list(warnings)
    if note:
        out["note"] = note
        out["note_code"] = installments.why_kept(row, app_today())
    return out


async def describe(session: AsyncSession, plan: deletion.DeletePlan, kind: str) -> dict[str, Any]:
    accounts = await _account_names(session, [*plan.deleted, *plan.kept])
    out: dict[str, Any] = {
        "kind": kind,
        "deleted": [_row(row, accounts, plan.warnings.get(row.id, []), None) for row in plan.deleted],
    }
    if plan.kept:
        out["kept"] = [_row(row, accounts, [], plan.held.get(row.id)) for row in plan.kept]
    if plan.after:
        out["series_after"] = [
            {
                "parcels": item.count, "total": item.total, "reads": f"{item.count} charges totaling {item.total}",
                "numbers": item.numbers,
            }
            for item in plan.after
        ]
    if kind == "cancel_installments":
        out["amount_cancelled"] = sum((row.amount for row in plan.deleted), Decimal("0"))
    return out


async def preview_delete(session: AsyncSession, workspace_id: uuid.UUID, transaction_id: uuid.UUID) -> dict[str, Any]:
    plan = await deletion.plan_delete(session, workspace_id, transaction_id)
    return {
        **await describe(session, plan, "delete_transaction"),
        "apply_endpoint": f"DELETE /api/transactions/{transaction_id}",
    }


async def apply_delete(session: AsyncSession, workspace_id: uuid.UUID, transaction_id: uuid.UUID) -> None:
    """Upstream's single delete. Raises ``DeleteRefused`` (not found) or ``ValueError`` (the service's refusal)."""
    # Upstream reads the row under its lock; emptying the identity map makes that read return what is stored now,
    # not a copy loaded by the preview (the session does not expire objects on commit).
    session.expunge_all()
    if not await transaction_service.delete_transaction(session, transaction_id, workspace_id, "this"):
        raise deletion.DeleteRefused(deletion.NOT_FOUND)


async def preview_scope(
    session: AsyncSession, workspace_id: uuid.UUID, transaction_id: uuid.UUID, apply_to: str
) -> dict[str, Any]:
    plan = await deletion.plan_scope(session, workspace_id, transaction_id, apply_to)
    return {
        **await describe(session, plan, "delete_scope"),
        "apply_endpoint": f"DELETE /api/transactions/{transaction_id}?apply_to={apply_to}",
    }


async def preview_cancel(
    session: AsyncSession, workspace_id: uuid.UUID, transaction_id: uuid.UUID, transaction_ids: list[uuid.UUID] | None
) -> dict[str, Any]:
    plan = await deletion.plan_cancel(session, workspace_id, transaction_id, transaction_ids)
    return {
        **await describe(session, plan, "cancel_installments"),
        "apply_endpoint": f"POST /api/transactions/{transaction_id}/cancel-installments",
        "apply_body": {"transaction_ids": [str(row.id) for row in plan.deleted]},
    }


async def apply_cancel(
    session: AsyncSession, workspace_id: uuid.UUID, transaction_id: uuid.UUID, transaction_ids: list[uuid.UUID] | None
) -> dict[str, Any]:
    """Pick the parcels again under the series lock and delete them; the result describes that pick, so a parcel
    posted since the preview is kept and not reported. Rolls back and raises on a refusal."""
    try:
        locked = await deletion.plan_cancel(session, workspace_id, transaction_id, transaction_ids, lock=True)
        targets = [row.id for row in locked.deleted]
        result = {
            **await describe(session, locked, "cancel_installments"),
            "applied": True,
            "deleted_ids": sorted(str(value) for value in targets),
        }
        # Upstream's service and the recompute read whole rows; they must not get the objects loaded above.
        session.expunge_all()
        await transaction_service.bulk_delete_transactions(session, workspace_id, targets)
    except (deletion.DeleteRefused, ValueError):
        await session.rollback()
        raise
    return result
