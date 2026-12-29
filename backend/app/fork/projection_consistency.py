"""Projection consistency (F-006, issue #8): helpers the projection views share.

Pure where it can be: plain rows in, rows out. See `docs/fork/PROJECTIONS.md`
for what each view counts and which differences are intended.
"""
from __future__ import annotations

from collections import Counter
from datetime import date
from dataclasses import dataclass, field
from typing import Iterable

from sqlalchemy import or_, select

from app.models.account import Account
from app.models.recurring_transaction import RecurringTransaction


def _key(projection: dict) -> tuple:
    return tuple(sorted((k, str(v)) for k, v in projection.items()))


def only_in(wider: Iterable[dict], narrower: Iterable[dict]) -> list[dict]:
    """Projections of ``wider`` that ``narrower`` lacks, counting repeats.

    Both lists come from `_get_recurring_projections` over the same window, the
    wider one with transfer-like rules: the difference is those rules' parts.
    """
    left = Counter(_key(p) for p in narrower)
    extra = []
    for projection in wider:
        key = _key(projection)
        if left[key]:
            left[key] -= 1
        else:
            extra.append(projection)
    return extra


def on_open_account(stmt):
    """Restrict a `select(RecurringTransaction)` to rules whose account is open.

    A closed account is in no balance, and forecast rows from closed accounts
    are already left out (`_get_forecast_transactions`), so its rules are too.
    A legacy rule without an account keeps its old treatment.
    """
    closed = select(Account.id).where(Account.is_closed.is_(True))
    return stmt.where(
        or_(RecurringTransaction.account_id.is_(None), RecurringTransaction.account_id.not_in(closed))
    )


# Before any schedule's first occurrence: the overdue walk starts at each schedule's pointer.
_EPOCH = date(1900, 1, 1)


def overdue_counts(rule, account, due: date, today: date) -> bool:
    """Whether an occurrence of ``rule`` dated ``due`` (today or earlier) that is not a row counts from tomorrow
    (#95, Q52). The one gate every view asks: card, chart, Cash Flow and its figures, calendar, predictive, P&L.

    ``account`` is the account the occurrence moves (a transfer leg's own). As an overdue pending row (D-012):
    only on an open account of the rule's workspace that no bank connection keeps, since a provider balance may
    already hold the charge (#39). ``due`` and ``today`` are for per-occurrence rules (provisions, #99).

    A provision (#99) is never overdue: nothing is recorded for it, and what its month has left counts from
    tomorrow through `provisions.dated`, which every view reads instead of the full amount.
    """
    if getattr(rule, "is_provision", False):
        return False
    return (
        account is not None
        and not account.is_closed
        and account.workspace_id == rule.workspace_id
        and account.connection_id is None
    )


async def overdue_gate(session, rules, today: date):
    """`overdue_counts` as ``counts(rule, due)`` over ``rules`` (schedules or transfer legs: a leg's
    ``account_id`` is its own account), the accounts read once."""
    ids = {rule.account_id for rule in rules if rule.account_id}
    accounts = (
        {a.id: a for a in (await session.execute(select(Account).where(Account.id.in_(ids)))).scalars().all()}
        if ids else {}
    )

    def counts(rule, due: date) -> bool:
        return overdue_counts(rule, accounts.get(rule.account_id), due, today)

    return counts


async def overdue_occurrences(
    session, workspace_id, today, account_ids, *, before=None, include_transfer_like: bool = True,
) -> list[dict]:
    """Occurrences dated today or earlier that are not rows yet (#95, Q52), as `_get_recurring_projections` rows.

    From each schedule's pointer, less what the ledger or a linked row covers, so Record, Skip and Link take one
    out; only what `overdue_counts` lets through (the overdue list may show more, for the user to act on). Each row keeps its own (due) date; a balance
    view moves it tomorrow, the first projected day, like an overdue pending row (D-012). ``before`` (at
    most tomorrow) leaves out the days a caller already projects on their own date.
    """
    from datetime import timedelta

    from app.services.dashboard_service import _get_recurring_projections

    end = today + timedelta(days=1)
    if before is not None:
        end = min(end, before)
    return await _get_recurring_projections(
        session, workspace_id, _EPOCH, end, account_ids, include_transfer_like=include_transfer_like,
    )


