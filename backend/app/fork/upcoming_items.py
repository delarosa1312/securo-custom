"""Bills to pay and to receive (issue #98, D-037): every open item of a month in one list.

Items: pending rows and future-dated rows (installments, rows generated ahead), recurring
occurrences (a transfer schedule as its legs), overdue pending rows and overdue occurrences (Q52:
kept with their original due date and counted, as #95 counts them in the projections), open
invoices (all accounts only, as the dashboard card), and each card's next bill for information.

Direction is relative to the selected accounts: a transfer leg whose other side is also selected
is ``internal`` (listed, never totalled: it moves no money in or out of the selection), unless the
overdue gate refuses one leg, which then moves nothing while the other moves the selection. A card
bill is informational: the card's purchases are items of their own, so adding the bill would count
them twice. Every total is over the whole set, whatever ``limit`` trims from the list.

Amounts are shown in the viewer's currency at today's rate. A row in another currency than its
account moves that account by its saved conversion instead, and the difference is the
``fx_adjustment`` (the "Exchange rate adjustment" figure), so the parts add up to the balance.
Viewing writes nothing.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.app_clock import app_today
from app.core.config import get_settings
from app.core.currency import same_currency
from app.fork.account_projection import CENT, ZERO, money, month_bounds
from app.models.account import Account
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.models.user import User

Kind = Literal["pending", "future", "recurring", "overdue_pending", "overdue_occurrence", "invoice", "card_bill"]
BUCKETS = ("overdue", "today", "tomorrow", "next_7_days", "later")


@dataclass
class Item:
    kind: Kind
    date: date  # the original due date (an overdue item keeps it)
    description: str
    amount: Decimal  # positive, in ``currency``
    currency: str
    amount_primary: Optional[Decimal]  # positive, today's rate; None when there is no rate
    direction: Literal["payable", "receivable"]
    transfer: Optional[Literal["in", "out", "internal"]] = None
    counts: bool = True  # in the totals (internal transfers and card bills are not)
    overdue: bool = False
    bucket: str = "later"
    balance_move_primary: Decimal = ZERO  # what it moves the selection's projected balance by, signed
    id: Optional[uuid.UUID] = None
    recurring_id: Optional[uuid.UUID] = None
    account_id: Optional[uuid.UUID] = None
    account_name: Optional[str] = None
    counterpart_account_id: Optional[uuid.UUID] = None
    counterpart_account_name: Optional[str] = None
    category_id: Optional[uuid.UUID] = None
    category_name: Optional[str] = None
    category_icon: Optional[str] = None
    category_color: Optional[str] = None
    status: Optional[str] = None
    frequency: Optional[str] = None
    installment_number: Optional[int] = None
    total_installments: Optional[int] = None
    provision_used: Optional[Decimal] = None  # #99: a provision is listed at what its month has left
    invoice_id: Optional[uuid.UUID] = None


@dataclass
class DirectionTotals:
    total: Decimal = ZERO
    overdue: Decimal = ZERO
    count: int = 0
    by_bucket: dict[str, Decimal] = field(default_factory=lambda: {b: ZERO for b in BUCKETS})


@dataclass
class Upcoming:
    month: date
    start: date
    end: date  # inclusive
    today: date
    primary_currency: str
    items: list[Item]
    payables: DirectionTotals
    receivables: DirectionTotals
    internal_transfers: Decimal
    fx_adjustment: Decimal
    unconverted_currencies: list[str]

    @property
    def net(self) -> Decimal:
        return self.receivables.total - self.payables.total


def bucket_of(on: date, today: date) -> str:
    if on < today:
        return "overdue"
    if on == today:
        return "today"
    if on == today + timedelta(days=1):
        return "tomorrow"
    if on <= today + timedelta(days=7):
        return "next_7_days"
    return "later"


def _name(account) -> Optional[str]:
    return (account.display_name or account.name) if account is not None else None


class _Rates:
    """Today's rate per currency, once per read; None when no rate resolves (never 1:1)."""

    def __init__(self, session, primary: str) -> None:
        self.session, self.primary = session, primary
        self.cache: dict[str, Optional[Decimal]] = {}
        self.missing: set[str] = set()

    async def to_primary(self, amount: Decimal, currency: str) -> Optional[Decimal]:
        from app.services.fx_rate_service import _resolve_rate

        if same_currency(currency, self.primary):
            return money(amount)
        key = currency.upper()
        if key not in self.cache:
            self.cache[key] = await _resolve_rate(self.session, key, self.primary, None)
        rate = self.cache[key]
        if rate is None:
            self.missing.add(key)
            return None
        return (Decimal(str(amount)) * rate).quantize(CENT)


