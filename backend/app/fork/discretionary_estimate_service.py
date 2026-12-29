"""Discretionary estimate (F-003, issue #9): settings, exclusions and the history the estimator reads.

The arithmetic is in ``app.fork.discretionary_estimate``. This module reads the
workspace's settings and the posted history with upstream's own P&L helpers
(a split row is judged per category line), applies the layer rule (spending a
schedule, a running installment series or, when the view has them, a budget
carries forward is not estimated again) and builds the plan each engine adds.
"""
from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable, Collection, Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Optional, Sequence, cast

from fastapi import HTTPException, status
from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import lazyload

from app.core.app_clock import app_today
from app.fork import discretionary_estimate as est
from app.fork import linked_refunds
from app.fork.budget_forecast import ZERO, BudgetForecastPlan, to_cents
from app.fork.fx_projection import code
from app.fork.discretionary_estimate_schemas import (
    DiscretionaryEstimateExplanation,
    EstimateHistoryMonth,
    EstimateMonth,
    ExcludedCategory,
    ExcludedTransaction,
    ForecastSettingsRead,
    ForecastSettingsUpdate,
    LargeExpense,
    MethodName,
)
from app.fork.models import ForecastCategoryExclusion, ForecastSettings, ForecastTransactionExclusion
from app.models.account import Account
from app.models.category import Category
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.models.transaction_split import TransactionSplit
from app.services._query_filters import (
    counts_as_pnl,
    counts_as_user_pnl,
    forecast_owner_share_fractions,
    line_amount,
    line_amount_primary,
    line_category_id,
    money_back_ids,
    with_category_lines,
)
from app.services.viewer_currency import ViewerCurrency, viewer_currency

LARGEST_EXPENSES = 10
EXCLUDED_LIST_LIMIT = 50

# (native amount, stored primary amount or None, currency, date) -> amount in the view's currency, or None
Converter = Callable[[Decimal, Optional[Decimal], str, date], Awaitable[Optional[Decimal]]]
# An amount at today's rate, or None when no rate is known (never a 1:1 stand-in).
TodayConverter = Callable[[Decimal, str], Awaitable[Optional[Decimal]]]


# ---------------------------------------------------------------------------
# Settings and exclusions
# ---------------------------------------------------------------------------


@dataclass
class Settings:
    method: str = est.DEFAULT_METHOD
    lookback_months: int = est.DEFAULT_LOOKBACK_MONTHS
    fixed_amount: Optional[Decimal] = None
    fixed_currency: Optional[str] = None
    excluded_category_ids: set[uuid.UUID] = field(default_factory=set)
    excluded_transaction_ids: set[uuid.UUID] = field(default_factory=set)
    # #99: categories an active provision covers; a chosen method leaves their spending out as scheduled.
    provision_category_ids: set[uuid.UUID] = field(default_factory=set)

    @property
    def chosen(self) -> bool:
        """A method other than upstream's calculation."""
        return self.method != "securo"

    @property
    def has_exclusions(self) -> bool:
        return bool(self.excluded_category_ids or self.excluded_transaction_ids)

    @property
    def in_effect(self) -> bool:
        """Whether F-003 changes any estimate (otherwise every response is upstream's)."""
        return self.chosen or self.has_exclusions


def _next_month_start(day: date) -> date:
    return (day.replace(day=28) + timedelta(days=4)).replace(day=1)