async def scheduled_balance_moves(
    session,
    workspace_id,
    start,
    end,
    account_ids,
    primary_currency: str,
    *,
    skip_account_ids=frozenset(),
    rates=None,
    accounting_mode: str = "cash",
) -> dict:
    """Virtual moves in ``[start, end)`` per day, in the primary currency.

    What the dashboard card adds to the balance besides real rows: recurring
    occurrences (transfer-like rules included: they move the account) and, with
    no account filter, open invoice claims (a claim has no account yet).

    ``rates`` is the caller's `RateBook`, so the chart resolves each currency pair once (upstream #1894).

    In accrual mode the chart dates card spending on its bill's due date (upstream #1930); transfer-like
    rules and transfer legs stay on their own date. Upstream moves a transfer-like card debit's row to the
    due date; its scheduled occurrence stays here (a known limit, PROJECTIONS.md).
    """
    from datetime import timedelta
    from decimal import Decimal

    from app.core.app_clock import app_today
    from app.services.dashboard_service import _get_recurring_projections
    from app.services.fx_rate_service import RateBook

    rates = rates or RateBook(session)

    moves: dict = {}
    if start >= end:
        return moves
    # A rule repeats the same amount: convert each (amount, currency) once, not per occurrence.
    converted_by_key: dict = {}

    async def scheduled(range_start, range_end) -> list[dict]:
        projections = await _get_recurring_projections(
            session, workspace_id, range_start, range_end, account_ids, include_transfer_like=True,
        )
        if accounting_mode == "accrual":
            spending = await _get_recurring_projections(session, workspace_id, range_start, range_end, account_ids)
            projections = only_in(projections, spending) + await _get_recurring_projections(
                session, workspace_id, range_start, range_end, account_ids, accounting_mode="accrual",
            )
        return projections

    projections = await scheduled(start, end)
    # Fork #95 (Q52): what is overdue and not a row moves tomorrow, the first projected day. In accrual a card
    # purchase reported after today is already above, on its due date.
    today = app_today()
    tomorrow = today + timedelta(days=1)
    if start <= tomorrow < end:
        projections += [
            {**proj, "date": tomorrow}
            for proj in await scheduled(_EPOCH, tomorrow) if proj["date"] <= today
        ]
    for proj in projections:
        if proj["account_id"] in skip_account_ids:
            continue
        key = (str(proj["amount"]), proj["currency"])
        if key not in converted_by_key:
            converted_by_key[key], _ = await rates.convert(Decimal(key[0]), key[1], primary_currency)
        converted = converted_by_key[key]
        signed = float(converted) if proj["type"] == "credit" else -float(converted)
        moves[proj["date"]] = moves.get(proj["date"], 0.0) + signed
    if account_ids is None:
        for due, signed in (await claim_moves(session, workspace_id, start, end, primary_currency, rates)).items():
            moves[due] = moves.get(due, 0.0) + signed
    return moves


async def claim_moves(session, workspace_id, start, end, primary_currency: str, rates=None) -> dict:
    """Open invoice claims due in ``[start, end)``, signed, per day, in the primary currency."""
    from app.services import invoice_forecast_service
    from app.services.fx_rate_service import RateBook

    rates = rates or RateBook(session)

    moves: dict = {}
    if start >= end:
        return moves
    for claim in await invoice_forecast_service.claims_in_range(session, workspace_id, start, end):
        converted, _ = await rates.convert(claim.signed, claim.currency, primary_currency)
        moves[claim.due_date] = moves.get(claim.due_date, 0.0) + float(converted)
    return moves


async def overdue_pending(session, workspace_id, today, account_ids) -> list:
    """Pending rows dated today or earlier that the current balance does not hold yet.

    The views count them from tomorrow, the first projected day. A connected
    account's pending rows are left out: its provider balance may already
    hold them (the dashboard card's rule). Since #39 (B1, B2) that includes a
    placeholder or transfer leg generated from a schedule: by then the bank's
    own row for the charge is usually in its balance beside it. The placeholder
    stays a pending row in Transactions for the user to delete or keep.
    """
    from datetime import date, timedelta

    from app.services.dashboard_service import _get_forecast_transactions

    rows = []
    for tx in await _get_forecast_transactions(session, workspace_id, date.min, today + timedelta(days=1), account_ids):
        if tx.status != "pending" or tx.is_ignored or (tx.category and tx.category.is_ignored):
            continue
        if tx.account is not None and tx.account.connection_id is not None:
            continue
        rows.append(tx)
    return rows


