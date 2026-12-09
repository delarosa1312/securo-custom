"""#87: a one-off transfer between two of the user's accounts, as REST `POST /api/transactions/transfer` makes it.

Upstream's MCP could only create two rows and link them (three applies, not atomic). This tool calls the same
service as the REST route, which writes both legs in one commit. The transfer is posted, as REST's is.
"""

from __future__ import annotations

import copy
from datetime import date as _Date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.accounts import _convert_to_primary
from app.core.app_clock import app_today
from app.core.money import CENTS, MAX_MONEY_AMOUNT
from app.fork import repeat_guard
from app.fork.available_balance import compute_available_balance, counts_as_available
from app.models.account import Account
from app.models.user import User
from app.schemas.transaction import TransferCreate
from app.services import account_service, transaction_service
from app.services.fx_rate_service import convert_or_none, stored_rates_only
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import num, parse_date, parse_uuid, resolve_workspace_id
from mcp_server.tools.proposals import _APPLY_FIELD, _PROPOSAL_PREFACE, _can_apply


def _uuid_or_none(value: Any):
    try:
        return parse_uuid(value)
    except (ValueError, TypeError, AttributeError):
        return None


async def _account(session: AsyncSession, ws_id, account_id: Any) -> Account | None:
    account_uuid = _uuid_or_none(account_id)
    if account_uuid is None:
        return None
    return (
        await session.execute(select(Account).where(Account.id == account_uuid, Account.workspace_id == ws_id))
    ).scalar_one_or_none()


def _cents(value: Any) -> Decimal:
    return Decimal(str(value)).quantize(CENTS, rounding=ROUND_HALF_UP)


def _name(account: Account) -> str:
    return account.display_name or account.name


async def _available_effect(
    session: AsyncSession, ws_id, primary_currency: str, on: _Date, legs: dict[Any, Decimal | None]
) -> dict[str, Any]:
    """Available balance now and after the transfer, summed as `get_available_balance` sums it.

    The current balance leaves out rows dated after today, so a future transfer changes nothing today. A
    bank-connected account shows the bank's balance, which a manual row does not move: it is listed apart and moves
    when the bank reports it. `legs` maps an account id to its signed change in its own currency; None is a credit
    whose amount is only known on apply. Only stored rates are used, so the preview fetches and writes nothing.
    """
    accounts = await account_service.get_accounts(session, ws_id)
    after = copy.deepcopy(accounts)
    counts_now = on <= app_today()
    unknown = False
    bank_reported: list[str] = []
    if counts_now:
        for acc in after:
            if acc["id"] not in legs:
                continue
            if acc.get("connection_id"):
                bank_reported.append(str(acc["id"]))
                continue
            change = legs[acc["id"]]
            if change is None:
                unknown = unknown or counts_as_available(acc)
                continue
            acc["current_balance"] = float(Decimal(str(acc["current_balance"] or 0)) + change)
    with stored_rates_only():
        for acc in [*accounts, *after]:
            await _convert_to_primary(session, acc, primary_currency)
    before = compute_available_balance(accounts, primary_currency)
    after_sum = None if unknown else compute_available_balance(after, primary_currency)
    return {
        "currency": primary_currency,
        "as_of": app_today().isoformat(),
        "before": num(before.total_primary),
        "after": num(after_sum.total_primary) if after_sum else None,
        "change": num(after_sum.total_primary - before.total_primary) if after_sum else None,
        "counts_today": counts_now,
        "changes_when_bank_reports": bank_reported,
        # Without a rate to the primary currency the totals add raw amounts, as the dashboard does.
        "unconverted_currencies": sorted(
            set(before.unconverted_currencies) | set(after_sum.unconverted_currencies if after_sum else [])
        ),
    }


