"""Fork #97 MCP tool `get_ledger`: the Transactions ledger, the same walk as `GET /api/transactions/ledger`."""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.fork import ledger as service
from app.fork.api.ledger import filters_from, response_out, row_out
from app.fork.ledger_schemas import STATES
from app.models.user import User
from mcp_server.auth import CallContext
from mcp_server.registry import tool
from mcp_server.tools._helpers import parse_date, parse_uuid, resolve_workspace_id

_IDS = {"type": "array", "items": {"type": "string", "format": "uuid"}}


def _uuids(values: list[str] | None, name: str):
    if values is None:
        return None
    try:
        return [parse_uuid(v) for v in values]
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError(f"{name}: not a valid id") from exc


@tool(
    name="get_ledger",
    description=(
        "The Transactions ledger for a date range and a set of accounts: the opening balance (the projected "
        "balance at the end of the day before 'from'), every row in date order with a running balance after "
        "each, and the closing balance, confirmed (posted rows dated today or earlier) and projected (also "
        "pending and future rows, recurring occurrences after today and, with every account, open invoices). "
        "Rows carry a state: confirmed, pending_future, pending_overdue (counts from tomorrow; it sits on "
        "tomorrow with its due_date when tomorrow is in the range), projected_recurring, overdue_occurrence, "
        "skipped (moves nothing), invoice_expected, adjustment (the part of a day's balance no row explains, "
        "such as a past day valued at its own exchange rate). Transfers are internal when both accounts are "
        "selected, otherwise in or out, and never income or expense; a credit in a category nets that "
        "category's spending (a refund). Totals: opening + income - expense + transfers_in - transfers_out + "
        "transfers_internal + other + adjustment = closing. Filters (q, category_ids, tags, status, type, "
        "states, recurring, installments, transfers) only hide rows: balances stay those of the selected "
        "accounts. Amounts are strings in the user's primary currency. Page with cursor = next_cursor. "
        "Reads only; nothing is written."
    ),
    parameters={
        "type": "object",
        "properties": {
            "from": {"type": "string", "format": "date"},
            "to": {"type": "string", "format": "date"},
            "account_ids": {**_IDS, "description": "Selected accounts; omitted = every open account"},
            "q": {"type": "string"},
            "category_ids": _IDS,
            "tags": {"type": "array", "items": {"type": "string"}},
            "status": {"type": "string", "enum": ["posted", "pending", "projected"]},
            "type": {"type": "string", "enum": ["debit", "credit", "transfer"]},
            "states": {"type": "array", "items": {"type": "string", "enum": list(STATES)}},
            "recurring": {"type": "boolean"},
            "installments": {"type": "boolean"},
            "transfers": {"type": "array", "items": {"type": "string", "enum": ["in", "out", "internal"]}},
            "order": {"type": "string", "enum": ["asc", "desc"]},
            "cursor": {"type": "string"},
            "limit": {"type": "integer", "minimum": 1, "maximum": service.MAX_LIMIT},
        },
        "required": ["from", "to"],
        "additionalProperties": False,
    },
    tags=["read", "transactions"],
)
async def get_ledger(
    *,
    session: AsyncSession,
    ctx: CallContext,
    order: str = "asc",
    cursor: str | None = None,
    limit: int = 200,
    account_ids: list[str] | None = None,
    category_ids: list[str] | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    ws_id = await resolve_workspace_id(session, ctx)
    user = await session.get(User, ctx.user_id)
    if user is None:
        return {"error": "user not found"}
    try:
        start = parse_date(kwargs.pop("from", None))
        end = parse_date(kwargs.pop("to", None))
        if start is None or end is None:
            return {"error": "from and to are required"}
        filters = filters_from(category_ids=_uuids(category_ids, "category_ids"), **kwargs)
        from app.services.fx_rate_service import stored_rates_only

        with stored_rates_only():  # D-036: a read never fetches a rate
            ledger = await service.build_ledger(
                session, ws_id, user.primary_currency, start=start, end=end,
                account_ids=_uuids(account_ids, "account_ids"), filters=filters, order=order, cursor=cursor,
                limit=limit,
            )
    except (ValueError, TypeError) as exc:
        return {"error": str(exc)}
    return response_out(ledger, [row_out(e) for e in ledger.rows]).model_dump(mode="json")