async def _put_back_connected_placeholders(session, workspace_id, today, grid_start, grid_end, account_ids,
                                           signed_delta, moves, skip) -> float:
    """#39: a past placeholder or transfer leg on a connected account is not in the bank's balance, but the seed's
    walk back from that balance took it out. Put it back from the grid's start, or from the account's opening balance
    row when that row is later: the sync sized that row with the placeholder in, so the walk is already right before
    it. A placeholder after the grid (in a past month's grid) is put back too. Its own day then skips it. Returns
    what goes into the seed; later starts go into ``moves``."""
    from datetime import timedelta

    from sqlalchemy import func, select

    from app.models.transaction import Transaction
    from app.services.dashboard_service import _get_forecast_transactions

    found = [
        tx for tx in await _get_forecast_transactions(
            session, workspace_id, grid_start, today + timedelta(days=1), account_ids)
        if tx.status == "pending" and tx.source == "recurring" and tx.date <= today
        and tx.account is not None and tx.account.connection_id is not None
        and not tx.is_ignored and not (tx.category and tx.category.is_ignored)
    ]
    if not found:
        return 0.0
    opened = dict((await session.execute(
        select(Transaction.account_id, func.max(Transaction.date))
        .where(Transaction.source == "opening_balance",
               Transaction.account_id.in_({tx.account_id for tx in found}))
        .group_by(Transaction.account_id)
    )).all())
    seed = 0.0
    for tx in found:
        skip.add(tx.id)
        delta = await signed_delta(tx)
        start = opened.get(tx.account_id)
        if start is None or start <= grid_start:
            seed += delta
        elif start < grid_end:
            moves[start] = moves.get(start, 0.0) + delta
    return seed


async def calendar_row_moves(session, workspace_id, today, grid_start, grid_end, account_ids, signed_delta):
    """The calendar's balance moves from real forecast rows: (seed correction, moves per day).

    The calendar lists a row on its reporting date, but a balance moves on the
    row's own date, as in every other view; a row billed after the grid still
    moves it. ``signed_delta`` is the calendar's own conversion (an awaitable per row).
    The seed (`_balance_at` with pending rows) holds overdue manual rows on their
    own dates; they move tomorrow instead. A connected account's past
    placeholder or transfer leg (#39) moves nothing: the seed took it out as if
    the bank's balance held it, so it goes back, and its own day skips it. The
    bank's own pending rows keep their move on their date.
    """
    from datetime import timedelta

    from app.services.dashboard_service import _get_forecast_transactions, _is_held_installment

    tomorrow = today + timedelta(days=1)
    seed = 0.0
    moves: dict = {}
    overdue = await overdue_pending(session, workspace_id, today, account_ids)
    overdue_delta = 0.0
    for tx in overdue:
        delta = await signed_delta(tx)
        if tx.date < grid_start:
            seed -= delta
        overdue_delta += delta
    if tomorrow < grid_start:
        seed += overdue_delta
    elif tomorrow < grid_end and overdue_delta:
        moves[tomorrow] = overdue_delta
    skip = {tx.id for tx in overdue}
    if grid_start <= today:
        seed += await _put_back_connected_placeholders(
            session, workspace_id, today, grid_start, grid_end, account_ids, signed_delta, moves, skip)
    for tx in await _get_forecast_transactions(session, workspace_id, grid_start, grid_end, account_ids):
        if tx.id in skip or tx.is_ignored or (tx.category and tx.category.is_ignored):
            continue
        if _is_held_installment(tx):
            continue  # in the seed or the purchase effects since its purchase (#2280)
        moves[tx.date] = moves.get(tx.date, 0.0) + await signed_delta(tx)
    return seed, moves


@dataclass
class ProjectedSeed:
    """A projected balance walk's starting point, as the calendar builds it.

    ``balance``: the projected balance at the end of the day before ``start``, in the primary currency.
    The rest is what moves it in ``[start, end)``: ``row_moves`` (real forecast rows, on their own
    date; overdue pending rows tomorrow), ``recurring_items`` and ``recurring_moves`` (virtual
    recurring occurrences, the calendar's `(item, signed, parts)` tuples), ``claims`` (open invoice
    claims, all accounts only: ``(due, signed, item)``). Posted rows in the range are the caller's.
    """

    balance: float
    row_moves: dict = field(default_factory=dict)
    recurring_items: list = field(default_factory=list)
    recurring_moves: dict = field(default_factory=dict)
    claims: list = field(default_factory=list)