async def load_settings(session: AsyncSession, workspace_id: uuid.UUID) -> Settings:
    row = (
        await session.execute(select(ForecastSettings).where(ForecastSettings.workspace_id == workspace_id))
    ).scalar_one_or_none()
    categories = set((
        await session.execute(
            select(ForecastCategoryExclusion.category_id).where(
                ForecastCategoryExclusion.workspace_id == workspace_id
            )
        )
    ).scalars().all())
    transactions = set((
        await session.execute(
            select(ForecastTransactionExclusion.transaction_id).where(
                ForecastTransactionExclusion.workspace_id == workspace_id
            )
        )
    ).scalars().all())
    found = (
        await session.execute(
            select(RecurringTransaction.category_id, RecurringTransaction.provision_include_group).where(
                RecurringTransaction.workspace_id == workspace_id,
                RecurringTransaction.is_provision.is_(True),
                RecurringTransaction.is_active.is_(True),
                RecurringTransaction.deleted_at.is_(None),
                RecurringTransaction.category_id.is_not(None),
                # Only a monthly provision that covers this month covers the months ahead; a yearly one, one that
                # ended or one that starts later leaves the category to the estimate (counting its own month twice
                # rather than leaving eleven uncounted).
                RecurringTransaction.frequency == "monthly",
                RecurringTransaction.interval == 1,  # #88: every two months leaves the months between uncounted
                RecurringTransaction.start_date < _next_month_start(app_today()),
                or_(RecurringTransaction.end_date.is_(None), RecurringTransaction.end_date >= app_today().replace(day=1)),
            )
        )
    ).all()
    provisions = {category_id for category_id, _ in found if category_id is not None}
    group_wide = {category_id for category_id, include_group in found if category_id is not None and include_group}
    if group_wide:
        from app.models.category import Category

        # #121: a group provision covers every category of its group: the estimate leaves them all out.
        groups = select(Category.group_id).where(Category.id.in_(group_wide), Category.group_id.is_not(None))
        provisions |= set((
            await session.execute(select(Category.id).where(Category.group_id.in_(groups)))
        ).scalars().all())
        provisions |= group_wide
    settings = Settings(
        excluded_category_ids=categories, excluded_transaction_ids=transactions, provision_category_ids=provisions,
    )
    if row is not None:
        settings.method = row.method
        settings.lookback_months = row.lookback_months
        settings.fixed_amount = row.fixed_amount
        settings.fixed_currency = row.fixed_currency
    return settings


def settings_read(settings: Settings) -> ForecastSettingsRead:
    return ForecastSettingsRead(
        method=cast(MethodName, settings.method),
        lookback_months=settings.lookback_months,
        fixed_amount=settings.fixed_amount,
        fixed_currency=settings.fixed_currency,
        excluded_category_ids=sorted(settings.excluded_category_ids, key=str),
        excluded_transaction_count=len(settings.excluded_transaction_ids),
        is_default=not settings.in_effect,
    )


def _unprocessable(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail)


async def validate_update(
    session: AsyncSession, workspace_id: uuid.UUID, update: ForecastSettingsUpdate, current: Settings,
) -> None:
    """Refuse what cannot be saved, before anything is written (also used by MCP previews)."""
    method = update.method or current.method
    fixed_amount = update.fixed_amount if update.fixed_amount is not None else current.fixed_amount
    if method == "fixed" and fixed_amount is None:
        raise _unprocessable("A fixed monthly amount is required for the fixed method.")
    if update.excluded_category_ids:
        wanted = set(update.excluded_category_ids)
        found = set((
            await session.execute(
                select(Category.id).where(Category.workspace_id == workspace_id, Category.id.in_(wanted))
            )
        ).scalars().all())
        if found != wanted:
            raise _unprocessable("Unknown category for this workspace.")


async def update_settings(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    update: ForecastSettingsUpdate,
    default_currency: str,
) -> ForecastSettingsRead:
    current = await load_settings(session, workspace_id)
    await validate_update(session, workspace_id, update, current)
    # Two saves at once: the first to insert the row or a category wins the unique key; the other is
    # applied again on top of it, now under the row lock.
    for attempt in range(2):
        try:
            await _write_settings(session, workspace_id, update, default_currency)
            await session.commit()
            break
        except IntegrityError:
            await session.rollback()
            if attempt:
                raise HTTPException(status_code=409, detail="The settings changed meanwhile; try again.") from None
    return settings_read(await load_settings(session, workspace_id))