async def upcoming_items(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    month: Optional[date] = None,
    account_ids: Optional[list[uuid.UUID]] = None,
) -> Upcoming:
    from app.fork.projection_consistency import overdue_pending
    from app.services.dashboard_service import _get_forecast_transactions, _signed_transaction_amount

    today = app_today()
    month_start, month_end = month_bounds(month or today)
    user = await session.get(User, user_id)
    primary = user.primary_currency if user else get_settings().default_currency
    rates = _Rates(session, primary)
    scope = None if account_ids is None else set(account_ids)
    items: list[Item] = []
    current = month_start <= today < month_end
    future_start = max(month_start, today + timedelta(days=1))

    def in_scope(account_id) -> bool:
        return scope is None or account_id in scope

    def side(account_id, counterpart_id, tx_type: str):
        """(direction, transfer, counts) of a transfer leg relative to the selection."""
        direction = "receivable" if tx_type == "credit" else "payable"
        if counterpart_id is not None and in_scope(counterpart_id):
            return direction, "internal", False
        return direction, ("in" if tx_type == "credit" else "out"), True

    if account_ids is not None and not account_ids:
        return _result(month_start, month_end, today, primary, [], rates)

    # --- real rows: overdue pending (current month), future pending and future-dated rows -------
    rows: list[Transaction] = []
    overdue_ids: set[uuid.UUID] = set()
    if current:
        for tx in await overdue_pending(session, workspace_id, today, account_ids):
            rows.append(tx)
            overdue_ids.add(tx.id)
    elif month_end <= today:
        # A past month: what is still open from it is overdue.
        for tx in await overdue_pending(session, workspace_id, today, account_ids):
            if month_start <= tx.date < month_end:
                rows.append(tx)
                overdue_ids.add(tx.id)
    if future_start < month_end:
        for tx in await _get_forecast_transactions(session, workspace_id, future_start, month_end, account_ids):
            if tx.is_ignored or (tx.category and tx.category.is_ignored) or tx.id in overdue_ids:
                continue
            rows.append(tx)
    counterparts = await _transfer_counterparts(session, workspace_id, rows)
    listed_ids = {tx.id for tx in rows}
    for tx in rows:
        overdue = tx.id in overdue_ids and tx.date < today
        other_leg, counterpart = counterparts.get(tx.id, (None, None))
        if counterpart is not None and other_leg not in listed_ids:
            # The other leg already moved (posted) or is out of view: this leg alone moves the selection.
            direction, transfer, counts = ("receivable" if tx.type == "credit" else "payable"), (
                "in" if tx.type == "credit" else "out"), True
        elif counterpart is not None:
            direction, transfer, counts = side(tx.account_id, counterpart.id, tx.type)
        else:
            direction, transfer, counts = ("receivable" if tx.type == "credit" else "payable"), None, True
        move = await rates.to_primary(Decimal(str(_signed_transaction_amount(tx))), tx.account.currency if tx.account else tx.currency)
        items.append(Item(
            kind="overdue_pending" if overdue else ("pending" if tx.status == "pending" else "future"),
            date=tx.date,
            description=tx.description,
            amount=money(abs(tx.amount)),
            currency=tx.currency,
            amount_primary=await rates.to_primary(abs(Decimal(str(tx.amount))), tx.currency),
            direction=direction,
            transfer=transfer,
            counts=counts,
            overdue=overdue,
            bucket=bucket_of(tx.date, today),
            balance_move_primary=move if move is not None else ZERO,
            id=tx.id,
            recurring_id=tx.recurring_transaction_id,
            account_id=tx.account_id,
            account_name=_name(tx.account),
            counterpart_account_id=counterpart.id if counterpart is not None else None,
            counterpart_account_name=_name(counterpart),
            category_id=tx.category_id,
            category_name=tx.category.name if tx.category else None,
            category_icon=tx.category.icon if tx.category else None,
            category_color=tx.category.color if tx.category else None,
            status=tx.status,
            installment_number=tx.installment_number,
            total_installments=tx.total_installments,
        ))

    # --- recurring occurrences after today, a transfer schedule as its legs ---------------------
    if future_start < month_end:
        items.extend(await _recurring_items(
            session, workspace_id, user_id, future_start, month_end, today, rates, in_scope, side,
        ))

    # --- overdue occurrences (Q52): counted from tomorrow, listed on their due date -----------
    if current or month_end <= today:
        items.extend(await _overdue_occurrence_items(
            session, workspace_id, today, month_start if not current else None, month_end, rates, in_scope, side,
        ))

    # --- open invoices: all accounts only (a claim has no account until it is paid) -----------
    if account_ids is None and future_start < month_end:
        from app.services import invoice_forecast_service

        for claim in await invoice_forecast_service.claims_in_range(session, workspace_id, future_start, month_end):
            shown = await rates.to_primary(claim.amount, claim.currency)
            signed = shown if claim.direction == "receivable" else (-shown if shown is not None else None)
            items.append(Item(
                kind="invoice", date=claim.due_date, description="Invoice (expected)", amount=money(claim.amount),
                currency=claim.currency, amount_primary=shown,
                direction="receivable" if claim.direction == "receivable" else "payable",
                bucket=bucket_of(claim.due_date, today), balance_move_primary=signed or ZERO,
                invoice_id=claim.invoice_id,
            ))

    # --- card bills, for information -----------------------------------------------------------
    items.extend(await _card_bills(session, workspace_id, account_ids, max(month_start, today), month_end, today, rates))

    return _result(month_start, month_end, today, primary, items, rates)