async def projected_seed(
    session, workspace_id, start, account_ids, primary_currency: str, *, end=None,
) -> ProjectedSeed:
    """The calendar's projected seed (#95), for any view that walks a projected balance by day.

    ``account_ids`` None means every account; an empty list means none. Without ``end`` only the
    balance is wanted (the moves come back empty). Days before today: a view in several currencies
    rebuilds them at each day's rate (`fx_projection_hooks.calendar_past`), as the calendar does.
    """
    from datetime import timedelta

    from app.core.app_clock import app_today
    from app.services.dashboard_service import _balance_at, _get_forecast_transactions, _is_held_installment
    from app.services.transaction_calendar_service import (
        _project_recurring_items,
        _signed_balance_delta_primary,
    )

    if account_ids is not None and len(account_ids) == 0:
        return ProjectedSeed(balance=0.0)
    end = start if end is None else end
    today = app_today()

    def signed(tx):
        return _signed_balance_delta_primary(session, tx, primary_currency)

    balance = await _balance_at(
        session, workspace_id, start - timedelta(days=1),
        primary_currency_hint=primary_currency, account_ids=account_ids, include_pending=True,
    )
    # A walk starting after today carries the real forecast rows between today and its start.
    if start > today:
        for tx in await _get_forecast_transactions(
            session, workspace_id, today + timedelta(days=1), start, account_ids,
        ):
            if tx.is_ignored or (tx.category and tx.category.is_ignored):
                continue
            if _is_held_installment(tx):
                continue  # today's provider balance already holds it (#2280)
            balance += await signed(tx)
    # Real forecast rows move a balance on their own date (overdue pending rows from tomorrow).
    row_seed, row_moves = await calendar_row_moves(session, workspace_id, today, start, end, account_ids, signed)
    balance += row_seed
    recurring_items, recurring_moves, carried = await _project_recurring_items(
        session, workspace_id, primary_currency, start, end, account_ids,
    )
    balance += carried
    claims: list = []
    if account_ids is None:
        claims_seed, claims = await calendar_claim_moves(session, workspace_id, today, start, end, primary_currency)
        balance += claims_seed
    return ProjectedSeed(balance, row_moves, recurring_items, recurring_moves, claims)


async def calendar_claim_moves(session, workspace_id, today, grid_start, grid_end, primary_currency: str):
    """Open invoice claims for a calendar grid: (seed for the days between today and the grid, listed claims).

    Each listed claim is ``(due date, signed amount in the primary currency, calendar item)``: the calendar
    lists every claim it counts (Q13), as "Invoice <number> (expected)".
    """
    from datetime import timedelta

    from app.services import invoice_forecast_service
    from app.services.fx_rate_service import convert

    first_projected = today + timedelta(days=1)
    seed = sum((await claim_moves(session, workspace_id, first_projected, grid_start, primary_currency)).values())
    start = max(grid_start, first_projected)
    if start >= grid_end:
        return seed, []
    claims = await invoice_forecast_service.claims_in_range(session, workspace_id, start, grid_end)
    numbers = await _invoice_numbers(session, workspace_id, {c.invoice_id for c in claims if c.invoice_id})
    listed = []
    for claim in claims:
        converted, _ = await convert(session, claim.signed, claim.currency, primary_currency)
        number = numbers.get(claim.invoice_id)
        listed.append((claim.due_date, float(converted), _claim_item(claim, abs(float(converted)), number)))
    return seed, listed


def invoice_label(number) -> str:
    """The English label; the web app shows its own translation from ``invoice_number``."""
    return f"Invoice {number} (expected)" if number else "Invoice (expected)"


def _claim_item(claim, amount_primary: float, number):
    from app.schemas.transaction_calendar import TransactionCalendarItem

    return TransactionCalendarItem(
        kind="projected",
        date=claim.due_date,
        description=invoice_label(number),
        amount=float(claim.amount),
        amount_primary=amount_primary,
        currency=claim.currency,
        type="credit" if claim.direction == "receivable" else "debit",
        source="invoice",
        invoice_id=claim.invoice_id,
        invoice_number=number,
    )


async def _invoice_numbers(session, workspace_id, invoice_ids) -> dict:
    """Each invoice's number as a person reads it (`invoice_document`): an import's own reference, or the prefix
    it was issued with plus the sequence. Reads the settings row without creating it."""
    from app.models.invoice import Invoice, InvoiceSettings

    if not invoice_ids:
        return {}
    invoices = (await session.execute(select(Invoice).where(Invoice.id.in_(invoice_ids)))).scalars().all()
    settings = (await session.execute(
        select(InvoiceSettings).where(InvoiceSettings.workspace_id == workspace_id)
    )).scalar_one_or_none()
    live_prefix = (settings.number_prefix if settings else None) or ""
    numbers = {}
    for invoice in invoices:
        if invoice.origin == "imported":
            numbers[invoice.id] = invoice.external_number or None
        elif invoice.number is not None:
            prefix = (invoice.snapshot.get("number_prefix") if invoice.snapshot else live_prefix) or ""
            numbers[invoice.id] = f"{prefix}{invoice.number}"
    return numbers