async def _write_settings(
    session: AsyncSession, workspace_id: uuid.UUID, update: ForecastSettingsUpdate, default_currency: str,
) -> None:
    row = (
        await session.execute(
            select(ForecastSettings).where(ForecastSettings.workspace_id == workspace_id).with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        row = ForecastSettings(
            id=uuid.uuid4(), workspace_id=workspace_id, method=est.DEFAULT_METHOD,
            lookback_months=est.DEFAULT_LOOKBACK_MONTHS,
        )
        session.add(row)
    if update.method is not None:
        row.method = update.method
    if update.lookback_months is not None:
        row.lookback_months = update.lookback_months
    if update.fixed_amount is not None:
        row.fixed_amount = update.fixed_amount.quantize(Decimal("0.01"))
        row.fixed_currency = (update.fixed_currency or row.fixed_currency or default_currency).upper()
    elif update.fixed_currency is not None:
        row.fixed_currency = update.fixed_currency.upper()
    if update.excluded_category_ids is not None:
        wanted = set(update.excluded_category_ids)
        existing = set((await session.execute(
            select(ForecastCategoryExclusion.category_id).where(ForecastCategoryExclusion.workspace_id == workspace_id)
        )).scalars().all())
        stale = existing - wanted
        if stale:
            await session.execute(delete(ForecastCategoryExclusion).where(
                ForecastCategoryExclusion.workspace_id == workspace_id,
                ForecastCategoryExclusion.category_id.in_(list(stale)),
            ))
        for category_id in sorted(wanted - existing, key=str):
            session.add(ForecastCategoryExclusion(
                id=uuid.uuid4(), workspace_id=workspace_id, category_id=category_id,
            ))


async def _workspace_transaction(session: AsyncSession, workspace_id: uuid.UUID, transaction_id: uuid.UUID):
    tx = (
        await session.execute(
            select(Transaction).where(Transaction.id == transaction_id, Transaction.workspace_id == workspace_id)
        )
    ).scalar_one_or_none()
    if tx is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found")
    return tx


async def check_transaction(session: AsyncSession, workspace_id: uuid.UUID, transaction_id: uuid.UUID):
    """The transaction, or 404 when it is not in this workspace."""
    return await _workspace_transaction(session, workspace_id, transaction_id)


async def set_transaction_exclusion(
    session: AsyncSession, workspace_id: uuid.UUID, transaction_id: uuid.UUID, excluded: bool,
) -> bool:
    """Mark or unmark one transaction. Never writes to the transaction itself. Idempotent."""
    await _workspace_transaction(session, workspace_id, transaction_id)
    if excluded:
        exists = (
            await session.execute(
                select(ForecastTransactionExclusion.id).where(
                    ForecastTransactionExclusion.transaction_id == transaction_id
                )
            )
        ).scalar_one_or_none()
        if exists is None:
            session.add(ForecastTransactionExclusion(
                id=uuid.uuid4(), workspace_id=workspace_id, transaction_id=transaction_id,
            ))
            try:
                await session.commit()
            except IntegrityError:
                # Marked by a concurrent request: the unique key kept one row.
                await session.rollback()
    else:
        await session.execute(
            delete(ForecastTransactionExclusion).where(
                ForecastTransactionExclusion.workspace_id == workspace_id,
                ForecastTransactionExclusion.transaction_id == transaction_id,
            )
        )
        await session.commit()
    return excluded


async def is_transaction_excluded(session: AsyncSession, workspace_id: uuid.UUID, transaction_id: uuid.UUID) -> bool:
    await _workspace_transaction(session, workspace_id, transaction_id)
    return (
        await session.execute(
            select(ForecastTransactionExclusion.id).where(
                ForecastTransactionExclusion.workspace_id == workspace_id,
                ForecastTransactionExclusion.transaction_id == transaction_id,
            )
        )
    ).scalar_one_or_none() is not None


async def list_transaction_exclusions(
    session: AsyncSession, workspace_id: uuid.UUID, since: Optional[date] = None, limit: Optional[int] = None,
) -> list[ExcludedTransaction]:
    query = (
        select(Transaction)
        .join(ForecastTransactionExclusion, ForecastTransactionExclusion.transaction_id == Transaction.id)
        .where(
            ForecastTransactionExclusion.workspace_id == workspace_id,
            Transaction.workspace_id == workspace_id,
        )
        .order_by(Transaction.date.desc(), Transaction.id)
    )
    if since is not None:
        query = query.where(Transaction.date >= since)
    if limit is not None:
        query = query.limit(limit)
    rows = (await session.execute(query)).scalars().all()
    return [
        ExcludedTransaction(
            transaction_id=tx.id, date=tx.date, description=tx.description,
            amount=abs(Decimal(str(tx.amount))), currency=tx.currency, category_id=tx.category_id,
        )
        for tx in rows
    ]


async def _category_names(session: AsyncSession, ids: Iterable[Any]) -> dict[str, str]:
    wanted = {uuid.UUID(str(i)) for i in ids if i is not None}
    if not wanted:
        return {}
    rows = await session.execute(select(Category.id, Category.name).where(Category.id.in_(wanted)))
    return {str(cid): name for cid, name in rows.all()}


# ---------------------------------------------------------------------------
# Upstream's calculation (`securo`): the exclusions are its only change
# ---------------------------------------------------------------------------


def securo_exclusion_clauses(workspace_id: uuid.UUID) -> list:
    """SQL filters for a statement joined with `with_category_lines`: marked rows and excluded
    categories leave. With nothing marked they filter nothing, so the result is upstream's."""
    excluded_categories = select(ForecastCategoryExclusion.category_id).where(
        ForecastCategoryExclusion.workspace_id == workspace_id
    )
    return [
        Transaction.id.not_in(
            select(ForecastTransactionExclusion.transaction_id).where(
                ForecastTransactionExclusion.workspace_id == workspace_id
            )
        ),
        or_(line_category_id().is_(None), line_category_id().not_in(excluded_categories)),
    ]


def reportable_amounts(workspace_id: uuid.UUID, provision_category_ids: Collection[uuid.UUID] = ()):
    """`recurring_detector_service.pnl_transaction_amounts` without what the estimate leaves out, and without the
    categories a provision projects (#99), so the predictive burn does not count them on top."""
    return (
        with_category_lines(
            select(
                Transaction.id.label("transaction_id"),
                func.sum(line_amount()).label("amount"),
            ).select_from(Transaction)
        )
        .where(
            Transaction.workspace_id == workspace_id,
            counts_as_pnl(line_category_id()),
            *securo_exclusion_clauses(workspace_id),
            *([or_(line_category_id().is_(None), line_category_id().not_in(list(provision_category_ids)))]
              if provision_category_ids else []),
        )
        .group_by(Transaction.id)
        .subquery()
    )


# ---------------------------------------------------------------------------
# History
# ---------------------------------------------------------------------------


@dataclass
class HistoryScope:
    """Which rows a view's estimate reads: the view's own accounts and date."""

    date_col: Any = None  # defaults to Transaction.date
    account_ids: Optional[list[uuid.UUID]] = None  # None = every account
    exclude_account_ids: Collection[Any] = ()
    open_accounts_only: bool = False


@dataclass
class _Row:
    transaction_id: uuid.UUID
    on: date
    is_credit: bool
    amount: Decimal
    category_id: Optional[str]
    description: str
    name: str
    left_out: Optional[str]


@dataclass
class History:
    lines: list[est.HistoryLine]
    first_spending: Optional[date]
    rows: list[_Row]
    unconverted_currencies: set[str] = field(default_factory=set)
    ahead: list[est.HistoryLine] = field(default_factory=list)


async def active_rule_ids(
    session: AsyncSession, workspace_id: uuid.UUID, current: Optional[Collection[uuid.UUID]] = None,
) -> set[uuid.UUID]:
    """Active rules (or ``current``), plus the earlier parts of a series changed from a date (F-005)
    whose current part is one of them: their rows are the same bill the successor projects."""
    result = await session.execute(
        select(RecurringTransaction.id, RecurringTransaction.predecessor_id, RecurringTransaction.is_active).where(
            RecurringTransaction.workspace_id == workspace_id,
        )
    )
    rows = result.all()
    predecessor = {rule_id: before for rule_id, before, _ in rows}
    ids = set(current) if current is not None else {rule_id for rule_id, _, active in rows if active}
    for rule_id in list(ids):
        before = predecessor.get(rule_id)
        while before is not None and before not in ids:
            ids.add(before)
            before = predecessor.get(before)
    return ids


async def manual_payment_matcher(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    convert_latest: Callable[[Decimal, str], Awaitable[Optional[Decimal]]],
    account_ids: Optional[Collection[uuid.UUID]] = None,
) -> Callable[[str, Decimal], bool]:
    """Whether a hand-typed debit is a payment of an active outgoing rule (same name, near amount).

    The rule projects that bill, so its unlinked history rows must not count again: the predictive
    burn's own test (`_is_manual_bill_payment`), here for the Cash Flow.
    """
    from app.schemas.forecast import FlowDirectionEnum
    from app.services.cashflow_forecast_service import _is_manual_bill_payment
    from app.services.recurring_detector_service import normalize_merchant_name

    query = select(RecurringTransaction.description, RecurringTransaction.amount, RecurringTransaction.currency).where(
        RecurringTransaction.workspace_id == workspace_id,
        RecurringTransaction.is_active.is_(True),
        RecurringTransaction.type == "debit",
        RecurringTransaction.destination_account_id.is_(None),
    )
    if account_ids is not None:
        # Only rules the filtered view projects.
        query = query.where(RecurringTransaction.account_id.in_(list(account_ids)))
    result = await session.execute(query)
    rules = []
    for description, amount, currency in result.all():
        converted = await convert_latest(abs(Decimal(str(amount))), currency)
        if not description or converted is None:
            continue
        rules.append({
            "name_key": normalize_merchant_name(description).lower(),
            "direction": FlowDirectionEnum.OUTFLOW,
            "amount": converted,
        })

    def matches(name: str, amount: Decimal) -> bool:
        key = normalize_merchant_name(name).lower()
        return any(_is_manual_bill_payment(key, amount, rule) for rule in rules)

    return matches


async def running_installment_series(session: AsyncSession, workspace_id: uuid.UUID, today: date) -> set[uuid.UUID]:
    """Installment series with a parcel still to come: those parcels are scheduled rows."""
    result = await session.execute(
        select(Transaction.installment_series_id).where(
            Transaction.workspace_id == workspace_id,
            Transaction.installment_series_id.is_not(None),
            or_(Transaction.status == "pending", Transaction.date > today),
        ).distinct()
    )
    return {series_id for series_id in result.scalars().all() if series_id is not None}


def _scope_filters(workspace_id: uuid.UUID, scope: HistoryScope) -> list:
    filters = [
        Transaction.workspace_id == workspace_id,
        Transaction.status.in_(("posted", "pending")),
        Transaction.source != "opening_balance",
    ]
    if scope.account_ids is not None:
        filters.append(Transaction.account_id.in_(scope.account_ids))
    if scope.exclude_account_ids:
        filters.append(Transaction.account_id.not_in(list(scope.exclude_account_ids)))
    if scope.open_accounts_only:
        filters.append(Transaction.account_id.in_(select(Account.id).where(Account.is_closed.is_(False))))
    return filters


async def _share_fractions(
    session: AsyncSession, user_id: Optional[uuid.UUID], found: Sequence[Any], ahead: bool,
) -> dict[uuid.UUID, Decimal]:
    """The part of each split row that is ``user_id``'s cost, as `forecast_owner_share_fractions` gives it: their
    own row less the other members' shares, another member's row at their share. Posted rows: debits only, as
    budgets take shares off (`owner_split_offset_by_category` with the workspace). A row missing counts whole."""
    if user_id is None:
        return {}
    # Only split rows have a share to take; the last column says whether a row has splits.
    ids = {r[0] for r in found if r[-1] and (ahead or r[2] == "debit")}
    if not ids:
        return {}
    rows = (await session.execute(
        select(Transaction).where(Transaction.id.in_(ids)).options(lazyload("*"))
    )).scalars().all()
    return await forecast_owner_share_fractions(session, user_id, rows)


async def read_history(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    today: date,
    start: date,
    scope: HistoryScope,
    settings: Settings,
    convert: Converter,
    scheduled_rule_ids: Collection[uuid.UUID],
    skip_row: Optional[Callable[[str, Decimal], bool]] = None,
    horizon_end: Optional[date] = None,
    viewer: Optional[ViewerCurrency] = None,
    user_id: Optional[uuid.UUID] = None,
    convert_today: Optional[TodayConverter] = None,
) -> History:
    """Posted P&L lines from ``start`` to today in the view's currency, each marked with why it is left out.

    With ``horizon_end``, also the rows the projection already holds (pending, or dated after today, as
    card purchases billed later are in accrual mode), in ``History.ahead``, each dated in the month it
    counts in (overdue pending rows count this month, from tomorrow). With ``convert_today``, such a row in its
    account's currency reads at today's rate, as the projections read it (D-019). Otherwise ``convert`` decides: the
    Cash Flow's keeps the saved conversion, as its balance walk does; the predictive forecast's reads the row's own
    amount at its date's rate, as it did before #38. With ``user_id``, a split
    row counts at that user's share, as budgets count it (#38, Q48), and settlement credits are left out (budgets'
    `counts_as_user_pnl`); a rule's unlinked bill is still recognised by its whole amount.
    """
    date_col = scope.date_col if scope.date_col is not None else Transaction.date
    filters = _scope_filters(workspace_id, scope)
    pnl = counts_as_user_pnl if user_id is not None else counts_as_pnl
    account_currency = select(Account.currency).where(Account.id == Transaction.account_id).scalar_subquery()
    has_splits = select(TransactionSplit.id).where(TransactionSplit.transaction_id == Transaction.id).exists()
    first_spending = (
        await session.execute(
            with_category_lines(select(func.min(date_col)).select_from(Transaction)).where(
                *filters, Transaction.status == "posted", Transaction.type == "debit",
                pnl(line_category_id()), date_col <= today,
            )
        )
    ).scalar_one_or_none()
    history = History(lines=[], first_spending=first_spending, rows=[])
    running_series = await running_installment_series(session, workspace_id, today)
    # Refunds linked to their purchase count in its month, once (D-053); like the cards, not with an account filter.
    linked = {} if scope.account_ids is not None else await linked_refunds.counted_shares(
        session, workspace_id, viewer.currency if viewer is not None else None,
    )

    async def collect(*where, ahead: bool = False) -> list[_Row]:
        result = await session.execute(
            with_category_lines(
                select(
                    Transaction.id,
                    date_col,
                    Transaction.type,
                    line_amount(),
                    line_amount_primary(viewer),
                    Transaction.currency,
                    line_category_id(),
                    Transaction.recurring_transaction_id,
                    Transaction.installment_series_id,
                    Transaction.description,
                    Transaction.payee,
                    account_currency,
                    has_splits,
                ).select_from(Transaction)
            ).where(*filters, pnl(line_category_id()), *where)
        )
        found = result.all()
        shares = await _share_fractions(session, user_id, found, ahead)
        shares.update({r[0]: linked[r[0]] for r in found if r[0] in linked})
        money_back = await money_back_ids(session, [r[6] for r in found if r[2] == "credit"])
        by_transaction: dict[uuid.UUID, list[_Row]] = {}
        for (tx_id, on, tx_type, amount, amount_primary, currency, category_id, rule_id, series_id, description, payee,
             acct_currency, _split) in found:
            if tx_type == "credit" and category_id is not None and category_id not in money_back:
                continue  # income, not money back (D-053)
            native = abs(Decimal(str(amount or 0)))
            primary = abs(Decimal(str(amount_primary))) if amount_primary is not None else None
            converted = None
            if ahead and convert_today is not None and code(currency or acct_currency) == code(acct_currency):
                # Today's rate, as the projections read a row ahead (D-019, Q32), when one is known.
                converted = await convert_today(native, currency or acct_currency)
            if converted is None:
                converted = await convert(native, primary, currency, min(on, today))
            if converted is None:
                history.unconverted_currencies.add(currency)
                continue
            if not converted:
                continue
            reason: Optional[str] = None
            if rule_id is not None and rule_id in scheduled_rule_ids:
                reason = "scheduled"
            elif series_id is not None and series_id in running_series:
                reason = "scheduled"
            elif category_id is not None and category_id in settings.provision_category_ids:
                reason = "scheduled"  # #99: the provision projects what its month has left
            elif tx_id in settings.excluded_transaction_ids:
                reason = "transaction"
            elif category_id is not None and category_id in settings.excluded_category_ids:
                reason = "category"
            by_transaction.setdefault(tx_id, []).append(_Row(
                transaction_id=tx_id, on=on, is_credit=tx_type == "credit", amount=converted,
                category_id=str(category_id) if category_id is not None else None,
                description=description or "", name=(payee or description or ""), left_out=reason,
            ))
        rows: list[_Row] = []
        for tx_id, group in by_transaction.items():
            if skip_row is not None and not group[0].is_credit:
                total = sum((r.amount for r in group), ZERO)
                if skip_row(group[0].name, total):
                    for r in group:
                        if r.left_out is None:
                            r.left_out = "scheduled"
            if tx_id in shares:
                # After the rule check, which compares the whole bill with the rule's amount.
                for r in group:
                    r.amount = to_cents(r.amount * shares[tx_id])
                # A row whose share is nothing is not the user's spending (as a zero amount is skipped above).
                group = [r for r in group if r.amount]
            rows.extend(group)
        return rows

    def line(r: _Row, on: date) -> est.HistoryLine:
        return est.HistoryLine(
            on=on, amount=r.amount, is_credit=r.is_credit, category_id=r.category_id,
            transaction_id=str(r.transaction_id), left_out=cast(Optional[est.LeftOutReason], r.left_out),
        )

    if first_spending is not None:
        for r in await collect(Transaction.status == "posted", date_col >= start, date_col <= today):
            history.rows.append(r)
            history.lines.append(line(r, r.on))
    if horizon_end is not None:
        current = today.replace(day=1)
        ahead = await collect(
            or_(Transaction.status == "pending", and_(Transaction.status == "posted", date_col > today)),
            date_col <= horizon_end,
            ahead=True,
        )
        history.ahead = [line(r, max(r.on, current)) for r in ahead]
    return history


# ---------------------------------------------------------------------------
# Plans for the two engines
# ---------------------------------------------------------------------------


@dataclass
class EstimateResult:
    daily: dict[date, Decimal]
    explanation: DiscretionaryEstimateExplanation
    unconverted_currencies: set[str] = field(default_factory=set)


def _label(month_start: date) -> str:
    return f"{month_start.year}-{month_start.month:02d}"


def _history_months(plan: est.EstimatePlan) -> list[EstimateHistoryMonth]:
    skip = plan.months[0].budgeted_left_out if plan.months else ()
    out = []
    for m in plan.history:
        counted_all = m.counted()
        counted = m.counted(skip)
        out.append(EstimateHistoryMonth(
            month=_label(m.month),
            spending=m.spending,
            scheduled=m.left_out.get("scheduled", ZERO),
            left_out_transactions=m.left_out.get("transaction", ZERO),
            left_out_categories=m.left_out.get("category", ZERO),
            budgeted=counted_all - counted,
            refunds=m.refunds,
            counted=counted,
        ))
    return out


def _estimate_months(plan: est.EstimatePlan) -> list[EstimateMonth]:
    return [
        EstimateMonth(
            month=_label(m.month), estimate=m.estimate, spent_so_far=m.spent_so_far, scheduled=m.scheduled,
            forecast=m.forecast,
            spread_from=m.days[0].isoformat() if m.days else None,
            spread_to=m.days[-1].isoformat() if m.days else None, days=len(m.days),
        )
        for m in plan.months
    ]


async def _largest(session: AsyncSession, rows: list[_Row], window_start: date, window_end: date) -> list[LargeExpense]:
    totals: dict[uuid.UUID, _Row] = {}
    amounts: dict[uuid.UUID, Decimal] = {}
    for r in rows:
        # Rows a schedule carries or an excluded category leaves out cannot be marked usefully.
        if r.is_credit or r.left_out in ("scheduled", "category") or not (window_start <= r.on <= window_end):
            continue
        totals.setdefault(r.transaction_id, r)
        amounts[r.transaction_id] = amounts.get(r.transaction_id, ZERO) + r.amount
    ranked = sorted(amounts, key=lambda tx_id: (-amounts[tx_id], str(tx_id)))[:LARGEST_EXPENSES]
    names = await _category_names(session, (totals[t].category_id for t in ranked))
    return [
        LargeExpense(
            transaction_id=t, date=totals[t].on, description=totals[t].description,
            category_id=uuid.UUID(totals[t].category_id) if totals[t].category_id else None,
            category_name=names.get(totals[t].category_id or ""),
            amount=amounts[t], left_out=totals[t].left_out == "transaction",
        )
        for t in ranked
    ]


async def _excluded_lists(
    session: AsyncSession, workspace_id: uuid.UUID, settings: Settings, since: Optional[date],
) -> tuple[list[ExcludedCategory], list[ExcludedTransaction]]:
    names = await _category_names(session, settings.excluded_category_ids)
    categories = sorted(
        (ExcludedCategory(category_id=uuid.UUID(cid), name=name) for cid, name in names.items()),
        key=lambda c: (c.name, str(c.category_id)),
    )
    transactions = await list_transaction_exclusions(session, workspace_id, since, EXCLUDED_LIST_LIMIT)
    return categories, transactions


async def _excluded_categories_used(
    session: AsyncSession, workspace_id: uuid.UUID, settings: Settings, since: date, today: date,
) -> bool:
    if not settings.excluded_category_ids:
        return False
    found = await session.execute(
        with_category_lines(select(Transaction.id).select_from(Transaction)).where(
            Transaction.workspace_id == workspace_id,
            Transaction.status == "posted",
            line_category_id().in_(list(settings.excluded_category_ids)),
            Transaction.date >= since,
            Transaction.date <= today,
        ).limit(1)
    )
    return found.first() is not None


async def securo_explanation(
    session: AsyncSession, workspace_id: uuid.UUID, settings: Settings, currency: str,
    lookback_days: int, today: date, only_if_changed: bool = False,
) -> Optional[DiscretionaryEstimateExplanation]:
    """Upstream's mean with the left-out rows; with ``only_if_changed``, None when none falls in its window."""
    since = today - timedelta(days=lookback_days)
    categories, transactions = await _excluded_lists(session, workspace_id, settings, since)
    if only_if_changed and not transactions and not await _excluded_categories_used(
        session, workspace_id, settings, since, today,
    ):
        return None
    return DiscretionaryEstimateExplanation(
        method="securo", currency=currency, lookback_days=lookback_days,
        excluded_categories=categories, excluded_transactions=transactions,
    )


async def build_plan(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    settings: Settings,
    today: date,
    horizon_end: date,
    currency: str,
    scope: HistoryScope,
    convert: Converter,
    convert_latest: Callable[[Decimal, str], Awaitable[Optional[Decimal]]],
    scheduled_rule_ids: Collection[uuid.UUID],
    budget_plan: Optional[BudgetForecastPlan] = None,
    skip_row: Optional[Callable[[str, Decimal], bool]] = None,
    user_id: Optional[uuid.UUID] = None,
    convert_today: Optional[TodayConverter] = None,
) -> EstimateResult:
    """The estimate of a view whose settings chose a method (not `securo`)."""
    method = settings.method
    explanation = DiscretionaryEstimateExplanation(
        method=cast(MethodName, method), currency=currency, lookback_months=settings.lookback_months,
        budgets_in_view=budget_plan is not None,
    )
    if method == "budgets":
        categories, transactions = await _excluded_lists(session, workspace_id, settings, None)
        explanation.excluded_categories, explanation.excluded_transactions = categories, transactions
        return EstimateResult(daily={}, explanation=explanation)

    current = today.replace(day=1)
    earliest = current
    for _ in range(settings.lookback_months):
        earliest = est.previous_month(earliest)
    history = await read_history(
        session, workspace_id, today, earliest, scope, settings, convert, scheduled_rule_ids, skip_row,
        horizon_end=horizon_end,
        # Another member's rows are stamped in their display currency (upstream #1849).
        viewer=await viewer_currency(session, currency),
        user_id=user_id,
        convert_today=convert_today,
    )
    window = est.window_months(today, settings.lookback_months, history.first_spending)
    fixed_amount: Optional[Decimal] = None
    unconverted = set(history.unconverted_currencies)
    if method == "fixed" and settings.fixed_amount is not None:
        fixed_amount = await convert_latest(settings.fixed_amount, settings.fixed_currency or currency)
        if fixed_amount is None:
            unconverted.add(settings.fixed_currency or currency)
            fixed_amount = ZERO
    budgeted = None
    if budget_plan is not None:
        budgeted = {m.month: {c.source.category_id for c in m.categories} for m in budget_plan.months}
    current_lines = [line for line in history.lines if line.on >= current]
    plan = est.plan_estimate(
        method, history.lines, window, today, horizon_end,
        fixed_amount=fixed_amount, budgeted=budgeted, current_month_lines=current_lines,
        ahead_lines=history.ahead,
    )
    explanation.fixed_amount = fixed_amount
    explanation.months_used = len(window)
    if window:
        explanation.window_from, explanation.window_to = _label(window[0]), _label(window[-1])
        window_end = est.next_month(window[-1]) - timedelta(days=1)
        explanation.largest_expenses = await _largest(session, history.rows, window[0], window_end)
    explanation.history = _history_months(plan)
    explanation.months = _estimate_months(plan)
    explanation.total = plan.total
    categories, transactions = await _excluded_lists(
        session, workspace_id, settings, window[0] if window else current,
    )
    explanation.excluded_categories, explanation.excluded_transactions = categories, transactions
    return EstimateResult(daily=plan.daily, explanation=explanation, unconverted_currencies=unconverted)