def _result(month_start, month_end, today, primary, items, rates) -> Upcoming:
    items.sort(key=lambda i: (i.date, i.direction, i.description.lower(), str(i.id or i.recurring_id or "")))
    payables, receivables = DirectionTotals(), DirectionTotals()
    internal = ZERO
    listed_net = ZERO
    moved = ZERO
    for item in items:
        if item.kind == "card_bill":
            continue
        shown = item.amount_primary or ZERO
        if not item.counts:
            if item.transfer == "internal":
                if item.direction == "payable":
                    internal += shown
                # Two legs in different currencies do not cancel: the difference is an exchange rate effect.
                moved += item.balance_move_primary
            continue
        totals = payables if item.direction == "payable" else receivables
        totals.total += shown
        totals.count += 1
        totals.by_bucket[item.bucket] += shown
        if item.overdue:
            totals.overdue += shown
        listed_net += shown if item.direction == "receivable" else -shown
        moved += item.balance_move_primary
    return Upcoming(
        month=month_start,
        start=month_start,
        end=month_end - timedelta(days=1),
        today=today,
        primary_currency=primary,
        items=items,
        payables=payables,
        receivables=receivables,
        internal_transfers=internal,
        fx_adjustment=moved - listed_net,
        unconverted_currencies=sorted(rates.missing),
    )


async def _transfer_counterparts(
    session, workspace_id, rows: list[Transaction],
) -> dict[uuid.UUID, tuple[uuid.UUID, Account]]:
    """The other leg (its id and account) of each transfer row (a linked pair)."""
    pairs = {tx.transfer_pair_id for tx in rows if tx.transfer_pair_id}
    if not pairs:
        return {}
    result = await session.execute(
        select(Transaction.id, Transaction.transfer_pair_id, Account)
        .join(Account, Transaction.account_id == Account.id)
        .where(Transaction.workspace_id == workspace_id, Transaction.transfer_pair_id.in_(pairs))
    )
    legs: dict[uuid.UUID, list[tuple[uuid.UUID, Account]]] = {}
    for tx_id, pair, account in result.all():
        legs.setdefault(pair, []).append((tx_id, account))
    found: dict[uuid.UUID, tuple[uuid.UUID, Account]] = {}
    for tx in rows:
        for other_id, account in legs.get(tx.transfer_pair_id, []) if tx.transfer_pair_id else []:
            if other_id != tx.id:
                found[tx.id] = (other_id, account)
    return found


async def _accounts(session, workspace_id, ids) -> dict[uuid.UUID, Account]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    from app.models.bank_connection import BankConnection
    from sqlalchemy import or_

    result = await session.execute(
        select(Account).outerjoin(BankConnection).where(
            Account.id.in_(ids),
            or_(Account.workspace_id == workspace_id, BankConnection.workspace_id == workspace_id),
        )
    )
    return {a.id: a for a in result.scalars().all()}


