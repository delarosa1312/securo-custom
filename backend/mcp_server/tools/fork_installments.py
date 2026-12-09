"""Fork #26 MCP tools: create an installment purchase, edit it with the screen's scopes, confirm a pending parcel.

Proposals as everywhere else: the first call previews and writes nothing, ``apply=true`` from an external client
after the user confirms runs upstream's own service (the one behind ``POST /api/transactions/installments``,
``PATCH /api/transactions/{id}`` with ``apply_to``, ``POST /api/transactions/{id}/post-today``). Deleting or
cancelling parcels is #33's (``fork_transaction_delete``). Listing a purchase is ``list_transactions`` with
``installments_of``.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from pydantic import ValidationError
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.currency import UnsupportedCurrency
from app.core.money import MoneyOutOfRange, bounded_money
from app.fork import installment_lifecycle as lifecycle
from app.fork import repeat_guard
from app.models.account import Account
from app.models.bank_connection import BankConnection
from app.models.transaction import Transaction
from app.schemas.transaction import InstallmentSeriesCreate, TransactionCreate, TransactionUpdate
from app.services import transaction_service
from app.services.recurring_transaction_service import _advance_date
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import parse_date, parse_uuid, resolve_workspace_id
from mcp_server.tools.proposals import _APPLY_FIELD, _PROPOSAL_PREFACE, NOTES_MAX_LENGTH, _can_apply

_ID = {"type": "string", "format": "uuid"}
_FREQUENCIES = ["monthly", "quarterly", "semiannual", "weekly", "biweekly", "yearly"]
_SCOPES = {"this": "this", "future": "future", "this_and_future": "future", "all": "all"}
NOT_FOUND = "transaction not found"
NOT_A_PARCEL = "this transaction is not part of an installment purchase; use propose_update_transaction"
_SYNCED = "Cannot change amount or date on a synchronized transaction"
# Upstream finds a bank purchase's other parcels by account, purchase date and count only, so a scoped edit could
# reach another purchase made the same day; the screen edits these one at a time too.
BANK_ONE_AT_A_TIME = "A parcel from a bank is edited on its own; use apply_to='this'"
SPLIT_SIBLING = "An installment in this series is split across categories; edit it on its own"


def _uuid(value: Any) -> uuid.UUID | None:
    try:
        return parse_uuid(value)
    except (ValueError, TypeError, AttributeError):
        return None


def _money(value: Decimal | None) -> float | None:
    return float(value) if value is not None else None


def _parcel(row: Transaction) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "parcel": f"{row.installment_number}/{row.total_installments}",
        "date": row.date.isoformat(),
        "description": row.description,
        "amount": _money(row.amount),
        "currency": row.currency,
        "status": row.status,
    }


def _errors(exc: ValidationError) -> str:
    return "; ".join(str(err.get("msg", err)) for err in exc.errors())


async def _account(session: AsyncSession, ws_id: uuid.UUID, account_id: uuid.UUID) -> Account | None:
    found = await session.execute(
        select(Account)
        .outerjoin(BankConnection)
        .where(Account.id == account_id, or_(Account.workspace_id == ws_id, BankConnection.workspace_id == ws_id))
    )
    return found.scalar_one_or_none()


@tool(
    name="propose_create_installments",
    description=_PROPOSAL_PREFACE
    + (
        "Build a preview for an installment purchase: one row per parcel, as the screen's 'Repeat as "
        "installments' makes it (e.g. a laptop in 10 x 150.00 on a card). amount is ONE parcel's amount; "
        "date is the first parcel's date, each later parcel one period later. The first parcel is posted "
        "unless first_installment_status='pending'; the others are pending. The preview lists every parcel "
        "and, like propose_create_transaction, a first parcel already recorded (already_recorded) or alike "
        "within 3 days (similar_recorded); an exact one is refused on apply unless allow_duplicate=true."
    ),
    parameters={
        "type": "object",
        "properties": {
            "account_id": _ID,
            "description": {"type": "string", "minLength": 1, "maxLength": 500},
            "amount": {"type": "number", "exclusiveMinimum": 0, "description": "One parcel's amount, positive"},
            "installments": {"type": "integer", "minimum": 2, "maximum": 360},
            "date": {"type": "string", "format": "date", "description": "The first parcel's date"},
            "type": {"type": "string", "enum": ["debit", "credit"], "default": "debit"},
            "category_id": _ID,
            "payee_id": _ID,
            "notes": {"type": "string", "maxLength": NOTES_MAX_LENGTH},
            "frequency": {"type": "string", "enum": _FREQUENCIES, "default": "monthly"},
            "first_installment_status": {"type": "string", "enum": ["posted", "pending"], "default": "posted"},
            "allow_duplicate": {"type": "boolean", "default": False, "description": "Applies only with `apply=true`. Adds the purchase although the preview lists an exact repeat of its first parcel."},
            "apply": _APPLY_FIELD,
        },
        "required": ["account_id", "description", "amount", "installments", "date"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "transactions"],
)
async def propose_create_installments(
    *,
    session: AsyncSession,
    ctx: CallContext,
    account_id: str,
    description: str,
    amount: float,
    installments: int,
    date: str,
    type: str = "debit",
    category_id: str | None = None,
    payee_id: str | None = None,
    notes: str | None = None,
    frequency: str = "monthly",
    first_installment_status: str = "posted",
    allow_duplicate: bool = False,
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    if type not in ("debit", "credit"):
        return {"error": "type must be 'debit' or 'credit'"}
    if not description.strip():
        return {"error": "description cannot be empty"}
    acc_id, cat_id, payee = _uuid(account_id), _uuid(category_id), _uuid(payee_id)
    if acc_id is None or (category_id and cat_id is None) or (payee_id and payee is None):
        return {"error": "invalid id"}
    try:
        first = parse_date(date)
    except (TypeError, ValueError):
        first = None
    if first is None:
        return {"error": "invalid date"}
    acc = await _account(session, ws_id, acc_id)
    if acc is None:
        return {"error": "account not found"}
    try:
        data = InstallmentSeriesCreate.model_validate({
            "base": TransactionCreate(
                account_id=acc.id, description=description.strip(), amount=Decimal(str(amount)), date=first,
                type=type, category_id=cat_id, payee_id=payee, notes=(notes or "").strip() or None,
            ),
            "installments": installments,
            "frequency": frequency,
            "first_installment_status": first_installment_status,
        })
        await transaction_service._ensure_category_in_workspace(session, ws_id, cat_id)
        await transaction_service._ensure_payee_in_workspace(session, ws_id, payee)
    except ValidationError as exc:
        return {"error": _errors(exc)}
    except (ValueError, MoneyOutOfRange) as exc:
        return {"error": str(exc)}

    base = data.base
    parcels: list[dict[str, Any]] = []
    on = first
    for number in range(1, installments + 1):
        if number > 1:
            on = _advance_date(on, frequency, intended_day=first.day)
        parcels.append({
            "parcel": f"{number}/{installments}",
            "date": on.isoformat(),
            "amount": _money(base.amount),
            "status": first_installment_status if number == 1 else "pending",
        })
    preview: dict[str, Any] = {
        "kind": "create_installments",
        "account": {"id": str(acc.id), "name": acc.name},
        "description": base.description,
        "type": base.type,
        "currency": acc.currency,
        "parcels": parcels,
        "total": _money(base.amount * installments),
        "apply_endpoint": "POST /api/transactions/installments",
    }
    repeats = await repeat_guard.find_repeats(
        session, ws_id, account_id=acc.id, type_=base.type, amount=base.amount, currency=acc.currency, on=first,
        description=base.description,
    )
    preview.update(repeat_guard.preview_fields(repeats))
    if not _can_apply(ctx, apply is True):
        return preview
    if not allow_duplicate and (refused := repeat_guard.refusal(repeats)):
        return {**preview, "error": refused}
    try:
        created = await transaction_service.create_installment_series(session, ws_id, ctx.user_id, data)
    except (ValueError, UnsupportedCurrency, MoneyOutOfRange) as exc:
        return {**preview, "error": str(exc)}
    return {**preview, "applied": True, "created_ids": [str(row.id) for row in created]}


@tool(
    name="propose_update_installments",
    description=_PROPOSAL_PREFACE
    + (
        "Build a preview for editing an installment purchase with the screen's scopes: apply_to='this' (this "
        "parcel only), 'future' (this one and the later ones) or 'all' (every parcel). transaction_id is a "
        "parcel. Description, amount (each parcel's), category, payee and notes can change; dates and status "
        "stay per parcel (propose_update_transaction or propose_post_installment). With 'future' a later "
        "parcel already posted keeps its amount; its other fields follow. A parcel from a bank is edited on its "
        "own (apply_to='this') and its amount cannot change. The preview lists each parcel that changes and the purchase's total after."
    ),
    parameters={
        "type": "object",
        "properties": {
            "transaction_id": _ID,
            "apply_to": {"type": "string", "enum": ["this", "future", "all"]},
            "description": {"type": "string", "minLength": 1, "maxLength": 500},
            "amount": {"type": "number", "exclusiveMinimum": 0, "description": "Each parcel's new amount"},
            "category_id": _ID,
            "payee_id": _ID,
            "notes": {"type": "string", "maxLength": NOTES_MAX_LENGTH, "description": "An empty string clears it"},
            "apply": _APPLY_FIELD,
        },
        "required": ["transaction_id", "apply_to"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "transactions"],
)
async def propose_update_installments(
    *,
    session: AsyncSession,
    ctx: CallContext,
    transaction_id: str,
    apply_to: str,
    description: str | None = None,
    amount: float | None = None,
    category_id: str | None = None,
    payee_id: str | None = None,
    notes: str | None = None,
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    scope = _SCOPES.get(apply_to)
    if scope is None:
        return {"error": "apply_to must be 'this', 'future' or 'all'"}
    tx_id = _uuid(transaction_id)
    tx = await transaction_service.get_transaction(session, tx_id, ws_id) if tx_id else None
    if tx is None:
        return {"error": NOT_FOUND}
    if not transaction_service._is_installment(tx):
        return {"error": NOT_A_PARCEL}
    if scope != "this" and tx.installment_series_id is None:
        return {"error": BANK_ONE_AT_A_TIME}

    changes: dict[str, Any] = {}
    if description is not None:
        if not description.strip():
            return {"error": "description cannot be empty"}
        changes["description"] = description.strip()
    if notes is not None:
        changes["notes"] = notes.strip() or None
    for name, value in (("category_id", category_id), ("payee_id", payee_id)):
        if value is not None:
            if (parsed := _uuid(value)) is None:
                return {"error": f"invalid {name}"}
            changes[name] = parsed
    try:
        if amount is not None:
            changes["amount"] = bounded_money(Decimal(str(amount)))
        update = TransactionUpdate(**changes)
        await transaction_service._ensure_category_in_workspace(session, ws_id, changes.get("category_id"))
        await transaction_service._ensure_payee_in_workspace(session, ws_id, changes.get("payee_id"))
    except ValidationError as exc:
        return {"error": _errors(exc)}
    except (ValueError, MoneyOutOfRange) as exc:
        return {"error": str(exc)}
    if not changes:
        return {"error": "no changes provided"}

    series = await transaction_service._get_series_transactions(session, ws_id, tx, "all")
    in_scope = [tx] if scope == "this" else [
        row for row in series if scope == "all" or (row.installment_number or 0) >= (tx.installment_number or 0)
    ]
    changed: list[dict[str, Any]] = []
    kept_amount: list[dict[str, Any]] = []
    new_amount: dict[uuid.UUID, Decimal] = {}
    for row in in_scope:
        row_changes = changes if row.id == tx.id else lifecycle.sibling_update(row, changes, scope)
        if "amount" in changes and "amount" not in row_changes:
            kept_amount.append({**_parcel(row), "reason": "posted"})
        if row.source == "sync" and "amount" in row_changes and row_changes["amount"] != row.amount:
            return {"error": _SYNCED}
        # Upstream refuses this on apply; say it before the user confirms.
        if row.id != tx.id and row.has_category_lines and (
            row_changes.get("category_id") is not None
            or ("amount" in row_changes and row_changes["amount"] != row.amount)
        ):
            return {"error": SPLIT_SIBLING}
        if "amount" in row_changes:
            new_amount[row.id] = row_changes["amount"]
        changed.append({**_parcel(row), "changes": {
            key: (str(value) if isinstance(value, uuid.UUID) else float(value) if isinstance(value, Decimal) else value)
            for key, value in row_changes.items()
        }})
    preview: dict[str, Any] = {
        "kind": "update_installments",
        "apply_to": scope,
        "changed": changed,
        "apply_endpoint": f"PATCH /api/transactions/{tx.id}",
        "apply_body": {**update.model_dump(mode="json", exclude_unset=True), "apply_to": scope},
    }
    if kept_amount:
        preview["kept_amount"] = kept_amount
    if new_amount and tx.installment_series_id is not None:
        total = sum((new_amount.get(row.id, row.amount) for row in series), Decimal("0"))
        preview["series_after"] = {"parcels": len(series), "total": _money(total)}
    if not _can_apply(ctx, apply is True):
        return preview
    try:
        updated = await transaction_service.update_transaction(
            session, tx.id, ws_id, ctx.user_id, TransactionUpdate.model_validate({**changes, "apply_to": scope})
        )
    except PermissionError as exc:
        return {**preview, "error": str(exc)}
    except (ValueError, UnsupportedCurrency, MoneyOutOfRange) as exc:
        return {**preview, "error": str(exc)}
    if updated is None:
        return {**preview, "error": NOT_FOUND}
    return {**preview, "applied": True}


@tool(
    name="propose_post_installment",
    description=_PROPOSAL_PREFACE
    + (
        "Build a preview for confirming a pending parcel of an installment purchase: it becomes posted and its "
        "date moves to today, as the screen's 'post today' does. Posted parcels and bank-synchronized ones "
        "(their date is the bank's) are refused."
    ),
    parameters={
        "type": "object",
        "properties": {"transaction_id": _ID, "apply": _APPLY_FIELD},
        "required": ["transaction_id"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "transactions"],
)
async def propose_post_installment(
    *, session: AsyncSession, ctx: CallContext, transaction_id: str, apply: bool = False
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    tx_id = _uuid(transaction_id)
    tx = await transaction_service.get_transaction(session, tx_id, ws_id) if tx_id else None
    if tx is None:
        return {"error": NOT_FOUND}
    if not transaction_service._is_installment(tx):
        return {"error": "this transaction is not part of an installment purchase"}
    if tx.status != "pending":
        return {"error": "this parcel is already posted"}
    if tx.source == "sync":
        return {"error": _SYNCED}
    preview = {
        "kind": "post_installment",
        "target": _parcel(tx),
        "changes": {"status": "posted", "date": app_today().isoformat()},
        "apply_endpoint": f"POST /api/transactions/{tx.id}/post-today",
    }
    if not _can_apply(ctx, apply is True):
        return preview
    try:
        posted = await transaction_service.post_transaction_today(session, tx.id, ws_id)
    except ValueError as exc:
        return {**preview, "error": str(exc)}
    if posted is None:
        return {**preview, "error": NOT_FOUND}
    return {**preview, "applied": True}