@tool(
    name="propose_create_transfer",
    description=_PROPOSAL_PREFACE
    + (
        "Build a preview for a one-off transfer between two of the user's own accounts (e.g. 'move 200 from "
        "checking to the reserve account today'). Both legs are written together: the source goes down, the "
        "destination goes up, and it is never income or expense. The transfer is posted on its date. The preview "
        "shows both legs and the available balance before and after (a transfer dated after today changes nothing "
        "today; a bank-connected account moves when the bank reports it). Between accounts in different currencies "
        "pass destination_amount, the amount received; without it the market rate of the date is used, and the "
        "apply is refused when no rate is known. For a repeating transfer use propose_create_recurring_transfer."
        "\n\nRepeats: the preview lists `already_recorded` (a row on the source account with the same type, "
        "amount, currency, date and description) and `similar_recorded`. Apply refuses an exact repeat unless "
        "the user confirms a second identical transfer: then pass the ids from `already_recorded` as "
        "`acknowledged`. A row recorded after the preview is refused again."
    ),
    parameters={
        "type": "object",
        "properties": {
            "description": {"type": "string", "minLength": 1, "maxLength": 500},
            "amount": {
                "type": "number", "exclusiveMinimum": 0, "maximum": float(MAX_MONEY_AMOUNT),
                "description": "Leaves the source account, in its currency",
            },
            "from_account_id": {"type": "string", "format": "uuid"},
            "to_account_id": {"type": "string", "format": "uuid"},
            "destination_amount": {
                "type": "number", "exclusiveMinimum": 0, "maximum": float(MAX_MONEY_AMOUNT),
                "description": "Only between currencies: the amount received, in the destination's currency",
            },
            "date": {"type": "string", "format": "date", "description": "Defaults to today"},
            "notes": {"type": "string"},
            "acknowledged": {
                "type": "array",
                "items": {"type": "string", "format": "uuid"},
                "description": "Applies only with `apply=true`. Ids from the preview's already_recorded for which a second identical transfer is added.",
            },
            "apply": _APPLY_FIELD,
        },
        "required": ["description", "amount", "from_account_id", "to_account_id"],
        "additionalProperties": False,
    },
    is_proposal=True,
    tags=["propose", "transactions"],
)
async def propose_create_transfer(
    *,
    session: AsyncSession,
    ctx: CallContext,
    description: str,
    amount: float,
    from_account_id: str,
    to_account_id: str,
    destination_amount: float | None = None,
    date: str | None = None,
    notes: str | None = None,
    acknowledged: list[str] | None = None,
    apply: bool = False,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    source = await _account(session, ws_id, from_account_id)
    destination = await _account(session, ws_id, to_account_id)
    if source is None:
        return {"error": "source account not found"}
    if destination is None:
        return {"error": "destination account not found"}
    if source.id == destination.id:
        return {"error": "Cannot transfer to the same account"}
    text = (description or "").strip()
    if not text:
        return {"error": "description is required"}
    try:
        debit = _cents(amount)
        received = _cents(destination_amount) if destination_amount is not None else None
    except (ArithmeticError, ValueError, TypeError):
        return {"error": "amount must be a number"}
    for label, value in (("amount", debit), ("destination_amount", received)):
        if value is not None and not (Decimal("0") < value <= MAX_MONEY_AMOUNT):
            return {"error": f"{label} must be greater than 0 and at most {MAX_MONEY_AMOUNT}"}
    cross = source.currency != destination.currency
    if not cross and received is not None:
        return {"error": "Destination amount must be absent for same-currency transfers."}
    on = parse_date(date) or app_today()

    credit = received
    if cross and credit is None:
        # No rate is fetched here, so the preview writes nothing; the apply converts as the REST route does.
        credit, _ = await convert_or_none(session, debit, source.currency, destination.currency, on, allow_fetch=False)
        credit = _cents(credit) if credit is not None else None
    elif not cross:
        credit = debit

    user = await session.get(User, ctx.user_id)
    primary = user.primary_currency if user else source.currency
    effect = await _available_effect(
        session, ws_id, primary, on, {source.id: -debit, destination.id: credit}
    )
    preview: dict[str, Any] = {
        "kind": "create_transfer",
        "proposed": {
            "description": text,
            "date": on.isoformat(),
            "status": "posted",
            "notes": notes or None,
            "debit": {
                "account_id": str(source.id), "account_name": _name(source),
                "amount": float(debit), "currency": source.currency,
            },
            "credit": {
                "account_id": str(destination.id), "account_name": _name(destination),
                "amount": num(credit), "currency": destination.currency,
                # Left out, the apply converts at the market rate of the date (the preview shows the stored one).
                "amount_from_market_rate": cross and received is None,
            },
        },
        "available_balance": effect,
        "apply_endpoint": "POST /api/transactions/transfer",
    }
    repeats = await repeat_guard.find_repeats(
        session, ws_id, account_id=source.id, type_="debit", amount=debit,
        currency=source.currency, on=on, description=text,
    )
    preview.update(repeat_guard.preview_fields(repeats))
    if not _can_apply(ctx, apply):
        return preview

    if cross and received is None:
        # Upstream's conversion falls back to 1:1 without a rate; this tool refuses instead (#87 review).
        rate_amount, _ = await convert_or_none(session, debit, source.currency, destination.currency, on)
        if rate_amount is None:
            return {**preview, "error": (
                f"No {source.currency} to {destination.currency} rate for {on.isoformat()}: pass destination_amount, "
                "the amount received."
            )}
    seen = {u for value in acknowledged or [] if (u := _uuid_or_none(value)) is not None}
    unseen = repeat_guard.Repeats(exact=[row for row in repeats.exact if row.id not in seen], similar=repeats.similar)
    if refused := repeat_guard.refusal(unseen, "Pass its id in acknowledged to add another identical transfer."):
        return {**preview, "error": refused}
    try:
        debit_tx, credit_tx = await transaction_service.create_transfer(
            session, ws_id, ctx.user_id,
            TransferCreate(
                from_account_id=source.id, to_account_id=destination.id, amount=debit,
                destination_amount=received, date=on, description=text, notes=notes or None,
            ),
        )
    except ValueError as exc:
        return {**preview, "error": str(exc)}
    return {
        **preview,
        "applied": True,
        "transfer_pair_id": str(debit_tx.transfer_pair_id),
        "debit_id": str(debit_tx.id),
        "credit_id": str(credit_tx.id),
        "credit_amount": num(credit_tx.amount),
    }