async def _recurring_items(session, workspace_id, user_id, start, end, today, rates, in_scope, side) -> list[Item]:
    """The dashboard's projected occurrences (`get_projected_transactions`, own dates), per leg in scope."""
    from app.services.dashboard_service import get_projected_transactions

    listed = await get_projected_transactions(
        session, workspace_id, user_id, from_date=start, to_date=end - timedelta(days=1),
    )
    schedules = {
        rec.id: rec for rec in (await session.execute(
            select(RecurringTransaction).where(
                RecurringTransaction.workspace_id == workspace_id,
                RecurringTransaction.id.in_({uuid.UUID(p.recurring_id) for p in listed}),
            )
        )).scalars().all()
    } if listed else {}
    accounts = await _accounts(
        session, workspace_id,
        {uuid.UUID(p.account_id) for p in listed if p.account_id}
        | {rec.destination_account_id for rec in schedules.values() if rec.destination_account_id}
        | {rec.account_id for rec in schedules.values()},
    )
    items = []
    for p in listed:
        account_id = uuid.UUID(p.account_id) if p.account_id else None
        if account_id is not None and not in_scope(account_id):
            continue
        if account_id is None and not in_scope(None):
            continue
        rec = schedules.get(uuid.UUID(p.recurring_id))
        counterpart_id = None
        if rec is not None and rec.destination_account_id:
            counterpart_id = rec.destination_account_id if p.type == "debit" else rec.account_id
        if counterpart_id is not None:
            direction, transfer, counts = side(account_id, counterpart_id, p.type)
        else:
            direction, transfer, counts = ("receivable" if p.type == "credit" else "payable"), None, True
        amount = Decimal(str(p.amount))
        shown = await rates.to_primary(amount, p.currency)
        account = accounts.get(account_id) if account_id else None
        # The card projects an occurrence in the rule's own currency at today's rate, as listed here.
        signed_move = (shown or ZERO) if p.type == "credit" else -(shown or ZERO)
        occ = date.fromisoformat(p.date)
        items.append(Item(
            kind="recurring", date=occ, description=p.description, amount=money(amount), currency=p.currency,
            amount_primary=shown, direction=direction, transfer=transfer, counts=counts,
            bucket=bucket_of(occ, today), balance_move_primary=signed_move,
            recurring_id=uuid.UUID(p.recurring_id), account_id=account_id, account_name=_name(account),
            counterpart_account_id=counterpart_id, counterpart_account_name=_name(accounts.get(counterpart_id)),
            category_id=uuid.UUID(p.category_id) if p.category_id else None, category_name=p.category_name,
            category_icon=p.category_icon, category_color=p.category_color,
            frequency=rec.frequency if rec is not None else None,
            provision_used=None if p.provision_used is None else money(Decimal(str(p.provision_used))),
        ))
    return items


async def _overdue_occurrence_items(session, workspace_id, today, start, end, rates, in_scope, side) -> list[Item]:
    """Occurrences dated today or earlier that are not rows (the F-005 overdue list), per leg in scope.

    ``start`` narrows to a past month's own occurrences; None lists every one (the current month).
    """
    from app.fork.projection_consistency import overdue_counts
    from app.fork.recurring_lifecycle import overdue
    from app.fork.recurring_transfers import is_transfer_schedule
    from app.models.category import Category

    listed = await overdue(session, workspace_id, today, limit=None)
    ignored = set((await session.execute(select(Category.id).where(
        Category.workspace_id == workspace_id, Category.is_ignored.is_(True),
    ))).scalars().all())
    listed = [o for o in listed if o.schedule.category_id not in ignored]
    if start is not None:
        listed = [o for o in listed if start <= o.date < end]
    accounts = await _accounts(
        session, workspace_id,
        {o.schedule.account_id for o in listed} | {o.schedule.destination_account_id for o in listed},
    )
    categories = {
        c.id: c for c in (await session.execute(select(Category).where(
            Category.id.in_({o.schedule.category_id for o in listed if o.schedule.category_id}),
        ))).scalars().all()
    } if listed else {}
    items = []
    for o in listed:
        rec = o.schedule
        legs = [(rec.account_id, rec.type, rec.amount, rec.currency, rec.destination_account_id)]
        if is_transfer_schedule(rec):
            dest = accounts.get(rec.destination_account_id)
            received = rec.destination_amount if rec.destination_amount is not None else rec.amount
            legs = [
                (rec.account_id, "debit", rec.amount, rec.currency, rec.destination_account_id),
                (rec.destination_account_id, "credit", received, dest.currency if dest else rec.currency, rec.account_id),
            ]
        category = categories.get(rec.category_id)
        # The shared gate (#95), per leg: listed either way, counted only where the projections count it.
        gated = {leg[0]: overdue_counts(rec, accounts.get(leg[0]), o.date, today) for leg in legs}
        for account_id, tx_type, amount, currency, counterpart_id in legs:
            if not in_scope(account_id):
                continue
            direction = "receivable" if tx_type == "credit" else "payable"
            if not is_transfer_schedule(rec):
                transfer, counts = None, gated[account_id]
            elif gated[account_id] and gated.get(counterpart_id, False):
                _, transfer, counts = side(account_id, counterpart_id, tx_type)
            else:
                # A refused leg moves nothing (not even the exchange rate figure); the other leg alone moves the selection.
                transfer, counts = ("in" if tx_type == "credit" else "out"), gated[account_id]
            shown = await rates.to_primary(Decimal(str(amount)), currency)
            items.append(Item(
                kind="overdue_occurrence", date=o.date, description=rec.description, amount=money(amount),
                currency=currency, amount_primary=shown, direction=direction, transfer=transfer, counts=counts,
                overdue=o.date < today, bucket=bucket_of(o.date, today),
                balance_move_primary=(shown or ZERO) if tx_type == "credit" else -(shown or ZERO),
                recurring_id=rec.id, account_id=account_id, account_name=_name(accounts.get(account_id)),
                counterpart_account_id=counterpart_id if is_transfer_schedule(rec) else None,
                counterpart_account_name=_name(accounts.get(counterpart_id)) if is_transfer_schedule(rec) else None,
                category_id=rec.category_id, category_name=category.name if category else None,
                category_icon=category.icon if category else None,
                category_color=category.color if category else None,
                frequency=rec.frequency,
            ))
    return items


async def _card_bills(session, workspace_id, account_ids, start, end, today, rates) -> list[Item]:
    """Each card's bills due in ``[start, end)``: what is on the bill (rows billed to that due date), not counted."""
    from sqlalchemy import func, or_

    from app.models.bank_connection import BankConnection
    from app.models.category import Category
    from app.services.credit_card_service import get_cycle_dates
    from app.services._query_filters import signed_amount_expr

    if account_ids is not None and not account_ids:
        return []
    stmt = (
        select(Account).outerjoin(BankConnection).where(
            or_(Account.workspace_id == workspace_id, BankConnection.workspace_id == workspace_id),
            Account.type == "credit_card",
            Account.is_closed.is_(False),
            Account.payment_due_day.is_not(None),
            Account.statement_close_day.is_not(None),
        )
    )
    if account_ids is not None:
        stmt = stmt.where(Account.id.in_(account_ids))
    items = []
    for card in (await session.execute(stmt)).scalars().all():
        reference = start
        while True:
            due = get_cycle_dates(card.statement_close_day, card.payment_due_day, reference)["next_due_date"]
            if due is None or due >= end:
                break
            owed = await session.scalar(
                select(func.coalesce(func.sum(signed_amount_expr(card.currency)), 0))
                .outerjoin(Category, Transaction.category_id == Category.id)
                .where(
                    Transaction.account_id == card.id,
                    Transaction.is_ignored.is_(False),
                    or_(Transaction.category_id.is_(None), Category.is_ignored.is_(False)),
                    func.coalesce(Transaction.effective_bill_date, Transaction.effective_date) == due,
                )
            )
            amount = max(-Decimal(str(owed or 0)), ZERO)
            if amount:
                items.append(Item(
                    kind="card_bill", date=due, description=_name(card) or "Card", amount=money(amount),
                    currency=card.currency, amount_primary=await rates.to_primary(amount, card.currency),
                    direction="payable", counts=False, bucket=bucket_of(due, today),
                    account_id=card.id, account_name=_name(card),
                ))
            reference = due + timedelta(days=1)
    return items
